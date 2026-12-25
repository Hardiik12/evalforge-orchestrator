"""Live PostgreSQL 15+ concurrency, durable dispatch, leasing, and trigger immutability tests."""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.contracts.enums import (
    DispatchOutcomeStatus,
    EvaluationEventType,
    ExecutionStatus,
    ProjectIdentifier,
    StepStatus,
    WorkflowTopology,
)
from app.contracts.requests import EvaluationRequest, ModelProviderConfig
from app.models.orchestration import (
    DispatchRecord,
    EvaluationRun,
    WorkflowStep,
)
from app.repositories.dispatch_repo import DispatchRepository
from app.repositories.event_repo import EvaluationEventRepository
from app.repositories.idempotency_repo import IdempotencyRepository
from app.services.dispatch.dispatcher import StepDispatcher
from app.services.orchestration.orchestrator_service import (
    IdempotencyConflictError,
    OrchestrationService,
)

PG_TEST_URL = os.environ.get(
    "POSTGRES_TEST_URL",
    "postgresql+asyncpg://hardik@127.0.0.1:5432/evalforge_orchestrator_test",
)


async def check_pg_available() -> bool:
    """Check whether local live PostgreSQL is reachable."""
    try:
        import asyncpg

        conn = await asyncpg.connect(
            "postgresql://hardik@127.0.0.1:5432/evalforge_orchestrator_test",
            timeout=1.0,
        )
        await conn.close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def pg_engine():
    """Create async engine for live PostgreSQL test database."""
    if not await check_pg_available():
        pytest.skip("Live PostgreSQL is not reachable in current environment.")

    engine = create_async_engine(PG_TEST_URL, pool_size=10, max_overflow=5)
    yield engine
    await engine.dispose()


@pytest.fixture
async def pg_session(pg_engine):
    """Provide isolated test session connected to live PostgreSQL."""
    session_factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        # Clean test tables
        await session.execute(
            text(
                "TRUNCATE evaluation_events, dispatch_records, idempotency_records, "
                "evidence_artifacts, workflow_steps, service_execution_links, evaluation_runs CASCADE;"
            )
        )
        await session.commit()
        yield session


# ==============================================================================
# 1. PostgreSQL Trigger Verification & Historical Deletion Protection
# ==============================================================================

@pytest.mark.anyio
async def test_pg_triggers_exist(pg_session: AsyncSession):
    """Verify PostgreSQL information_schema contains the immutability and deletion triggers."""
    res = await pg_session.execute(
        text(
            "SELECT trigger_name, event_manipulation, event_object_table "
            "FROM information_schema.triggers "
            "WHERE event_object_table = 'evaluation_runs';"
        )
    )
    triggers = res.fetchall()
    trigger_names = [t[0] for t in triggers]
    assert "trg_prevent_terminal_run_update" in trigger_names
    assert "trg_prevent_historical_run_deletion" in trigger_names


@pytest.mark.anyio
async def test_pg_historical_run_deletion_protection(pg_session: AsyncSession):
    """Verify PostgreSQL trigger rejects direct SQL DELETE on historical completed evaluation runs."""
    run_id = f"evr_del_test_{uuid.uuid4().hex[:8]}"
    run = EvaluationRun(
        id=run_id,
        workflow_type=WorkflowTopology.TOPOLOGY_FULL.value,
        status=ExecutionStatus.COMPLETED.value,
        request_fingerprint="fp_del_test",
        contract_version="1.0.0",
        configuration={"workflow_name": "del_protection_test"},
    )
    pg_session.add(run)
    await pg_session.commit()

    # Attempt direct SQL DELETE on completed run
    with pytest.raises(DBAPIError) as exc_info:
        await pg_session.execute(
            text(f"DELETE FROM evaluation_runs WHERE id = '{run_id}';")
        )
        await pg_session.commit()

    assert "DELETION_PROTECTION" in str(exc_info.value)
    await pg_session.rollback()


@pytest.mark.anyio
async def test_pg_terminal_run_update_protection(pg_session: AsyncSession):
    """Verify PostgreSQL trigger rejects direct SQL UPDATE tampering on terminal evaluation runs."""
    run_id = f"evr_term_test_{uuid.uuid4().hex[:8]}"
    run = EvaluationRun(
        id=run_id,
        workflow_type=WorkflowTopology.TOPOLOGY_FULL.value,
        status=ExecutionStatus.COMPLETED.value,
        request_fingerprint="fp_term_test",
        contract_version="1.0.0",
        configuration={"workflow_name": "term_protection_test"},
    )
    pg_session.add(run)
    await pg_session.commit()

    # Attempt to tamper status back to RUNNING
    with pytest.raises(DBAPIError) as exc_info:
        await pg_session.execute(
            text(f"UPDATE evaluation_runs SET status = 'RUNNING' WHERE id = '{run_id}';")
        )
        await pg_session.commit()

    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)
    await pg_session.rollback()


