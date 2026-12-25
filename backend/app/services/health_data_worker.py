import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, delete, or_, select

from app.models import HealthData, HealthMetric
from app.services.samsung_health import (
    HealthDataCsvError,
    ParsedMetricBatch,
    count_samsung_health_csv_rows,
    iter_samsung_health_csv_batches,
)

logger = logging.getLogger(__name__)
SessionFactory = Callable[[], Session]


@dataclass(frozen=True)
class WorkerSettings:
    batch_size: int = 500
    max_attempts: int = 3
    retry_base_seconds: float = 5.0
    poll_interval_seconds: float = 1.0
    lease_seconds: int = 600

    @classmethod
    def from_environment(cls) -> "WorkerSettings":
        settings = cls(
            batch_size=int(os.getenv("HEALTH_DATA_BATCH_SIZE", "500")),
            max_attempts=int(os.getenv("HEALTH_DATA_MAX_ATTEMPTS", "3")),
            retry_base_seconds=float(
                os.getenv("HEALTH_DATA_RETRY_BASE_SECONDS", "5"),
            ),
            poll_interval_seconds=float(
                os.getenv("HEALTH_DATA_WORKER_POLL_SECONDS", "1"),
            ),
            lease_seconds=int(os.getenv("HEALTH_DATA_WORKER_LEASE_SECONDS", "600")),
        )
        if settings.batch_size < 1:
            raise ValueError("HEALTH_DATA_BATCH_SIZE must be greater than zero")
        if settings.max_attempts < 1:
            raise ValueError("HEALTH_DATA_MAX_ATTEMPTS must be greater than zero")
        if settings.retry_base_seconds < 0:
            raise ValueError("HEALTH_DATA_RETRY_BASE_SECONDS cannot be negative")
        if settings.poll_interval_seconds <= 0:
            raise ValueError("HEALTH_DATA_WORKER_POLL_SECONDS must be positive")
        if settings.lease_seconds <= 0:
            raise ValueError("HEALTH_DATA_WORKER_LEASE_SECONDS must be positive")
        return settings


@dataclass(frozen=True)
class ClaimedHealthData:
    id: int
    attempt_count: int


def process_next_health_data(
    session_factory: SessionFactory,
    settings: WorkerSettings,
) -> bool:
    """Claim and process one upload. Returns whether a queue row was handled."""
    claimed = _claim_next_health_data(session_factory, settings)
    if claimed is None:
        return False

    try:
        with session_factory() as session:
            health_data = session.exec(
                select(HealthData).where(
                    HealthData.id == claimed.id,
                    HealthData.attempt_count == claimed.attempt_count,
                    HealthData.status == "PROCESSING",
                ),
            ).first()
            if health_data is None:
                return True
            raw_csv = health_data.raw_csv

        total_rows = count_samsung_health_csv_rows(raw_csv)
        if not _save_total_rows(session_factory, claimed, total_rows, settings):
            return True

        for batch in iter_samsung_health_csv_batches(raw_csv, settings.batch_size):
            if not _commit_batch(session_factory, claimed, batch, settings):
                return True

        _mark_completed(session_factory, claimed, total_rows)
    except HealthDataCsvError as exc:
        _record_failure(
            session_factory,
            claimed,
            settings,
            error_message=str(exc),
            permanent=True,
        )
    except Exception:
        logger.exception("Unexpected error processing health-data upload %s", claimed.id)
        _record_failure(
            session_factory,
            claimed,
            settings,
            error_message="A temporary processing error occurred",
            permanent=False,
        )

    return True


def _claim_next_health_data(
    session_factory: SessionFactory,
    settings: WorkerSettings,
) -> ClaimedHealthData | None:
    now = datetime.now(UTC)
    eligible = or_(
        (HealthData.status == "PENDING")
        & or_(HealthData.next_attempt_at.is_(None), HealthData.next_attempt_at <= now),
        (HealthData.status == "PROCESSING")
        & or_(HealthData.lease_expires_at.is_(None), HealthData.lease_expires_at <= now),
    )

    with session_factory() as session:
        health_data = session.exec(
            select(HealthData)
            .where(eligible)
            .order_by(HealthData.uploaded_at, HealthData.id)
            .limit(1)
            .with_for_update(skip_locked=True),
        ).first()
        if health_data is None:
            return None

        if health_data.attempt_count >= settings.max_attempts:
            session.exec(
                delete(HealthMetric).where(
                    HealthMetric.health_data_id == health_data.id,
                ),
            )
            health_data.status = "FAILED"
            health_data.error_message = "Processing attempts were exhausted"
            health_data.processing_completed_at = now
            health_data.lease_expires_at = None
            health_data.next_attempt_at = None
            session.commit()
            logger.error("Health-data upload %s exhausted its processing attempts", health_data.id)
            return None

        session.exec(
            delete(HealthMetric).where(
                HealthMetric.health_data_id == health_data.id,
            ),
        )
        health_data.status = "PROCESSING"
        health_data.attempt_count += 1
        health_data.rows_processed = 0
        health_data.total_rows = None
        health_data.error_message = None
        health_data.processing_completed_at = None
        health_data.next_attempt_at = None
        health_data.lease_expires_at = now + timedelta(seconds=settings.lease_seconds)
        claimed = ClaimedHealthData(
            id=health_data.id,
            attempt_count=health_data.attempt_count,
        )
        session.commit()
        return claimed


