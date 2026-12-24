"""Initial orchestration schema.

Revision ID: 001_initial_orchestration_schema
Revises:
Create Date: 2026-11-11T10:30:00.000000Z

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "001_initial_orchestration_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. evaluation_runs table
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("workflow_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("contract_version", sa.String(length=16), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_evaluation_runs_workflow_type"),
        "evaluation_runs",
        ["workflow_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_runs_status"),
        "evaluation_runs",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_runs_request_fingerprint"),
        "evaluation_runs",
        ["request_fingerprint"],
        unique=False,
    )

    # 2. service_execution_links table
    op.create_table(
        "service_execution_links",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("evaluation_run_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("project_execution_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["evaluation_run_id"],
            ["evaluation_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id",
            "project_execution_id",
            name="uq_service_link_project_execution_id",
        ),
    )
    op.create_index(
        op.f("ix_service_execution_links_evaluation_run_id"),
        "service_execution_links",
        ["evaluation_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_service_execution_links_project_id"),
        "service_execution_links",
        ["project_id"],
        unique=False,
    )

    # 3. workflow_steps table
    op.create_table(
        "workflow_steps",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("evaluation_run_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("step_name", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("input_reference", sa.String(length=256), nullable=True),
        sa.Column("output_reference", sa.String(length=256), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["evaluation_run_id"],
            ["evaluation_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_workflow_steps_evaluation_run_id"),
        "workflow_steps",
        ["evaluation_run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_workflow_steps_project_id"),
        "workflow_steps",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_workflow_steps_status"),
        "workflow_steps",
        ["status"],
        unique=False,
    )

    # 4. evidence_artifacts table
    op.create_table(
        "evidence_artifacts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("evaluation_run_id", sa.String(length=64), nullable=False),
        sa.Column("originating_project", sa.String(length=32), nullable=False),
        sa.Column("artifact_type", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.String(length=16), nullable=False),
        sa.Column("storage_reference", sa.String(length=256), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["evaluation_run_id"],
            ["evaluation_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_evidence_artifacts_evaluation_run_id"),
        "evidence_artifacts",
        ["evaluation_run_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("evidence_artifacts")
    op.drop_table("workflow_steps")
    op.drop_table("service_execution_links")
    op.drop_table("evaluation_runs")