# ==============================================================================
# 2. Concurrent Idempotency Claims (PostgreSQL Unique Constraint)
# ==============================================================================

@pytest.mark.anyio
async def test_pg_concurrent_idempotency_claims(pg_engine):
    """Verify that multiple concurrent workers with the same idempotency key result in exactly 1 run."""
    session_factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)
    idempotency_key = f"pg_idem_key_{uuid.uuid4().hex[:12]}"
    shared_req = EvaluationRequest(
        workflow_name="pg_concurrent_idem_eval",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
        idempotency_key=idempotency_key,
    )

    async def worker_task(worker_id: str):
        async with session_factory() as session:
            svc = OrchestrationService(session=session)
            run, is_created = await svc.create_evaluation_run(shared_req, idempotency_key=idempotency_key)
            return run.id, is_created

    # Run 5 concurrent worker tasks
    results = await asyncio.gather(*[worker_task(f"w_{i}") for i in range(5)])

    run_ids = [r[0] for r in results]
    created_flags = [r[1] for r in results]

    # Exactly 1 run ID across all 5 workers
    assert len(set(run_ids)) == 1
    # Exactly one worker got is_created = True, the other 4 got False (idempotent replay)
    assert created_flags.count(True) == 1
    assert created_flags.count(False) == 4

    # Verify database state
    async with session_factory() as session:
        idemp_repo = IdempotencyRepository(session)
        rec = await idemp_repo.get_by_key(idempotency_key)
        assert rec is not None
        assert rec.evaluation_run_id == run_ids[0]


@pytest.mark.anyio
async def test_pg_idempotency_payload_conflict(pg_session: AsyncSession):
    """Verify reusing an idempotency key with mutated payload raises IdempotencyConflictError."""
    svc = OrchestrationService(session=pg_session)
    key = f"pg_conflict_key_{uuid.uuid4().hex[:8]}"

    req1 = EvaluationRequest(
        workflow_name="eval_original",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
        max_budget_usd=1.0,
    )
    run1, is_created1 = await svc.create_evaluation_run(req1, idempotency_key=key)
    assert is_created1 is True

    # Mutate payload
    req2 = EvaluationRequest(
        workflow_name="eval_mutated",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
        max_budget_usd=99.0,  # Mutated budget
    )
    with pytest.raises(IdempotencyConflictError) as exc:
        await svc.create_evaluation_run(req2, idempotency_key=key)

    assert exc.value.key == key
    assert exc.value.existing_run_id == run1.id


# ==============================================================================
# 3. PostgreSQL Concurrent Dispatch Claiming (SELECT FOR UPDATE SKIP LOCKED)
# ==============================================================================

@pytest.mark.anyio
async def test_pg_concurrent_dispatch_claiming_skip_locked(pg_engine):
    """Verify multiple independent workers using SELECT FOR UPDATE SKIP LOCKED claim disjoint dispatches."""
    session_factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)

    run_id = f"evr_dispatch_conc_{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)

    # Setup run and 2 pending dispatches (truncate prior test leftovers)
    async with session_factory() as session:
        await session.execute(
            text(
                "TRUNCATE evaluation_events, dispatch_records, idempotency_records, "
                "evidence_artifacts, workflow_steps, service_execution_links, evaluation_runs CASCADE;"
            )
        )
        run = EvaluationRun(
            id=run_id,
            workflow_type=WorkflowTopology.TOPOLOGY_FULL.value,
            status=ExecutionStatus.RUNNING.value,
            request_fingerprint="fp_conc_disp",
            contract_version="1.0.0",
            configuration={},
        )
        session.add(run)

        step1 = WorkflowStep(id="stp_1", evaluation_run_id=run_id, project_id="p1", step_name="s1", status="PENDING")
        step2 = WorkflowStep(id="stp_2", evaluation_run_id=run_id, project_id="p2", step_name="s2", status="PENDING")
        session.add_all([step1, step2])

        dsp1 = DispatchRecord(
            id="dsp_1", evaluation_run_id=run_id, workflow_step_id="stp_1",
            dispatch_key="key_1", payload_hash="h1", dispatch_status="PENDING",
            attempt_count=0, next_attempt_at=now,
        )
        dsp2 = DispatchRecord(
            id="dsp_2", evaluation_run_id=run_id, workflow_step_id="stp_2",
            dispatch_key="key_2", payload_hash="h2", dispatch_status="PENDING",
            attempt_count=0, next_attempt_at=now,
        )
        session.add_all([dsp1, dsp2])
        await session.commit()

    # Two concurrent workers racing to claim dispatches
    async def worker_claim(worker_name: str):
        async with session_factory() as session:
            repo = DispatchRepository(session)
            claimed = await repo.claim_next_dispatch(worker_id=worker_name, lease_duration_seconds=30)
            await session.commit()
            return claimed.id if claimed else None

    # Run both claims simultaneously
    claims = await asyncio.gather(
        worker_claim("worker_alpha"),
        worker_claim("worker_beta"),
    )

    # Both workers must claim disjoint records without collision or blocking
    assert len(set(claims)) == 2
    assert None not in claims
    assert set(claims) == {"dsp_1", "dsp_2"}