def _save_total_rows(
    session_factory: SessionFactory,
    claimed: ClaimedHealthData,
    total_rows: int,
    settings: WorkerSettings,
) -> bool:
    with session_factory() as session:
        health_data = _locked_claim(session, claimed)
        if health_data is None:
            return False
        health_data.total_rows = total_rows
        health_data.lease_expires_at = datetime.now(UTC) + timedelta(
            seconds=settings.lease_seconds,
        )
        session.commit()
        return True


def _commit_batch(
    session_factory: SessionFactory,
    claimed: ClaimedHealthData,
    batch: ParsedMetricBatch,
    settings: WorkerSettings,
) -> bool:
    with session_factory() as session:
        health_data = _locked_claim(session, claimed)
        if health_data is None:
            return False

        session.add_all(
            [
                HealthMetric(
                    health_data_id=claimed.id,
                    metric_type=metric.metric_type,
                    source=metric.source,
                    measured_at=metric.measured_at,
                    value=metric.value,
                    value_max=metric.value_max,
                    value_min=metric.value_min,
                )
                for metric in batch.metrics
            ],
        )
        health_data.rows_processed += batch.rows_processed
        health_data.lease_expires_at = datetime.now(UTC) + timedelta(
            seconds=settings.lease_seconds,
        )
        session.commit()
        logger.info(
            "Processed %s/%s CSV rows for health-data upload %s",
            health_data.rows_processed,
            health_data.total_rows,
            claimed.id,
        )
        return True


def _mark_completed(
    session_factory: SessionFactory,
    claimed: ClaimedHealthData,
    total_rows: int,
) -> None:
    with session_factory() as session:
        health_data = _locked_claim(session, claimed)
        if health_data is None:
            return
        health_data.status = "COMPLETED"
        health_data.rows_processed = total_rows
        health_data.total_rows = total_rows
        health_data.processing_completed_at = datetime.now(UTC)
        health_data.lease_expires_at = None
        health_data.next_attempt_at = None
        health_data.error_message = None
        session.commit()


def _record_failure(
    session_factory: SessionFactory,
    claimed: ClaimedHealthData,
    settings: WorkerSettings,
    error_message: str,
    permanent: bool,
) -> None:
    now = datetime.now(UTC)
    with session_factory() as session:
        health_data = _locked_claim(session, claimed)
        if health_data is None:
            return

        session.exec(
            delete(HealthMetric).where(
                HealthMetric.health_data_id == claimed.id,
            ),
        )
        health_data.rows_processed = 0
        health_data.error_message = error_message[:4000]
        health_data.lease_expires_at = None

        if permanent or health_data.attempt_count >= settings.max_attempts:
            health_data.status = "FAILED"
            health_data.processing_completed_at = now
            health_data.next_attempt_at = None
        else:
            retry_delay = settings.retry_base_seconds * 2 ** (
                health_data.attempt_count - 1
            )
            health_data.status = "PENDING"
            health_data.processing_completed_at = None
            health_data.next_attempt_at = now + timedelta(seconds=retry_delay)

        session.commit()
        if health_data.status == "FAILED":
            logger.error(
                "Health-data upload %s failed: %s",
                claimed.id,
                health_data.error_message,
            )


def _locked_claim(
    session: Session,
    claimed: ClaimedHealthData,
) -> HealthData | None:
    health_data = session.exec(
        select(HealthData)
        .where(
            HealthData.id == claimed.id,
            HealthData.attempt_count == claimed.attempt_count,
            HealthData.status == "PROCESSING",
        )
        .with_for_update(),
    ).first()
    return health_data


def run_worker() -> None:
    from sqlmodel import Session as SQLModelSession

    from app.core.database import engine

    settings = WorkerSettings.from_environment()
    logger.info(
        "Health-data worker started (batch_size=%s, max_attempts=%s)",
        settings.batch_size,
        settings.max_attempts,
    )

    while True:
        try:
            handled = process_next_health_data(
                lambda: SQLModelSession(engine),
                settings,
            )
        except Exception:
            logger.exception("Health-data worker failed while polling")
            handled = False
        if not handled:
            time.sleep(settings.poll_interval_seconds)
