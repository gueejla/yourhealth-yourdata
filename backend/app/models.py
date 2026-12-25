from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    Index,
    Integer,
    LargeBinary,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import JSON
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: int | None = Field(
        default=None,
        primary_key=True,
        sa_type=BigInteger().with_variant(Integer, "sqlite"),
    )
    username: str = Field(max_length=100, unique=True)
    password: str | None = Field(default=None, max_length=255)
    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        nullable=False,
        sa_column_kwargs={"server_default": func.now()},
    )


class HealthData(SQLModel, table=True):
    __tablename__ = "health_data"
    __table_args__ = (
        Index(
            "idx_health_data_processing_queue",
            "status",
            "next_attempt_at",
            "lease_expires_at",
            "uploaded_at",
        ),
    )

    id: int | None = Field(
        default=None,
        primary_key=True,
        sa_type=BigInteger().with_variant(Integer, "sqlite"),
    )
    raw_csv: bytes = Field(sa_type=LargeBinary, nullable=False)
    uploaded_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        nullable=False,
        sa_column_kwargs={"server_default": func.now()},
    )
    user_id: int = Field(foreign_key="users.id", unique=True)
    status: str = Field(
        default="PENDING",
        max_length=20,
        sa_column_kwargs={"server_default": "PENDING"},
    )
    processing_completed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
    )
    error_message: str | None = Field(default=None, sa_type=Text)
    attempt_count: int = Field(
        default=0,
        sa_type=Integer,
        nullable=False,
        sa_column_kwargs={"server_default": "0"},
    )
    rows_processed: int = Field(
        default=0,
        sa_type=Integer,
        nullable=False,
        sa_column_kwargs={"server_default": "0"},
    )
    total_rows: int | None = Field(default=None, sa_type=Integer)
    next_attempt_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
    )
    lease_expires_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
    )


class HealthMetric(SQLModel, table=True):
    __tablename__ = "health_metrics"
    __table_args__ = (
        Index("idx_health_metrics_health_data_id", "health_data_id"),
    )

    id: int | None = Field(
        default=None,
        primary_key=True,
        sa_type=BigInteger().with_variant(Integer, "sqlite"),
    )
    health_data_id: int = Field(
        foreign_key="health_data.id",
        ondelete="CASCADE",
    )
    metric_type: str = Field(max_length=64)
    source: str | None = Field(default=None, max_length=64)
    measured_at: datetime = Field(sa_type=DateTime(timezone=True))
    value: float | None = Field(default=None, sa_type=Float(precision=53))
    value_max: float | None = Field(default=None, sa_type=Float(precision=53))
    value_min: float | None = Field(default=None, sa_type=Float(precision=53))
    attributes: dict[str, Any] | None = Field(
        default=None,
        sa_type=JSON().with_variant(JSONB(), "postgresql"),
    )
    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        nullable=False,
        sa_column_kwargs={"server_default": func.now()},
    )
