"""Durable dispatch, idempotency records, and evaluation events schema.

Revision ID: 002_durable_dispatch_and_events
Revises: 001_initial_orchestration_schema
Create Date: 2026-11-11T16:45:00.000000Z

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "002_durable_dispatch_and_events"
down_revision: str | None = "001_initial_orchestration_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. idempotency_records
    op.create_table(
        "idempotency_records",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("evaluation_run_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["evaluation_run_id"],
            ["evaluation_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_idempotency_records_key"),
    )
    op.create_index(
        op.f("ix_idempotency_records_idempotency_key"),
        "idempotency_records",
        ["idempotency_key"],
        unique=True,
    )
    op.create_index(
        op.f("ix_idempotency_records_evaluation_run_id"),
        "idempotency_records",
        ["evaluation_run_id"],
        unique=False,
    )

    # 2. dispatch_records
    op.create_table(
        "dispatch_records",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("evaluation_run_id", sa.String(length=64), nullable=False),
        sa.Column("workflow_step_id", sa.String(length=64), nullable=False),
        sa.Column("dispatch_key", sa.String(length=128), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("dispatch_status", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_by", sa.String(length=64), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["evaluation_run_id"],
            ["evaluation_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_step_id"],
            ["workflow_steps.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dispatch_key", name="uq_dispatch_records_dispatch_key"),
    )
    op.create_index(
        op.f("ix_dispatch_records_dispatch_key"),
        "dispatch_records",
        ["dispatch_key"],
        unique=True,
    )
    op.create_index(
        op.f("ix_dispatch_records_evaluation_run_id"),
        "dispatch_records",
        ["evaluation_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dispatch_records_workflow_step_id"),
        "dispatch_records",
        ["workflow_step_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dispatch_records_dispatch_status"),
        "dispatch_records",
        ["dispatch_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dispatch_records_next_attempt_at"),
        "dispatch_records",
        ["next_attempt_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dispatch_records_lease_expires_at"),
        "dispatch_records",
        ["lease_expires_at"],
        unique=False,
    )

    # 3. evaluation_events
    op.create_table(
        "evaluation_events",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("evaluation_run_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["evaluation_run_id"],
            ["evaluation_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_evaluation_events_evaluation_run_id"),
        "evaluation_events",
        ["evaluation_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_events_event_type"),
        "evaluation_events",
        ["event_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_events_created_at"),
        "evaluation_events",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("evaluation_events")
    op.drop_table("dispatch_records")
    op.drop_table("idempotency_records")

