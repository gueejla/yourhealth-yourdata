import json
import os

from fastapi import APIRouter, Depends, Query, Request
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from starlette.datastructures import FormData, UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.deps import get_session
from app.core.exceptions import APIError
from app.core.security import hash_password
from app.models import HealthData, HealthMetric, User
from app.schemas import (
    HealthDataResponse,
    HealthMetricPageResponse,
    UserCreate,
    UserResponse,
)
from app.services.samsung_health import (
    HealthDataCsvError,
    validate_samsung_health_csv,
)

router = APIRouter(prefix="/users", tags=["users"])

_USER_REGISTRATION_OPENAPI = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": UserCreate.model_json_schema()},
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["username", "file"],
                    "properties": {
                        "username": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 100,
                        },
                        "file": {"type": "string", "format": "binary"},
                    },
                },
            },
        },
    },
}


@router.post(
    "",
    response_model=UserResponse,
    status_code=201,
    openapi_extra=_USER_REGISTRATION_OPENAPI,
)
async def create_user(
    request: Request,
    session: Session = Depends(get_session),
) -> User:
    content_type = (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
    )

    if content_type == "application/json":
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise APIError(400, "Bad Request", "Invalid JSON request body") from exc

        user_data = _validate_user(body)
        _ensure_username_available(session, user_data.username)
        user = User(
            username=user_data.username,
            password=(
                hash_password(user_data.password)
                if user_data.password is not None
                else None
            ),
        )
        _save_user(session, user)
        return user

    if content_type == "multipart/form-data":
        form = await _parse_multipart_form(request)
        try:
            user_data = _validate_user({"username": form.get("username")})
            raw_csv = await _read_csv(form.get("file"))
            _validate_health_csv(raw_csv)
            _ensure_username_available(session, user_data.username)

            user = User(username=user_data.username)
            try:
                session.add(user)
                session.flush()
                if user.id is None:
                    raise RuntimeError("Database did not assign a user ID")
                health_data = HealthData(
                    raw_csv=raw_csv,
                    user_id=user.id,
                    status="PENDING",
                )
                session.add(health_data)
                session.commit()
                session.refresh(user)
            except IntegrityError as exc:
                session.rollback()
                _raise_integrity_conflict(exc, user_data.username)
            return user
        finally:
            await form.close()

    raise APIError(400, "Bad Request", "Expected JSON or multipart form data")


@router.get("/{username}", response_model=UserResponse)
def get_user(
    username: str,
    session: Session = Depends(get_session),
) -> User:
    return _get_user(session, username)


@router.post(
    "/{username}/health-data",
    response_model=HealthDataResponse,
    status_code=201,
)
async def upload_health_data(
    username: str,
    request: Request,
    session: Session = Depends(get_session),
) -> HealthData:
    user = _get_user(session, username)
    if user.id is None:
        raise RuntimeError("Persisted user is missing its database ID")
    existing = session.exec(
        select(HealthData).where(HealthData.user_id == user.id),
    ).first()
    if existing is not None:
        raise _health_data_conflict(username)

    form = await _parse_multipart_form(request)
    try:
        raw_csv = await _read_csv(form.get("file"))
        _validate_health_csv(raw_csv)
        health_data = HealthData(
            raw_csv=raw_csv,
            user_id=user.id,
            status="PENDING",
        )
        try:
            session.add(health_data)
            session.commit()
            session.refresh(health_data)
        except IntegrityError as exc:
            session.rollback()
            _raise_integrity_conflict(exc, username)
        return health_data
    finally:
        await form.close()


@router.get(
    "/{username}/health-data",
    response_model=HealthDataResponse | None,
)
def get_health_data(
    username: str,
    session: Session = Depends(get_session),
) -> HealthData | None:
    user = _get_user(session, username)
    if user.id is None:
        raise RuntimeError("Persisted user is missing its database ID")
    health_data = session.exec(
        select(HealthData).where(HealthData.user_id == user.id),
    ).first()
    return health_data


