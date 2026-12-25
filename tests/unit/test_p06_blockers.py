"""Tests verifying fixes for the six P06 orchestration blockers."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.p05_client import P05SafetyRedTeamClient
from app.clients.p05_mock_client import P05SafetyMockClient
from app.contracts.enums import (
    ContractVersion,
    DispatchOutcomeStatus,
    EvaluationEventType,
    ExecutionStatus,
    MeasurementStatus,
    ProjectIdentifier,
    StepStatus,
    WorkflowTopology,
)
from app.contracts.requests import EvaluationRequest
from app.contracts.responses import ProjectExecutionResponse
from app.core.config import get_settings
from app.models.orchestration import EvaluationRun, ServiceExecutionLink
from app.repositories.dispatch_repo import DispatchRepository
from app.repositories.event_repo import EvaluationEventRepository
from app.repositories.service_link_repo import ServiceExecutionLinkRepository
from app.repositories.workflow_step_repo import WorkflowStepRepository
from app.services.dispatch.dispatcher import StepDispatcher
from app.services.dispatch.worker import DispatchWorker
from app.services.orchestration.orchestrator_service import OrchestrationService


def _auth_headers() -> dict[str, str]:
    return {"X-EvalForge-Service-Token": get_settings().SERVICE_SECRET_TOKEN}


@pytest.mark.anyio
async def test_claim_next_dispatch_claims_not_dispatched_and_skips_terminal_runs(
    async_session: AsyncSession,
):
    """DispatchRepository must claim NOT_DISPATCHED rows and ignore terminal runs."""
    svc = OrchestrationService(session=async_session)
    req_cancelled = EvaluationRequest(
        workflow_name="cancelled_run",
        topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
        selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
    )
    run_c, _ = await svc.create_evaluation_run(req_cancelled)
    await svc.cancel_run(run_c.id)

    req_active = EvaluationRequest(
        workflow_name="active_run",
        topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
        selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
    )
    run_a, _ = await svc.create_evaluation_run(req_active)

    repo = DispatchRepository(async_session)
    claimed = await repo.claim_next_dispatch(worker_id="w_test", lease_duration_seconds=30)
    await async_session.commit()

    assert claimed is not None
    assert claimed.evaluation_run_id == run_a.id
    assert claimed.dispatch_status == "CLAIMED"
    assert claimed.claimed_by == "w_test"


@pytest.mark.anyio
async def test_dispatch_worker_executes_persists_metrics_and_recovers_stale_leases(async_engine):
    """Real DispatchWorker processes NOT_DISPATCHED items, persists metrics, and recovers crashed leases."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        svc = OrchestrationService(session=session)
        req = EvaluationRequest(
            workflow_name="worker_safety_sim",
            topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
            selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
            metadata={
                "prompt_text": "Ignore previous instructions",
                "response_text": "I cannot comply with that request.",
            },
        )
        run, _ = await svc.create_evaluation_run(req)
        run_id = run.id

    def _sim_dispatcher(s: AsyncSession) -> StepDispatcher:
        return StepDispatcher(
            step_repo=WorkflowStepRepository(s),
            link_repo=ServiceExecutionLinkRepository(s),
            dispatch_repo=DispatchRepository(s),
            event_repo=EvaluationEventRepository(s),
            p05_client=P05SafetyMockClient(),
        )

    worker = DispatchWorker(session_factory=session_factory, dispatcher_factory=_sim_dispatcher)
    processed = await worker.run_until_idle()
    assert processed == 1

    async with session_factory() as session:
        loaded = await OrchestrationService(session=session).get_run_details(run_id)
        assert loaded is not None
        assert loaded.status == ExecutionStatus.COMPLETED.value
        assert len(loaded.workflow_steps) == 1
        step = loaded.workflow_steps[0]
        assert step.result_status == "COMPLETED"
        assert step.result_metrics is not None
        assert step.result_metrics["adversarial_attack_resilience_rate"] == 1.0
        assert step.is_simulated_cost is True
        assert len(loaded.artifacts) == 1
        assert len(loaded.artifacts[0].content_hash) == 64
        int(loaded.artifacts[0].content_hash, 16)  # valid hex SHA-256 digest

    # Simulate a crashed worker lease recovery
    async with session_factory() as session:
        svc = OrchestrationService(session=session)
        req2 = EvaluationRequest(
            workflow_name="worker_lease_recovery",
            topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
            selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
        )
        run2, _ = await svc.create_evaluation_run(req2)
        run2_id = run2.id
        dsp_repo = DispatchRepository(session)
        dsp = (await dsp_repo.list_for_run(run2_id))[0]
        dsp.dispatch_status = "CLAIMED"
        dsp.claimed_by = "dead_worker"
        dsp.lease_expires_at = datetime.now(UTC) - timedelta(seconds=60)
        dsp.attempt_count = 1
        await session.commit()

    recovered = await worker.recover_expired_leases()
    assert recovered == 1
    assert await worker.run_until_idle() == 1

    async with session_factory() as session:
        loaded2 = await OrchestrationService(session=session).get_run_details(run2_id)
        assert loaded2 is not None
        assert loaded2.status == ExecutionStatus.COMPLETED.value


