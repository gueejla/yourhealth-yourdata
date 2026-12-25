from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.deps import get_session
from app.main import app
from app.models import HealthData, HealthMetric, User
from app.services import health_data_worker
from app.services.health_data_worker import WorkerSettings, process_next_health_data
from app.services.samsung_health import iter_samsung_health_csv_batches

HEART_RATE_CSV = (
    b"com.samsung.shealth.tracker.heart_rate,7006011,3\n"
    b"source,com.samsung.health.heart_rate.start_time,"
    b"com.samsung.health.heart_rate.time_offset,"
    b"com.samsung.health.heart_rate.max,"
    b"com.samsung.health.heart_rate.min,"
    b"com.samsung.health.heart_rate.heart_rate\n"
    b",2026-07-22 18:50:12.000,UTC-0500,110.0,110.0,110.0\n"
    b",2026-07-22 19:00:21.000,UTC-0500,120.0,90.0,104.0\n"
    b",not-a-time,UTC-0500,99.0,98.0,99.0\n"
    b",2026-07-22 19:20:20.000,UTC-0500,120.0,90.0,not-a-number\n"
)
LEGACY_HEART_RATE_CSV = (
    b"com.samsung.shealth.tracker.heart_rate,7006011,3\n"
    b"source,com.samsung.health.heart_rate.start_time,"
    b"com.samsung.health.heart_rate.time_offset,"
    b"com.samsung.health.heart_rate.heart_rate\n"
    b",2026-07-22 18:50:12.000,UTC-0500,110.0\n"
)


@pytest.fixture
def database() -> Generator[Engine, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    SQLModel.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def client(database: Engine) -> Generator[TestClient, None, None]:
    previous_override = app.dependency_overrides.get(get_session)

    def override_session() -> Generator[Session, None, None]:
        with Session(database) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_session, None)
        else:
            app.dependency_overrides[get_session] = previous_override


def test_create_and_get_user(client: TestClient, database: Engine) -> None:
    response = client.post(
        "/api/v1/users",
        json={"username": "alice", "password": "optional-password"},
    )

    assert response.status_code == 201
    assert set(response.json()) == {"id", "username", "createdAt"}
    assert response.json()["username"] == "alice"

    with Session(database) as session:
        user = session.exec(select(User).where(User.username == "alice")).one()
        assert user.password is not None
        assert user.password.startswith("scrypt$16384$8$1$")
        assert user.password != "optional-password"

    retrieved = client.get("/api/v1/users/alice")
    assert retrieved.status_code == 200
    assert retrieved.json() == response.json()


def test_user_validation_error_shape(client: TestClient) -> None:
    response = client.post("/api/v1/users", json={"username": "  "})

    assert response.status_code == 400
    assert response.json()["status"] == 400
    assert response.json()["error"] == "Bad Request"
    assert response.json()["fieldErrors"] == {"username": "must not be blank"}


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"username": "a" * 101}, "username"),
        ({"username": "alice", "password": "p" * 256}, "password"),
    ],
)
def test_user_validation_limits(
    client: TestClient,
    payload: dict[str, str],
    field: str,
) -> None:
    response = client.post("/api/v1/users", json=payload)

    assert response.status_code == 400
    assert field in response.json()["fieldErrors"]


def test_duplicate_user_returns_conflict(client: TestClient) -> None:
    client.post("/api/v1/users", json={"username": "alice"})

    response = client.post("/api/v1/users", json={"username": "alice"})

    assert response.status_code == 409
    assert response.json()["error"] == "Conflict"


def test_combined_registration_stores_csv(client: TestClient, database: Engine) -> None:
    response = client.post(
        "/api/v1/users",
        data={"username": "alice"},
        files={"file": ("health.CSV", HEART_RATE_CSV, "text/csv")},
    )

    assert response.status_code == 201
    assert response.json()["username"] == "alice"

    queued = client.get("/api/v1/users/alice/health-data")
    assert queued.status_code == 200
    assert queued.json()["status"] == "PENDING"
    assert queued.json()["rowsProcessed"] == 0
    assert client.get("/api/v1/users/alice/health-data/metrics").json()["items"] == []

    assert process_next_health_data(
        lambda: Session(database),
        WorkerSettings(batch_size=1),
    )

    with Session(database) as session:
        user = session.exec(select(User).where(User.username == "alice")).one()
        health_data = session.exec(
            select(HealthData).where(HealthData.user_id == user.id),
        ).one()
        assert health_data.raw_csv == HEART_RATE_CSV
        assert health_data.status == "COMPLETED"
        assert health_data.attempt_count == 1
        assert health_data.rows_processed == 4
        assert health_data.total_rows == 4
        metrics = session.exec(
            select(HealthMetric).where(
                HealthMetric.health_data_id == health_data.id,
            ),
        ).all()
        assert len(metrics) == 2
        assert [metric.value for metric in metrics] == [110.0, 104.0]
        assert [metric.value_max for metric in metrics] == [110.0, 120.0]
        assert [metric.value_min for metric in metrics] == [110.0, 90.0]
        assert [metric.source for metric in metrics] == [
            "Samsung Health",
            "Samsung Health",
        ]

    response_metrics = client.get("/api/v1/users/alice/health-data/metrics")
    assert [
        metric["metricType"] for metric in response_metrics.json()["items"]
    ] == [
        "heart_rate",
        "heart_rate",
    ]
    assert [metric["value_max"] for metric in response_metrics.json()["items"]] == [
        110.0,
        120.0,
    ]
    assert [metric["value_min"] for metric in response_metrics.json()["items"]] == [
        110.0,
        90.0,
    ]
    measured_at = datetime.fromisoformat(
        response_metrics.json()["items"][0]["measuredAt"],
    )
    assert measured_at == datetime(2026, 7, 22, 23, 50, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("filename", "content"),
    [("health.txt", b"not csv"), ("health.csv", b"")],
)
def test_combined_registration_rejects_invalid_files(
    client: TestClient,
    filename: str,
    content: bytes,
) -> None:
    response = client.post(
        "/api/v1/users",
        data={"username": "alice"},
        files={"file": (filename, content, "text/csv")},
    )

    assert response.status_code == 400
    assert response.json()["message"] == "File must be a non-empty CSV"
    assert client.get("/api/v1/users/alice").status_code == 404