@router.get(
    "/{username}/health-data/metrics",
    response_model=HealthMetricPageResponse,
)
def get_health_metrics(
    username: str,
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> HealthMetricPageResponse:
    user = _get_user(session, username)
    if user.id is None:
        raise RuntimeError("Persisted user is missing its database ID")
    health_data = session.exec(
        select(HealthData).where(HealthData.user_id == user.id),
    ).first()
    if health_data is None or health_data.status != "COMPLETED":
        return HealthMetricPageResponse(
            items=[],
            limit=limit,
            offset=offset,
            has_more=False,
        )

    metrics = session.exec(
        select(HealthMetric)
        .where(HealthMetric.health_data_id == health_data.id)
        .order_by(HealthMetric.measured_at.asc(), HealthMetric.id.asc())
        .offset(offset)
        .limit(limit + 1),
    ).all()
    has_more = len(metrics) > limit
    return HealthMetricPageResponse(
        items=metrics[:limit],
        limit=limit,
        offset=offset,
        has_more=has_more,
    )


def _validate_user(body: object) -> UserCreate:
    try:
        return UserCreate.model_validate(body)
    except ValidationError as exc:
        raise _user_validation_error(exc) from exc


def _user_validation_error(exc: ValidationError) -> APIError:
    field_errors: dict[str, str] = {}
    for error in exc.errors():
        field = str(error["loc"][0]) if error["loc"] else "request"
        error_type = error["type"]
        if error_type == "value_error":
            message = str(error.get("ctx", {}).get("error", "invalid value"))
        elif error_type in {"missing", "string_too_short"} and field == "username":
            message = "must not be blank"
        elif error_type == "string_too_long":
            message = f"must be at most {error['ctx']['max_length']} characters"
        elif error_type == "string_type":
            message = "must be a string"
        elif error_type == "missing":
            message = "field is required"
        else:
            message = "invalid value"
        field_errors[field] = message

    return APIError(
        400,
        "Bad Request",
        "Validation failed",
        field_errors=field_errors,
    )


async def _read_csv(file_value: object) -> bytes:
    if not isinstance(file_value, UploadFile):
        raise _invalid_file_error()
    filename = file_value.filename
    if not filename or not filename.lower().endswith(".csv"):
        raise _invalid_file_error()

    max_upload_bytes = int(os.getenv("HEALTH_DATA_MAX_UPLOAD_BYTES", "10485760"))
    if max_upload_bytes < 1:
        raise RuntimeError("HEALTH_DATA_MAX_UPLOAD_BYTES must be positive")
    raw_csv = await file_value.read(max_upload_bytes + 1)
    if len(raw_csv) > max_upload_bytes:
        raise APIError(
            413,
            "Payload Too Large",
            f"CSV file exceeds the {max_upload_bytes}-byte upload limit",
        )
    if not raw_csv:
        raise _invalid_file_error()
    return raw_csv


async def _parse_multipart_form(request: Request) -> FormData:
    try:
        return await request.form()
    except StarletteHTTPException as exc:
        if exc.status_code == 400:
            raise _invalid_file_error() from exc
        raise


def _invalid_file_error() -> APIError:
    return APIError(
        400,
        "Bad Request",
        "File must be a non-empty CSV",
    )


def _validate_health_csv(raw_csv: bytes) -> None:
    try:
        validate_samsung_health_csv(raw_csv)
    except HealthDataCsvError as exc:
        raise APIError(400, "Bad Request", str(exc)) from exc


def _get_user(session: Session, username: str) -> User:
    user = session.exec(
        select(User).where(User.username == username),
    ).first()
    if user is None:
        raise APIError(404, "Not Found", f"User {username} not found")
    return user


def _ensure_username_available(session: Session, username: str) -> None:
    if session.exec(select(User).where(User.username == username)).first() is not None:
        raise APIError(409, "Conflict", f"User {username} already exists")


def _save_user(session: Session, user: User) -> None:
    try:
        session.add(user)
        session.commit()
        session.refresh(user)
    except IntegrityError as exc:
        session.rollback()
        _raise_integrity_conflict(exc, user.username)


def _raise_integrity_conflict(exc: IntegrityError, username: str) -> None:
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    database_error = str(exc.orig)
    if (
        constraint_name == "users_username_key"
        or "users.username" in database_error
    ):
        raise APIError(409, "Conflict", f"User {username} already exists") from exc
    if (
        constraint_name == "health_data_user_id_key"
        or "health_data.user_id" in database_error
    ):
        raise _health_data_conflict(username) from exc
    raise exc


def _health_data_conflict(username: str) -> APIError:
    return APIError(
        409,
        "Conflict",
        f"User {username} already has health data",
    )