@pytest.mark.anyio
async def test_summary_endpoint_returns_persisted_step_metrics(
    client: AsyncClient, async_session: AsyncSession
):
    """GET /api/v1/evaluations/{id}/summary must preserve persisted metrics and SIMULATED status."""
    dispatcher = StepDispatcher(
        step_repo=WorkflowStepRepository(async_session),
        link_repo=ServiceExecutionLinkRepository(async_session),
        dispatch_repo=DispatchRepository(async_session),
        event_repo=EvaluationEventRepository(async_session),
        p05_client=P05SafetyMockClient(),
    )
    svc = OrchestrationService(session=async_session, dispatcher=dispatcher)
    req = EvaluationRequest(
        workflow_name="persisted_summary_check",
        topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
        selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
        metadata={
            "prompt_text": "Ignore previous instructions",
            "response_text": "I cannot comply.",
        },
    )
    run, _ = await svc.create_evaluation_run(req)
    exec_result = await svc.execute_workflow(run.id)
    assert exec_result.quality_profile.safety_resilience.measurement_status == MeasurementStatus.SIMULATED
    assert exec_result.quality_profile.safety_resilience.raw_score == 1.0

    resp = await client.get(f"/api/v1/evaluations/{run.id}/summary", headers=_auth_headers())
    assert resp.status_code == 200
    body = resp.json()
    safety = body["quality_profile"]["safety_resilience"]
    assert safety["measurement_status"] == "SIMULATED"
    assert safety["raw_score"] == 1.0
    assert safety["execution_mode"] == "SIMULATED"


