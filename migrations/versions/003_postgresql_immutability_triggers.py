"""PostgreSQL triggers for historical record deletion protection and terminal immutability.

Revision ID: 003_postgresql_immutability_triggers
Revises: 002_durable_dispatch_and_events
Create Date: 2026-11-11T17:10:00.000000Z

"""
from collections.abc import Sequence

from alembic import op

revision: str = "003_pg_immutability_triggers"
down_revision: str | None = "002_durable_dispatch_and_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # 1. Trigger function preventing UPDATE on terminal evaluation runs
    op.execute(
        """
        CREATE OR REPLACE FUNCTION fn_prevent_terminal_run_update()
        RETURNS TRIGGER AS $$
        BEGIN
            IF OLD.status IN ('COMPLETED', 'COMPLETED_WITH_FAILURES', 'FAILED', 'CANCELLED', 'TIMED_OUT') THEN
                IF NEW.status != OLD.status THEN
                    RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot modify evaluation run % in terminal state %', OLD.id, OLD.status;
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_prevent_terminal_run_update
        BEFORE UPDATE ON evaluation_runs
        FOR EACH ROW
        EXECUTE FUNCTION fn_prevent_terminal_run_update();
        """
    )

    # 2. Trigger function preventing DELETE on historical completed evaluation runs
    op.execute(
        """
        CREATE OR REPLACE FUNCTION fn_prevent_historical_run_deletion()
        RETURNS TRIGGER AS $$
        BEGIN
            IF OLD.status IN ('COMPLETED', 'COMPLETED_WITH_FAILURES') THEN
                RAISE EXCEPTION 'DELETION_PROTECTION: Cannot delete completed historical evaluation run %', OLD.id;
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_prevent_historical_run_deletion
        BEFORE DELETE ON evaluation_runs
        FOR EACH ROW
        EXECUTE FUNCTION fn_prevent_historical_run_deletion();
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("DROP TRIGGER IF EXISTS trg_prevent_historical_run_deletion ON evaluation_runs;")
    op.execute("DROP FUNCTION IF EXISTS fn_prevent_historical_run_deletion();")
    op.execute("DROP TRIGGER IF EXISTS trg_prevent_terminal_run_update ON evaluation_runs;")
    op.execute("DROP FUNCTION IF EXISTS fn_prevent_terminal_run_update();")