def test_malformed_multipart_returns_structured_upload_error(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/users",
        content=b"not a multipart body",
        headers={"content-type": "multipart/form-data"},
    )

    assert response.status_code == 400
    assert response.json()["error"] == "Bad Request"
    assert response.json()["message"] == "File must be a non-empty CSV"


def test_unsupported_metric_type_does_not_create_user(client: TestClient) -> None:
    unsupported_csv = HEART_RATE_CSV.replace(
        b"tracker.heart_rate",
        b"tracker.step_count",
        1,
    )
    response = client.post(
        "/api/v1/users",
        data={"username": "alice"},
        files={"file": ("steps.csv", unsupported_csv, "text/csv")},
    )

    assert response.status_code == 400
    assert response.json()["message"] == "Unsupported metric type: step_count"
    assert client.get("/api/v1/users/alice").status_code == 404


def test_legacy_heart_rate_csv_leaves_extremes_empty(
    client: TestClient,
    database: Engine,
) -> None:
    client.post("/api/v1/users", json={"username": "alice"})
    response = client.post(
        "/api/v1/users/alice/health-data",
        files={"file": ("health.csv", LEGACY_HEART_RATE_CSV, "text/csv")},
    )

    assert response.status_code == 201
    assert process_next_health_data(
        lambda: Session(database),
        WorkerSettings(batch_size=1),
    )
    metrics = client.get("/api/v1/users/alice/health-data/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["items"][0]["value_max"] is None
    assert metrics.json()["items"][0]["value_min"] is None


def test_health_data_upload_conflict_and_ordered_metrics(
    client: TestClient,
    database: Engine,
) -> None:
    client.post("/api/v1/users", json={"username": "alice"})
    upload = client.post(
        "/api/v1/users/alice/health-data",
        files={"file": ("health.csv", HEART_RATE_CSV, "text/csv")},
    )

    assert upload.status_code == 201
    assert upload.json()["status"] == "PENDING"
    assert upload.json()["processingCompletedAt"] is None
    assert upload.json()["errorMessage"] is None

    conflict = client.post(
        "/api/v1/users/alice/health-data",
        files={"file": ("second.csv", HEART_RATE_CSV, "text/csv")},
    )
    assert conflict.status_code == 409
    assert client.get("/api/v1/users/alice/health-data/metrics").json()["items"] == []
    assert process_next_health_data(
        lambda: Session(database),
        WorkerSettings(batch_size=1),
    )

    with Session(database) as session:
        health_data = session.exec(select(HealthData)).one()
        session.add_all(
            [
                HealthMetric(
                    health_data_id=health_data.id,
                    metric_type="sleep",
                    measured_at=datetime(2026, 12, 2, tzinfo=UTC),
                    value=7.5,
                    attributes={"unit": "hours"},
                ),
                HealthMetric(
                    health_data_id=health_data.id,
                    metric_type="steps",
                    measured_at=datetime(2026, 12, 1, tzinfo=UTC),
                    value=5234,
                    attributes={"unit": "count"},
                ),
            ],
        )
        session.commit()

    metrics = client.get("/api/v1/users/alice/health-data/metrics")
    assert metrics.status_code == 200
    assert [metric["metricType"] for metric in metrics.json()["items"]] == [
        "heart_rate",
        "heart_rate",
        "steps",
        "sleep",
    ]
    assert metrics.json()["items"][0]["value"] == 110.0
    assert metrics.json()["items"][2]["attributes"] == {"unit": "count"}


def test_metrics_are_returned_in_pages_of_at_most_100(
    client: TestClient,
    database: Engine,
) -> None:
    client.post("/api/v1/users", json={"username": "alice"})
    with Session(database) as session:
        user = session.exec(select(User).where(User.username == "alice")).one()
        assert user.id is not None
        health_data = HealthData(
            raw_csv=b"",
            user_id=user.id,
            status="COMPLETED",
        )
        session.add(health_data)
        session.flush()
        assert health_data.id is not None
        session.add_all(
            [
                HealthMetric(
                    health_data_id=health_data.id,
                    metric_type="steps",
                    measured_at=datetime(2026, 1, 1, tzinfo=UTC)
                    + timedelta(seconds=index),
                    value=index,
                )
                for index in range(205)
            ],
        )
        session.commit()

    first_page = client.get("/api/v1/users/alice/health-data/metrics").json()
    second_page = client.get(
        "/api/v1/users/alice/health-data/metrics?limit=100&offset=100",
    ).json()
    final_page = client.get(
        "/api/v1/users/alice/health-data/metrics?limit=100&offset=200",
    ).json()

    assert len(first_page["items"]) == 100
    assert first_page["offset"] == 0
    assert first_page["hasMore"] is True
    assert len(second_page["items"]) == 100
    assert second_page["items"][0]["value"] == 100
    assert second_page["hasMore"] is True
    assert len(final_page["items"]) == 5
    assert final_page["items"][0]["value"] == 200
    assert final_page["hasMore"] is False
    assert (
        client.get("/api/v1/users/alice/health-data/metrics?limit=101").status_code
        == 422
    )


def test_metrics_empty_for_existing_user_and_unknown_user_is_not_found(
    client: TestClient,
) -> None:
    client.post("/api/v1/users", json={"username": "alice"})

    assert client.get("/api/v1/users/alice/health-data").json() is None
    empty_page = client.get("/api/v1/users/alice/health-data/metrics").json()
    assert empty_page["items"] == []
    assert empty_page["hasMore"] is False
    not_found = client.get("/api/v1/users/missing/health-data/metrics")
    assert not_found.status_code == 404
    assert not_found.json()["message"] == "User missing not found"


def test_parser_yields_configured_row_batches() -> None:
    batches = list(iter_samsung_health_csv_batches(HEART_RATE_CSV, batch_size=1))

    assert [batch.rows_processed for batch in batches] == [1, 1, 1, 1]
    assert [len(batch.metrics) for batch in batches] == [1, 1, 0, 0]


def test_worker_persists_progress_for_each_batch(
    database: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with Session(database) as session:
        user = User(username="progress-user")
        session.add(user)
        session.flush()
        assert user.id is not None
        session.add(
            HealthData(
                raw_csv=HEART_RATE_CSV,
                user_id=user.id,
                status="PENDING",
            ),
        )
        session.commit()

    original_commit_batch = health_data_worker._commit_batch
    persisted_progress: list[int] = []

    def record_progress(session_factory, claimed, batch, settings):
        committed = original_commit_batch(session_factory, claimed, batch, settings)
        if committed:
            with Session(database) as session:
                persisted_progress.append(session.exec(select(HealthData)).one().rows_processed)
        return committed

    monkeypatch.setattr(health_data_worker, "_commit_batch", record_progress)
    assert process_next_health_data(
        lambda: Session(database),
        WorkerSettings(batch_size=1),
    )

    assert persisted_progress == [1, 2, 3, 4]


def test_worker_retries_transient_failure(
    database: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with Session(database) as session:
        user = User(username="worker-user")
        session.add(user)
        session.flush()
        assert user.id is not None
        session.add(
            HealthData(
                raw_csv=HEART_RATE_CSV,
                user_id=user.id,
                status="PENDING",
            ),
        )
        session.commit()

    original_iterator = health_data_worker.iter_samsung_health_csv_batches
    calls = 0

    def fail_once(raw_csv: bytes, batch_size: int):
        nonlocal calls
        if calls == 0:
            calls += 1
            raise RuntimeError("temporary storage error")
        yield from original_iterator(raw_csv, batch_size)

    monkeypatch.setattr(
        health_data_worker,
        "iter_samsung_health_csv_batches",
        fail_once,
    )
    settings = WorkerSettings(
        batch_size=1,
        max_attempts=2,
        retry_base_seconds=0,
    )
    session_factory = lambda: Session(database)

    assert process_next_health_data(session_factory, settings)
    with Session(database) as session:
        queued = session.exec(select(HealthData)).one()
        assert queued.status == "PENDING"
        assert queued.attempt_count == 1
        assert session.exec(select(HealthMetric)).all() == []

    assert process_next_health_data(session_factory, settings)
    with Session(database) as session:
        completed = session.exec(select(HealthData)).one()
        assert completed.status == "COMPLETED"
        assert completed.attempt_count == 2
        assert completed.rows_processed == 4


def test_user_collection_get_is_not_implemented(client: TestClient) -> None:
    assert client.get("/api/v1/users").status_code == 405


def test_user_registration_openapi_documents_both_content_types(
    client: TestClient,
) -> None:
    operation = client.get("/openapi.json").json()["paths"]["/api/v1/users"]["post"]
    content = operation["requestBody"]["content"]

    assert set(content) == {"application/json", "multipart/form-data"}
    assert {"username", "password"} <= set(
        content["application/json"]["schema"]["properties"],
    )
    assert content["multipart/form-data"]["schema"]["required"] == [
        "username",
        "file",
    ]
