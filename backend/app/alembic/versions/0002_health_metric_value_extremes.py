"""Add optional heart-rate extrema to health metrics.

Revision ID: 0002_metric_extremes
Revises: 0001_initial_schema
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_metric_extremes"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("health_metrics", sa.Column("value_max", sa.Float(), nullable=True))
    op.add_column("health_metrics", sa.Column("value_min", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("health_metrics", "value_min")
    op.drop_column("health_metrics", "value_max")
