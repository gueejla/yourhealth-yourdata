from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str | None = Field(default=None, max_length=255)

    @field_validator("username")
    @classmethod
    def username_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class ORMResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    @field_validator("*", mode="before")
    @classmethod
    def normalize_naive_datetime(cls, value: Any) -> Any:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class UserResponse(ORMResponse):
    id: int
    username: str
    created_at: datetime = Field(serialization_alias="createdAt")


class HealthDataResponse(ORMResponse):
    id: int
    status: str
    uploaded_at: datetime = Field(serialization_alias="uploadedAt")
    processing_completed_at: datetime | None = Field(
        serialization_alias="processingCompletedAt",
    )
    error_message: str | None = Field(serialization_alias="errorMessage")
    attempt_count: int = Field(serialization_alias="attemptCount")
    rows_processed: int = Field(serialization_alias="rowsProcessed")
    total_rows: int | None = Field(serialization_alias="totalRows")


class HealthMetricResponse(ORMResponse):
    id: int
    metric_type: str = Field(serialization_alias="metricType")
    source: str | None
    measured_at: datetime = Field(serialization_alias="measuredAt")
    value: float | None
    value_max: float | None
    value_min: float | None
    attributes: dict[str, Any] | None
    created_at: datetime = Field(serialization_alias="createdAt")


class HealthMetricPageResponse(BaseModel):
    items: list[HealthMetricResponse]
    limit: int
    offset: int
    has_more: bool = Field(serialization_alias="hasMore")
