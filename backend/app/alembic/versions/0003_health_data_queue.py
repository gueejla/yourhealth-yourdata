"""Add retry and progress state for queued health-data processing.

Revision ID: 0003_health_data_queue
Revises: 0002_metric_extremes
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_health_data_queue"
down_revision: str | None = "0002_metric_extremes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "health_data",
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "health_data",
        sa.Column("rows_processed", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("health_data", sa.Column("total_rows", sa.Integer(), nullable=True))
    op.add_column(
        "health_data",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "health_data",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_health_data_processing_queue",
        "health_data",
        ["status", "next_attempt_at", "lease_expires_at", "uploaded_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_health_data_processing_queue", table_name="health_data")
    op.drop_column("health_data", "lease_expires_at")
    op.drop_column("health_data", "next_attempt_at")
    op.drop_column("health_data", "total_rows")
    op.drop_column("health_data", "rows_processed")
    op.drop_column("health_data", "attempt_count")
