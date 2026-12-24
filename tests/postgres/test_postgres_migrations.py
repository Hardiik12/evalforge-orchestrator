"""Schema and constraint reflection tests."""

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.contracts.enums import ExecutionStatus, WorkflowTopology
from app.models.orchestration import EvaluationRun, ServiceExecutionLink


@pytest.mark.anyio
async def test_schema_constraints_and_tables(async_engine: AsyncEngine):
    """Verify all 4 canonical tables exist with primary keys and unique constraints."""
    async with async_engine.connect() as conn:
        def inspect_tables(sync_conn):
            inspector = inspect(sync_conn)
            tables = set(inspector.get_table_names())
            expected = {
                "evaluation_runs",
                "service_execution_links",
                "workflow_steps",
                "evidence_artifacts",
                "idempotency_records",
                "dispatch_records",
                "evaluation_events",
            }
            assert expected.issubset(tables)

            # Verify UniqueConstraint on service_execution_links (project_id, project_execution_id)
            uqs = inspector.get_unique_constraints("service_execution_links")
            uq_col_sets = [set(u["column_names"]) for u in uqs]
            assert {"project_id", "project_execution_id"} in uq_col_sets

            # Verify unique constraint on dispatch_records (dispatch_key)
            dsp_uqs = inspector.get_unique_constraints("dispatch_records")
            dsp_uq_cols = [set(u["column_names"]) for u in dsp_uqs]
            assert {"dispatch_key"} in dsp_uq_cols

            # Verify foreign keys
            fks = inspector.get_foreign_keys("workflow_steps")
            fk_targets = [fk["referred_table"] for fk in fks]
            assert "evaluation_runs" in fk_targets

        await conn.run_sync(inspect_tables)


@pytest.mark.anyio
async def test_service_execution_link_uniqueness_enforced(async_session: AsyncSession):
    """Verify that inserting duplicate (project_id, project_execution_id) violates unique constraint."""
    run = EvaluationRun(
        id="evr_uq_test_1",
        workflow_type=WorkflowTopology.TOPOLOGY_FULL,
        status=ExecutionStatus.QUEUED,
        request_fingerprint="fp_uq_test_123",
        contract_version="1.0.0",
        configuration={},
    )
    async_session.add(run)
    await async_session.commit()

    link1 = ServiceExecutionLink(
        id="lnk_1",
        evaluation_run_id=run.id,
        project_id="project_04_prompt_testing",
        project_execution_id="dup_exec_123",
        status=ExecutionStatus.RUNNING,
        correlation_id="corr_test_1",
    )
    async_session.add(link1)
    await async_session.commit()

    link2 = ServiceExecutionLink(
        id="lnk_2",
        evaluation_run_id=run.id,
        project_id="project_04_prompt_testing",
        project_execution_id="dup_exec_123",  # duplicate!
        status=ExecutionStatus.RUNNING,
        correlation_id="corr_test_2",
    )
    async_session.add(link2)
    with pytest.raises(IntegrityError):
        await async_session.commit()
    await async_session.rollback()