# ==============================================================================
# 4. Worker Lease Expiration & Stale Claim Recovery
# ==============================================================================

@pytest.mark.anyio
async def test_pg_worker_lease_expiration_and_recovery(pg_session: AsyncSession):
    """Verify safe stale-lease recovery: pre-dispatch retries, post-dispatch becomes OUTCOME_UNKNOWN."""
    run_id = f"evr_lease_{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)
    expired_lease = now - timedelta(seconds=120)

    run = EvaluationRun(
        id=run_id,
        workflow_type=WorkflowTopology.TOPOLOGY_FULL.value,
        status=ExecutionStatus.RUNNING.value,
        request_fingerprint="fp_lease",
        contract_version="1.0.0",
        configuration={},
    )
    pg_session.add(run)

    step_pre = WorkflowStep(id=f"stp_pre_{uuid.uuid4().hex[:6]}", evaluation_run_id=run_id, project_id="p04", step_name="s_pre", status="PENDING")
    step_post = WorkflowStep(id=f"stp_post_{uuid.uuid4().hex[:6]}", evaluation_run_id=run_id, project_id="p05", step_name="s_post", status="RUNNING")
    pg_session.add_all([step_pre, step_post])

    # Pre-dispatch expired CLAIMED lease (never sent downstream)
    dsp_pre = DispatchRecord(
        id=f"dsp_pre_{uuid.uuid4().hex[:6]}",
        evaluation_run_id=run_id,
        workflow_step_id=step_pre.id,
        dispatch_key=f"key_pre_{uuid.uuid4().hex[:6]}",
        payload_hash="h_pre",
        dispatch_status="CLAIMED",
        attempt_count=1,
        claimed_by="crashed_worker_999",
        claimed_at=expired_lease,
        lease_expires_at=expired_lease,
        next_attempt_at=now,
    )
    # Post-dispatch expired DISPATCHED lease (request may have reached downstream)
    dsp_post = DispatchRecord(
        id=f"dsp_post_{uuid.uuid4().hex[:6]}",
        evaluation_run_id=run_id,
        workflow_step_id=step_post.id,
        dispatch_key=f"key_post_{uuid.uuid4().hex[:6]}",
        payload_hash="h_post",
        dispatch_status="DISPATCHED",
        attempt_count=1,
        claimed_by="crashed_worker_888",
        claimed_at=expired_lease,
        lease_expires_at=expired_lease,
        next_attempt_at=now,
    )
    pg_session.add_all([dsp_pre, dsp_post])
    await pg_session.commit()

    repo = DispatchRepository(pg_session)

    # 1. claim_next_dispatch must NOT blindly reclaim expired CLAIMED/DISPATCHED leases
    premature_claim = await repo.claim_next_dispatch(worker_id="active_worker_001", lease_duration_seconds=60)
    assert premature_claim is None

    # 2. Explicit safe recovery transitions pre-dispatch -> PENDING, post-dispatch -> OUTCOME_UNKNOWN
    report = await repo.recover_stale_leases_detailed(max_attempts=3)
    await pg_session.commit()
    assert report.retried_pre_dispatch >= 1
    assert report.marked_outcome_unknown >= 1

    refreshed_post = await repo.get_by_id(dsp_post.id)
    assert refreshed_post is not None
    assert refreshed_post.dispatch_status == "OUTCOME_UNKNOWN"
    assert refreshed_post.last_error_code == "LEASE_EXPIRED_POST_DISPATCH"

    # 3. Only the safe pre-dispatch record is reclaimed by a new worker
    new_claim = await repo.claim_next_dispatch(worker_id="active_worker_001", lease_duration_seconds=60)
    await pg_session.commit()
    assert new_claim is not None
    assert new_claim.id == dsp_pre.id
    assert new_claim.claimed_by == "active_worker_001"
    assert new_claim.attempt_count == 2
    assert new_claim.lease_expires_at > now


# ==============================================================================
# 5. Duplicate Dispatch Rejection
# ==============================================================================