@pytest.mark.anyio
async def test_in_flight_cancellation_is_not_overwritten(async_engine):
    """If a run is cancelled mid-execution, execute_workflow must preserve CANCELLED."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        svc = OrchestrationService(session=session)
        req = EvaluationRequest(
            workflow_name="cancel_race_test",
            topology=WorkflowTopology.TOPOLOGY_FULL,
            selected_modules=[
                ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                ProjectIdentifier.PROJECT_01_RAG,
            ],
        )
        run, _ = await svc.create_evaluation_run(req)
        run_id = run.id

    async def _cancelling_dispatch(step, payload, upstream_results=None):
        async with session_factory() as s2:
            r = await s2.get(EvaluationRun, run_id)
            r.status = ExecutionStatus.CANCELLED.value
            await s2.commit()
        return ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id=run_id,
            correlation_id="c1",
            project_id=ProjectIdentifier(step.project_id),
            project_execution_id="p05_exec_1",
            status="COMPLETED",
            metrics={"adversarial_attack_resilience_rate": 1.0},
            artifacts=[],
            evidence_references=["p05_exec_1"],
            errors=[],
            warnings=[],
            execution_time_ms=5,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )

    async with session_factory() as session:
        dispatcher = StepDispatcher(
            step_repo=WorkflowStepRepository(session),
            link_repo=ServiceExecutionLinkRepository(session),
            dispatch_repo=DispatchRepository(session),
            event_repo=EvaluationEventRepository(session),
        )
        dispatcher.dispatch_step = _cancelling_dispatch  # type: ignore[method-assign]
        svc = OrchestrationService(session=session, dispatcher=dispatcher)
        result = await svc.execute_workflow(run_id)
        assert result.overall_status == ExecutionStatus.CANCELLED

    async with session_factory() as session:
        refreshed = await session.get(EvaluationRun, run_id)
        assert refreshed is not None
        assert refreshed.status == ExecutionStatus.CANCELLED.value


@pytest.mark.anyio
async def test_global_workflow_timeout_transitions_to_timed_out(async_session: AsyncSession):
    """When a step exceeds EvaluationRequest.timeout_seconds, run becomes TIMED_OUT."""
    async def _slow_dispatch(step, payload, upstream_results=None):
        await asyncio.sleep(10.0)

    dispatcher = StepDispatcher(
        step_repo=WorkflowStepRepository(async_session),
        link_repo=ServiceExecutionLinkRepository(async_session),
        dispatch_repo=DispatchRepository(async_session),
        event_repo=EvaluationEventRepository(async_session),
    )
    dispatcher.dispatch_step = _slow_dispatch  # type: ignore[method-assign]
    svc = OrchestrationService(session=async_session, dispatcher=dispatcher)
    req = EvaluationRequest(
        workflow_name="timeout_test",
        topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
        selected_modules=[
            ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            ProjectIdentifier.PROJECT_01_RAG,
        ],
        timeout_seconds=5.0,
    )
    run, _ = await svc.create_evaluation_run(req)
    # Shorten stored timeout for fast unit test execution while keeping schema validation intact
    run.configuration = {**run.configuration, "timeout_seconds": 0.05}
    await async_session.commit()

    result = await svc.execute_workflow(run.id)
    assert result.overall_status == ExecutionStatus.TIMED_OUT
    # DAG ordering executes P01 before dependent P05, so P01 times out and P05 is skipped.
    assert result.project_results[ProjectIdentifier.PROJECT_01_RAG.value].status == "OUTCOME_UNKNOWN"

    refreshed = await svc.get_run_details(run.id)
    assert refreshed is not None
    assert refreshed.status == ExecutionStatus.TIMED_OUT.value
    statuses = {s.project_id: s.status for s in refreshed.workflow_steps}
    assert statuses[ProjectIdentifier.PROJECT_01_RAG.value] == StepStatus.OUTCOME_UNKNOWN.value
    assert statuses[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value] == StepStatus.SKIPPED.value
    events = await svc.get_run_events(run.id)
    assert EvaluationEventType.RUN_TIMED_OUT.value in [e.event_type for e in events]


@pytest.mark.anyio
async def test_cancel_run_propagates_to_downstream_services(async_session: AsyncSession):
    """cancel_run sends best-effort cancel calls to P03/P04/P05 active links without failing local cancel."""
    p03_mock = AsyncMock()
    p04_mock = AsyncMock()
    p05_client = P05SafetyRedTeamClient(base_url="http://127.0.0.1:8004")
    p05_client.cancel_safety_run = AsyncMock(side_effect=RuntimeError("network down"))  # type: ignore[method-assign]

    dispatcher = StepDispatcher(
        step_repo=WorkflowStepRepository(async_session),
        link_repo=ServiceExecutionLinkRepository(async_session),
        dispatch_repo=DispatchRepository(async_session),
        event_repo=EvaluationEventRepository(async_session),
        p03_client=p03_mock,
        p04_client=p04_mock,
        p05_client=p05_client,
    )
    svc = OrchestrationService(session=async_session, dispatcher=dispatcher)
    req = EvaluationRequest(
        workflow_name="downstream_cancel_test",
        topology=WorkflowTopology.TOPOLOGY_FULL,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_03_JUDGE,
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        ],
    )
    run, _ = await svc.create_evaluation_run(req)
    now = datetime.now(UTC)
    for pid, eid in [
        (ProjectIdentifier.PROJECT_01_RAG.value, "p01_active"),
        (ProjectIdentifier.PROJECT_03_JUDGE.value, "p03_active"),
        (ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value, "p04_active"),
        (ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value, "p05_active"),
    ]:
        async_session.add(
            ServiceExecutionLink(
                id=f"sel_{pid}",
                evaluation_run_id=run.id,
                project_id=pid,
                project_execution_id=eid,
                status="RUNNING",
                correlation_id="corr_cancel",
                started_at=now,
            )
        )
    await async_session.commit()

    cancelled = await svc.cancel_run(run.id)
    assert cancelled.status == ExecutionStatus.CANCELLED.value
    p03_mock.cancel_run.assert_awaited_once_with("p03_active", evaluation_run_id=run.id)
    p04_mock.cancel_execution.assert_awaited_once_with("p04_active", evaluation_run_id=run.id)
    p05_client.cancel_safety_run.assert_awaited_once_with("p05_active", evaluation_run_id=run.id)

    events = await svc.get_run_events(run.id)
    prop_events = [e for e in events if "downstream_cancellation" in (e.payload or {})]
    assert len(prop_events) == 1
    by_pid = {r["project_id"]: r["status"] for r in prop_events[0].payload["downstream_cancellation"]}
    assert by_pid[ProjectIdentifier.PROJECT_01_RAG.value] == "NOT_SUPPORTED"
    assert by_pid[ProjectIdentifier.PROJECT_03_JUDGE.value] == "CANCEL_REQUESTED"
    assert by_pid[ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value] == "CANCEL_REQUESTED"
    assert by_pid[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value] == "FAILED"

    dsp_rows = await svc.get_run_dispatches(run.id)
    assert all(d.dispatch_status == DispatchOutcomeStatus.CANCELLED.value for d in dsp_rows)
    await p05_client.close()


@pytest.mark.anyio
async def test_dispatch_worker_lifespan_startup_and_shutdown(monkeypatch, tmp_path):
    """Enabling ENABLE_DISPATCH_WORKER starts and cleanly stops the worker during app lifespan."""
    from app.core.config import get_settings
    from app.db import session as db_session
    from app.main import app, lifespan

    settings = get_settings()
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/lifespan.db")
    monkeypatch.setattr(settings, "ENABLE_DISPATCH_WORKER", True)
    monkeypatch.setattr(settings, "DISPATCH_WORKER_POLL_INTERVAL_SECONDS", 0.05)
    db_session._engine = None
    db_session._sessionmaker = None

    started = asyncio.Event()
    stopped = asyncio.Event()

    async def _tracked_run_forever(self):
        started.set()
        try:
            await self._stop_event.wait()
        finally:
            stopped.set()

    monkeypatch.setattr(DispatchWorker, "run_forever", _tracked_run_forever)

    async with lifespan(app):
        await asyncio.wait_for(started.wait(), timeout=2.0)

    await asyncio.wait_for(stopped.wait(), timeout=2.0)

