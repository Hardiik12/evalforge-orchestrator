"""Persist per-step execution metrics, evidence references, and simulation flags.

Revision ID: 004_step_result_persistence
Revises: 003_pg_immutability_triggers
Create Date: 2026-12-25T03:50:00.000000Z
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "004_step_result_persistence"
down_revision: str | None = "003_pg_immutability_triggers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workflow_steps", sa.Column("result_status", sa.String(length=32), nullable=True))
    op.add_column("workflow_steps", sa.Column("result_metrics", sa.JSON(), nullable=True))
    op.add_column("workflow_steps", sa.Column("evidence_references", sa.JSON(), nullable=True))
    op.add_column("workflow_steps", sa.Column("errors", sa.JSON(), nullable=True))
    op.add_column("workflow_steps", sa.Column("warnings", sa.JSON(), nullable=True))
    op.add_column("workflow_steps", sa.Column("execution_time_ms", sa.Integer(), nullable=True))
    op.add_column("workflow_steps", sa.Column("actual_cost_usd", sa.Float(), nullable=True))
    op.add_column("workflow_steps", sa.Column("is_simulated_cost", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("workflow_steps", "is_simulated_cost")
    op.drop_column("workflow_steps", "actual_cost_usd")
    op.drop_column("workflow_steps", "execution_time_ms")
    op.drop_column("workflow_steps", "warnings")
    op.drop_column("workflow_steps", "errors")
    op.drop_column("workflow_steps", "evidence_references")
    op.drop_column("workflow_steps", "result_metrics")
    op.drop_column("workflow_steps", "result_status")