@pytest.mark.anyio
async def test_pg_duplicate_dispatch_key_rejection(pg_session: AsyncSession):
    """Verify database unique constraint uq_dispatch_records_dispatch_key rejects duplicates."""
    run_id = f"evr_dup_disp_{uuid.uuid4().hex[:8]}"
    run = EvaluationRun(
        id=run_id,
        workflow_type=WorkflowTopology.TOPOLOGY_FULL.value,
        status=ExecutionStatus.RUNNING.value,
        request_fingerprint="fp_dup_disp",
        contract_version="1.0.0",
        configuration={},
    )
    pg_session.add(run)

    step1 = WorkflowStep(id="stp_dup_1", evaluation_run_id=run_id, project_id="p1", step_name="s1", status="PENDING")
    pg_session.add(step1)

    dsp1 = DispatchRecord(
        id="dsp_uniq_1",
        evaluation_run_id=run_id,
        workflow_step_id="stp_dup_1",
        dispatch_key="unique_dispatch_token_xyz",
        payload_hash="h1",
        dispatch_status="PENDING",
    )
    pg_session.add(dsp1)
    await pg_session.commit()

    # Attempt to insert identical dispatch_key
    dsp2 = DispatchRecord(
        id="dsp_uniq_2",
        evaluation_run_id=run_id,
        workflow_step_id="stp_dup_1",
        dispatch_key="unique_dispatch_token_xyz",  # Duplicate key!
        payload_hash="h2",
        dispatch_status="PENDING",
    )
    pg_session.add(dsp2)
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()


# ==============================================================================
# 6. Event/State Atomicity & Ambiguous Downstream Outcome Handling
# ==============================================================================

@pytest.mark.anyio
async def test_pg_ambiguous_downstream_outcome_handling(pg_session: AsyncSession):
    """Verify ReadTimeout triggers OUTCOME_UNKNOWN, updates dispatch record, and prevents blind re-dispatch."""
    from app.clients.base import ServiceTimeoutError

    class MockAmbiguousP01Client:
        async def execute_evaluation(self, *args, **kwargs):
            raise ServiceTimeoutError(
                "Read timeout waiting for P01 response",
                details={"ambiguous_outcome": True},
            )

    run_id = f"evr_ambig_{uuid.uuid4().hex[:8]}"

    run = EvaluationRun(
        id=run_id,
        workflow_type=WorkflowTopology.TOPOLOGY_FULL.value,
        status=ExecutionStatus.RUNNING.value,
        request_fingerprint="fp_ambig",
        contract_version="1.0.0",
        configuration={"workflow_name": "ambiguous_test"},
    )
    pg_session.add(run)

    step = WorkflowStep(id="stp_ambig", evaluation_run_id=run_id, project_id="project_01_rag", step_name="s_rag", status="PENDING")
    pg_session.add(step)

    dsp = DispatchRecord(
        id="dsp_ambig",
        evaluation_run_id=run_id,
        workflow_step_id="stp_ambig",
        dispatch_key=f"dsp_{run_id}_project_01_rag",
        payload_hash="h_ambig",
        dispatch_status="CLAIMED",
    )
    pg_session.add(dsp)
    await pg_session.commit()

    from app.repositories.dispatch_repo import DispatchRepository
    from app.repositories.service_link_repo import ServiceExecutionLinkRepository
    from app.repositories.workflow_step_repo import WorkflowStepRepository

    step_repo = WorkflowStepRepository(pg_session)
    link_repo = ServiceExecutionLinkRepository(pg_session)
    disp_repo = DispatchRepository(pg_session)
    event_repo = EvaluationEventRepository(pg_session)

    dispatcher = StepDispatcher(
        step_repo=step_repo,
        link_repo=link_repo,
        dispatch_repo=disp_repo,
        event_repo=event_repo,
        p01_client=MockAmbiguousP01Client(),
    )

    res = await dispatcher.dispatch_step(step, {"query": "test"})
    await pg_session.commit()

    # Verify OUTCOME_UNKNOWN is explicitly returned and persisted
    assert res.status == "OUTCOME_UNKNOWN"
    assert "blind re-dispatch suppressed" in res.errors[0]

    updated_step = await step_repo.get_by_id(step.id)
    assert updated_step.status == StepStatus.OUTCOME_UNKNOWN.value
    assert updated_step.error_code == "OUTCOME_UNKNOWN"

    updated_dsp = await disp_repo.get_by_id(dsp.id)
    assert updated_dsp.dispatch_status == DispatchOutcomeStatus.OUTCOME_UNKNOWN.value

    # Verify event was recorded
    events = await event_repo.list_for_run(run_id)
    event_types = [e.event_type for e in events]
    assert EvaluationEventType.DISPATCH_OUTCOME_UNKNOWN.value in event_types
