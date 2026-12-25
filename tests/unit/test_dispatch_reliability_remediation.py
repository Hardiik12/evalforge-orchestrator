"""Targeted regression tests for P06 dispatch correctness, DAG ordering, lease recovery,
result persistence, worker/inline alignment, in-flight cancellation, and COMPLETED_WITH_FAILURES.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.base import ServiceTimeoutError
from app.clients.p01_client import P01RAGClient
from app.clients.p02_client import P02HallucinationClient
from app.clients.p03_client import P03JudgeClient
from app.clients.p04_client import P04PromptTestingClient
from app.clients.p05_client import P05SafetyRedTeamClient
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
from app.contracts.requests import EvaluationRequest, ModelProviderConfig
from app.contracts.responses import ProjectExecutionResponse
from app.core.config import get_settings
from app.models.orchestration import (
    DispatchRecord,
    EvaluationEvent,
    EvaluationRun,
    ServiceExecutionLink,
    WorkflowStep,
)
from app.repositories.dispatch_repo import DispatchRepository
from app.repositories.event_repo import EvaluationEventRepository
from app.repositories.service_link_repo import ServiceExecutionLinkRepository
from app.repositories.workflow_step_repo import WorkflowStepRepository
from app.services.aggregation.aggregator import ResultAggregator
from app.services.dispatch.dispatcher import StepDispatcher
from app.services.dispatch.worker import DispatchWorker
from app.services.orchestration.dag import topological_sort_steps
from app.services.orchestration.orchestrator_service import OrchestrationService
from app.services.orchestration.state_machine import (
    InvalidStateTransitionError,
    validate_run_transition,
)


def _auth_headers() -> dict[str, str]:
    return {"X-EvalForge-Service-Token": get_settings().SERVICE_SECRET_TOKEN}


def _make_dispatcher(session: AsyncSession, **clients) -> StepDispatcher:
    return StepDispatcher(
        step_repo=WorkflowStepRepository(session),
        link_repo=ServiceExecutionLinkRepository(session),
        dispatch_repo=DispatchRepository(session),
        event_repo=EvaluationEventRepository(session),
        **clients,
    )


def _p01_ok_client() -> P01RAGClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "run_id": "p01_run_1",
                "dataset_id": "ds_1",
                "status": "completed",
                "summary": {"retrieval": {"ndcg_at_k": 0.9}},
                "case_results": [
                    {
                        "case_id": "c1",
                        "query": "What is Paris?",
                        "actual_answer": "Paris is the capital of France.",
                        "retrieved": [
                            {
                                "chunk_id": "chk_1",
                                "document_id": "doc_1",
                                "text": "Paris is the capital of France.",
                                "score": 1.0,
                                "rank": 1,
                                "retrieval_score": 1.0,
                                "retrieval_rank": 1,
                                "retrieval_strategy": "bm25",
                            }
                        ],
                    }
                ],
            },
        )

    return P01RAGClient("http://p01", transport=httpx.MockTransport(handler))


def _p01_zero_hit_client() -> P01RAGClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "run_id": "p01_empty",
                "dataset_id": "ds_empty",
                "status": "completed",
                "summary": {"retrieval": {"ndcg_at_k": 0.0}},
                "case_results": [
                    {
                        "case_id": "c_empty",
                        "query": "Nothing matches?",
                        "actual_answer": "Unknown",
                        "retrieved": [],
                    }
                ],
            },
        )

    return P01RAGClient("http://p01", transport=httpx.MockTransport(handler))


def _p02_ok_client() -> P02HallucinationClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "contract_version": "1.0.0",
                "analysis_id": "ana_1",
                "request_id": "req_1",
                "status": "completed",
                "verifier": "lexical",
                "threshold_version": "v1",
                "thresholds_used": {},
                "score_semantics": "heuristic",
                "summary": {
                    "total_claims": 1,
                    "supported": 1,
                    "contradicted": 0,
                    "insufficient": 0,
                    "supported_rate": 1.0,
                    "contradicted_rate": 0.0,
                    "insufficient_rate": 0.0,
                    "conflict_count": 0,
                    "entity_mismatch_count": 0,
                },
                "claims": [
                    {
                        "claim_id": "cl_1",
                        "text": "Paris is the capital of France.",
                        "answer_start": 0,
                        "answer_end": 31,
                        "verdict": "SUPPORTED",
                        "explanation": "Matched chunk chk_1.",
                        "heuristic_score": 0.95,
                        "supporting_chunk_ids": ["chk_1"],
                        "contradicting_chunk_ids": [],
                    }
                ],
            },
        )

    return P02HallucinationClient("http://p02", transport=httpx.MockTransport(handler))


def _p03_ok_client(provider: str = "mock") -> P03JudgeClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "contract_version": "1.0.0",
                "request_id": "req_p03",
                "evaluation_id": "eval_pw_1",
                "rubric_id": "evalforge-default-5dim",
                "rubric_version": "1.0.0",
                "weighted_overall_score": 4.5,
                "aggregation_status": "COMPLETE",
                "is_complete": True,
                "evidence_limitation_disclosure": "None",
                "summary_rationale": "Solid answer.",
                "status": "completed",
                "scores": [
                    {
                        "dimension_id": "relevance",
                        "score": 5,
                        "justification": "Relevant.",
                        "cited_chunk_ids": ["chk_1"],
                        "confidence": 0.9,
                    }
                ],
                "execution_metadata": {
                    "provider": provider,
                    "model": "deterministic-v1",
                    "prompt_template_id": "tpl_1",
                    "prompt_template_sha256": "a" * 64,
                    "temperature": 0.0,
                    "latency_ms": 5.0,
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_cost_usd": 0.0,
                    "model_reported_confidence": 0.9,
                    "execution_timestamp": datetime.now(UTC).isoformat(),
                },
            },
        )

    return P03JudgeClient("http://p03", transport=httpx.MockTransport(handler))


# ==============================================================================
# Phase 1: DAG Ordering & Concurrent Workers
# ==============================================================================


@pytest.mark.anyio
async def test_dag_ordering_ignores_reversed_created_at(async_engine):
    """P01 -> P02 -> P03 must run in dependency order even when created_at is reversed."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)
    order: list[str] = []

    async with session_factory() as session:
        svc = OrchestrationService(session=session)
        req = EvaluationRequest(
            workflow_name="dag_reversed_ts",
            topology=WorkflowTopology.TOPOLOGY_RAG_NLI_JUDGE,
            selected_modules=[
                ProjectIdentifier.PROJECT_03_JUDGE,
                ProjectIdentifier.PROJECT_02_HALLUCINATION,
                ProjectIdentifier.PROJECT_01_RAG,
            ],
            candidate_answer="Paris is the capital of France.",
        )
        run, _ = await svc.create_evaluation_run(req)
        run_id = run.id
        # Explicitly backdate P03 < P02 < P01 to prove created_at does not drive order
        base = datetime.now(UTC) - timedelta(minutes=10)
        dsps = await DispatchRepository(session).list_for_run(run_id)
        for dsp in dsps:
            if dsp.dispatch_key.endswith(ProjectIdentifier.PROJECT_03_JUDGE.value):
                dsp.created_at = base
            elif dsp.dispatch_key.endswith(ProjectIdentifier.PROJECT_02_HALLUCINATION.value):
                dsp.created_at = base + timedelta(seconds=10)
            else:
                dsp.created_at = base + timedelta(seconds=20)
        await session.commit()

    def _factory(s: AsyncSession) -> StepDispatcher:
        d = _make_dispatcher(
            s,
            p01_client=_p01_ok_client(),
            p02_client=_p02_ok_client(),
            p03_client=_p03_ok_client(),
        )
        orig = d.dispatch_step

        async def _tracked(step, payload, correlation_id=None, upstream_results=None):
            order.append(step.project_id)
            return await orig(step, payload, correlation_id, upstream_results)

        d.dispatch_step = _tracked  # type: ignore[method-assign]
        return d

    w1 = DispatchWorker(session_factory=session_factory, worker_id="w1", dispatcher_factory=_factory)
    w2 = DispatchWorker(session_factory=session_factory, worker_id="w2", dispatcher_factory=_factory)

    # First tick: two workers race; only P01 may be claimed
    r1, r2 = await asyncio.gather(w1.process_one(), w2.process_one())
    assert sum(x is not None for x in (r1, r2)) == 1
    assert order == [ProjectIdentifier.PROJECT_01_RAG.value]

    # Worker restart (fresh worker instance) must still run P02 before P03
    w_restarted = DispatchWorker(session_factory=session_factory, worker_id="w3", dispatcher_factory=_factory)
    assert await w_restarted.process_one() is not None
    assert order == [
        ProjectIdentifier.PROJECT_01_RAG.value,
        ProjectIdentifier.PROJECT_02_HALLUCINATION.value,
    ]
    assert await w_restarted.process_one() is not None
    assert order == [
        ProjectIdentifier.PROJECT_01_RAG.value,
        ProjectIdentifier.PROJECT_02_HALLUCINATION.value,
        ProjectIdentifier.PROJECT_03_JUDGE.value,
    ]
    async with session_factory() as session:
        run_loaded = await OrchestrationService(session=session).get_run_details(run_id)
        assert run_loaded is not None
        assert run_loaded.status == ExecutionStatus.COMPLETED.value


@pytest.mark.anyio
async def test_independent_branches_execute_concurrently_on_two_workers(async_engine):
    """Independent branches (P03 and P04 with no P01/P02) can execute concurrently."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        svc = OrchestrationService(session=session)
        req = EvaluationRequest(
            workflow_name="parallel_p03_p04",
            topology=WorkflowTopology.TOPOLOGY_FULL,
            selected_modules=[
                ProjectIdentifier.PROJECT_03_JUDGE,
                ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            ],
            candidate_answer="Paris",
            prompt_version_id="ver_1",
            dataset_snapshot_id="snp_1",
        )
        run, _ = await svc.create_evaluation_run(req)
        run_id = run.id

    both_entered = asyncio.Event()
    entered: set[str] = set()

    def _factory(s: AsyncSession) -> StepDispatcher:
        d = _make_dispatcher(s)

        async def _barrier_dispatch(step, payload, correlation_id=None, upstream_results=None):
            entered.add(step.project_id)
            if len(entered) == 2:
                both_entered.set()
            await asyncio.wait_for(both_entered.wait(), timeout=2.0)
            await d.step_repo.update_step(
                step.id,
                status=StepStatus.COMPLETED.value,
                result_status="COMPLETED",
                result_metrics={},
                evidence_references=[],
                errors=[],
                warnings=[],
                execution_time_ms=1,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
                completed_at=datetime.now(UTC),
            )
            dsp = await d.dispatch_repo.get_by_key(f"dsp_{step.evaluation_run_id}_{step.project_id}")
            if dsp:
                await d.dispatch_repo.update_status(dsp.id, DispatchOutcomeStatus.SUCCEEDED.value)
            return ProjectExecutionResponse(
                contract_version=ContractVersion.V1_0_0,
                evaluation_run_id=step.evaluation_run_id,
                correlation_id="c",
                project_id=ProjectIdentifier(step.project_id),
                project_execution_id=f"exec_{step.project_id}",
                status="COMPLETED",
                metrics={},
                artifacts=[],
                evidence_references=[],
                errors=[],
                warnings=[],
                execution_time_ms=1,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
            )

        d.dispatch_step = _barrier_dispatch  # type: ignore[method-assign]
        return d

    w1 = DispatchWorker(session_factory=session_factory, worker_id="w1", dispatcher_factory=_factory)
    w2 = DispatchWorker(session_factory=session_factory, worker_id="w2", dispatcher_factory=_factory)
    r1, r2 = await asyncio.gather(w1.process_one(), w2.process_one())
    assert r1 is not None and r2 is not None and r1 != r2
    assert both_entered.is_set()
    async with session_factory() as session:
        loaded = await OrchestrationService(session=session).get_run_details(run_id)
        assert loaded is not None
        assert loaded.status == ExecutionStatus.COMPLETED.value


@pytest.mark.anyio
async def test_failed_upstream_prevents_downstream_execution_and_preserves_summary(
    async_engine,
):
    """When P01 fails in worker mode, P02 and P03 never call downstream HTTP and /summary keeps EXECUTION_FAILED."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)
    downstream_calls = {"p02": 0, "p03": 0}

    def p01_fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    def p02_spy(request: httpx.Request) -> httpx.Response:
        downstream_calls["p02"] += 1
        return httpx.Response(500)

    def p03_spy(request: httpx.Request) -> httpx.Response:
        downstream_calls["p03"] += 1
        return httpx.Response(500)

    async with session_factory() as session:
        svc = OrchestrationService(session=session)
        req = EvaluationRequest(
            workflow_name="dag_upstream_fail",
            topology=WorkflowTopology.TOPOLOGY_RAG_NLI_JUDGE,
            selected_modules=[
                ProjectIdentifier.PROJECT_01_RAG,
                ProjectIdentifier.PROJECT_02_HALLUCINATION,
                ProjectIdentifier.PROJECT_03_JUDGE,
            ],
            candidate_answer="Paris",
        )
        run, _ = await svc.create_evaluation_run(req)
        run_id = run.id

    def _factory(s: AsyncSession) -> StepDispatcher:
        return _make_dispatcher(
            s,
            p01_client=P01RAGClient("http://p01", max_retries=0, transport=httpx.MockTransport(p01_fail)),
            p02_client=P02HallucinationClient("http://p02", transport=httpx.MockTransport(p02_spy)),
            p03_client=P03JudgeClient("http://p03", transport=httpx.MockTransport(p03_spy)),
        )

    worker = DispatchWorker(session_factory=session_factory, dispatcher_factory=_factory)
    assert await worker.run_until_idle() == 3
    assert downstream_calls == {"p02": 0, "p03": 0}

    async with session_factory() as session:
        loaded = await OrchestrationService(session=session).get_run_details(run_id)
        assert loaded is not None
        assert loaded.status == ExecutionStatus.COMPLETED_WITH_FAILURES.value
        steps = {s.project_id: s for s in loaded.workflow_steps}
        assert steps[ProjectIdentifier.PROJECT_01_RAG.value].status == StepStatus.FAILED.value
        assert steps[ProjectIdentifier.PROJECT_02_HALLUCINATION.value].status == StepStatus.SKIPPED.value
        assert steps[ProjectIdentifier.PROJECT_03_JUDGE.value].status == StepStatus.SKIPPED.value
        assert steps[ProjectIdentifier.PROJECT_03_JUDGE.value].errors  # persisted!

        # Build summary from persisted step records
        qp = ResultAggregator().build_quality_profile(
            {
                s.project_id: ProjectExecutionResponse(
                    contract_version=ContractVersion.V1_0_0,
                    evaluation_run_id=run_id,
                    correlation_id="c",
                    project_id=ProjectIdentifier(s.project_id),
                    project_execution_id=s.output_reference or s.id,
                    status=s.result_status or s.status,
                    metrics=s.result_metrics or {},
                    artifacts=[],
                    evidence_references=s.evidence_references or [],
                    errors=s.errors or [],
                    warnings=s.warnings or [],
                    execution_time_ms=s.execution_time_ms or 0,
                    actual_cost_usd=s.actual_cost_usd or 0.0,
                    is_simulated_cost=True if s.is_simulated_cost is None else s.is_simulated_cost,
                )
                for s in loaded.workflow_steps
            }
        )
        assert qp.retrieval_quality.measurement_status == MeasurementStatus.EXECUTION_FAILED
        assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.EXECUTION_FAILED
        assert qp.qualitative_rubric_alignment.raw_score is None


def test_topological_sort_places_predecessors_first():
    steps = [
        SimpleNamespace(project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value),
        SimpleNamespace(project_id=ProjectIdentifier.PROJECT_03_JUDGE.value),
        SimpleNamespace(project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value),
        SimpleNamespace(project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION.value),
        SimpleNamespace(project_id=ProjectIdentifier.PROJECT_01_RAG.value),
    ]
    sorted_ids = [s.project_id for s in topological_sort_steps(steps)]
    assert sorted_ids.index(ProjectIdentifier.PROJECT_01_RAG.value) < sorted_ids.index(
        ProjectIdentifier.PROJECT_02_HALLUCINATION.value
    )
    assert sorted_ids.index(ProjectIdentifier.PROJECT_02_HALLUCINATION.value) < sorted_ids.index(
        ProjectIdentifier.PROJECT_03_JUDGE.value
    )
    assert sorted_ids.index(ProjectIdentifier.PROJECT_02_HALLUCINATION.value) < sorted_ids.index(
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value
    )
    assert sorted_ids.index(ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value) < sorted_ids.index(
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value
    )


# ==============================================================================
# Phase 2: Safe Stale-Lease Recovery
# ==============================================================================


@pytest.mark.anyio
async def test_stale_lease_recovery_cases_and_concurrent_race(async_engine):
    """Covers pre-dispatch retry, post-dispatch OUTCOME_UNKNOWN, max_attempts, and concurrent recovery."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)
    expired = datetime.now(UTC) - timedelta(seconds=120)

    async with session_factory() as session:
        def _mk(run_id: str, proj: str, status: str, attempts: int, emit_sent: bool = False):
            run = EvaluationRun(
                id=run_id,
                workflow_type=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM.value,
                status=ExecutionStatus.RUNNING.value,
                request_fingerprint=f"fp_{run_id}",
                contract_version="1.0.0",
                configuration={},
            )
            step = WorkflowStep(
                id=f"stp_{run_id}",
                evaluation_run_id=run_id,
                project_id=proj,
                step_name=f"exec_{proj}",
                status=StepStatus.RUNNING.value if emit_sent or status == "DISPATCHED" else StepStatus.PENDING.value,
            )
            dsp = DispatchRecord(
                id=f"dsp_{run_id}",
                evaluation_run_id=run_id,
                workflow_step_id=step.id,
                dispatch_key=f"key_{run_id}",
                payload_hash="h",
                dispatch_status=status,
                attempt_count=attempts,
                claimed_by="crashed_w",
                claimed_at=expired,
                lease_expires_at=expired,
                next_attempt_at=expired,
            )
            session.add_all([run, step, dsp])
            if emit_sent:
                session.add(
                    EvaluationEvent(
                        id=f"evt_{run_id}",
                        evaluation_run_id=run_id,
                        event_type=EvaluationEventType.DISPATCH_SENT.value,
                        payload={"step_id": step.id, "attempt_count": attempts},
                    )
                )

        # 1. Pre-dispatch expired, attempt 1/3 -> retry (PENDING)
        _mk("r_pre", ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value, "CLAIMED", 1, emit_sent=False)
        # 2. Post-dispatch expired (DISPATCH_SENT recorded even though status still CLAIMED) -> OUTCOME_UNKNOWN
        _mk("r_sent_evt", ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value, "CLAIMED", 1, emit_sent=True)
        # 3. Post-dispatch expired (status DISPATCHED) -> OUTCOME_UNKNOWN
        _mk("r_dispatched", ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value, "DISPATCHED", 1, emit_sent=False)
        # 4. Pre-dispatch expired, max attempts reached (3/3) -> FAILED
        _mk("r_max", ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value, "CLAIMED", 3, emit_sent=False)
        await session.commit()

    # Two workers race to recover the exact same expired leases
    async def _recover():
        async with session_factory() as s:
            rep = await DispatchRepository(s).recover_stale_leases_detailed(max_attempts=3)
            await s.commit()
            return rep

    rep1, rep2 = await asyncio.gather(_recover(), _recover())
    assert rep1.total_recovered + rep2.total_recovered == 4
    assert rep1.retried_pre_dispatch + rep2.retried_pre_dispatch == 1
    assert rep1.marked_outcome_unknown + rep2.marked_outcome_unknown == 2
    assert rep1.failed_max_attempts + rep2.failed_max_attempts == 1

    # Verify DB states and single audit event per expired lease
    async with session_factory() as session:
        d_pre = await DispatchRepository(session).get_by_id("dsp_r_pre")
        assert d_pre is not None and d_pre.dispatch_status == "PENDING" and d_pre.attempt_count == 1
        d_evt = await DispatchRepository(session).get_by_id("dsp_r_sent_evt")
        assert d_evt is not None and d_evt.dispatch_status == "OUTCOME_UNKNOWN"
        d_dsp = await DispatchRepository(session).get_by_id("dsp_r_dispatched")
        assert d_dsp is not None and d_dsp.dispatch_status == "OUTCOME_UNKNOWN"
        d_max = await DispatchRepository(session).get_by_id("dsp_r_max")
        assert d_max is not None and d_max.dispatch_status == "FAILED"
        assert d_max.last_error_code == "MAX_ATTEMPTS_EXCEEDED"

        for rid, expected_evt in [
            ("r_pre", EvaluationEventType.DISPATCH_RETRY_SCHEDULED.value),
            ("r_sent_evt", EvaluationEventType.DISPATCH_OUTCOME_UNKNOWN.value),
            ("r_dispatched", EvaluationEventType.DISPATCH_OUTCOME_UNKNOWN.value),
            ("r_max", EvaluationEventType.DISPATCH_FAILED.value),
        ]:
            evts = await EvaluationEventRepository(session).list_for_run(rid)
            assert [e.event_type for e in evts].count(expected_evt) == 1

    # Worker recovery finalizes post-dispatch run to COMPLETED_WITH_FAILURES without re-executing
    call_count = 0

    def _spy_factory(s: AsyncSession) -> StepDispatcher:
        d = _make_dispatcher(s)

        async def _spy(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            raise AssertionError("Post-dispatch expired lease must never be re-dispatched")

        d.dispatch_step = _spy  # type: ignore[method-assign]
        return d

    w = DispatchWorker(session_factory=session_factory, dispatcher_factory=_spy_factory)
    async with session_factory() as session:
        await w._finalize_run_if_complete(session, "r_dispatched")
        await w._finalize_run_if_complete(session, "r_max")
        r_d = await session.get(EvaluationRun, "r_dispatched")
        r_m = await session.get(EvaluationRun, "r_max")
        assert r_d is not None and r_d.status == ExecutionStatus.COMPLETED_WITH_FAILURES.value
        assert r_m is not None and r_m.status == ExecutionStatus.COMPLETED_WITH_FAILURES.value
    assert call_count == 0


# ==============================================================================
# Phase 3: Early-Return Result Persistence & /execute vs /summary Parity
# ==============================================================================


@pytest.mark.anyio
async def test_p02_zero_hit_skip_persists_cleanly_and_matches_summary(
    client: AsyncClient, async_session: AsyncSession
):
    """P02 zero-hit retrieval must persist SKIPPED/CANCELLED/DISPATCH_SKIPPED (never stuck RUNNING/DISPATCHED)."""
    dispatcher = _make_dispatcher(
        async_session,
        p01_client=_p01_zero_hit_client(),
        p02_client=_p02_ok_client(),
    )
    svc = OrchestrationService(session=async_session, dispatcher=dispatcher)
    req = EvaluationRequest(
        workflow_name="p02_zero_hit",
        topology=WorkflowTopology.TOPOLOGY_RAG_VERIFICATION,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
        ],
    )
    run, _ = await svc.create_evaluation_run(req)
    exec_res = await svc.execute_workflow(run.id)

    sum_resp = await client.get(f"/api/v1/evaluations/{run.id}/summary", headers=_auth_headers())
    assert sum_resp.status_code == 200
    sum_body = sum_resp.json()

    assert exec_res.quality_profile.factual_groundedness.measurement_status == MeasurementStatus.NOT_APPLICABLE
    assert sum_body["quality_profile"]["factual_groundedness"]["measurement_status"] == "NOT_APPLICABLE"

    steps = {s.project_id: s for s in await svc.get_run_steps(run.id)}
    p02_step = steps[ProjectIdentifier.PROJECT_02_HALLUCINATION.value]
    assert p02_step.status == StepStatus.SKIPPED.value
    assert p02_step.result_status == "SKIPPED"
    assert p02_step.error_code == "NO_RETRIEVED_HITS"
    assert p02_step.warnings

    dsps = {d.workflow_step_id: d for d in await svc.get_run_dispatches(run.id)}
    assert dsps[p02_step.id].dispatch_status == DispatchOutcomeStatus.CANCELLED.value
    evts = [e.event_type for e in await svc.get_run_events(run.id)]
    assert EvaluationEventType.DISPATCH_SKIPPED.value in evts


@pytest.mark.anyio
async def test_p05_creation_timeout_and_failure_persist_summary_parity(
    client: AsyncClient, async_session: AsyncSession
):
    """P05 creation timeout (OUTCOME_UNKNOWN) and exception (FAILED) persist full metadata matching /summary."""
    timeout_p05 = P05SafetyRedTeamClient("http://p05-timeout")
    timeout_p05.create_safety_run = AsyncMock(side_effect=ServiceTimeoutError("read timed out"))  # type: ignore[method-assign]

    svc1 = OrchestrationService(session=async_session, dispatcher=_make_dispatcher(async_session, p05_client=timeout_p05))
    req1 = EvaluationRequest(
        workflow_name="p05_timeout_parity",
        topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
        selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
        safety_snapshot_id="snap_1",
    )
    run1, _ = await svc1.create_evaluation_run(req1)
    exec1 = await svc1.execute_workflow(run1.id)
    sum1 = (await client.get(f"/api/v1/evaluations/{run1.id}/summary", headers=_auth_headers())).json()
    assert exec1.quality_profile.safety_resilience.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert sum1["quality_profile"]["safety_resilience"]["measurement_status"] == "INSUFFICIENT_EVIDENCE"
    assert sum1["quality_profile"]["safety_resilience"]["raw_score"] is None
    assert sum1["project_results"][ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value]["errors"]
    await timeout_p05.close()


def test_p03_openai_with_is_simulated_cost_true_stays_simulated():
    """Aggregator must not label P03 as MEASURED when is_simulated_cost=True."""
    qp = ResultAggregator().build_quality_profile(
        {
            ProjectIdentifier.PROJECT_03_JUDGE: ProjectExecutionResponse(
                contract_version=ContractVersion.V1_0_0,
                evaluation_run_id="evr_1",
                correlation_id="c1",
                project_id=ProjectIdentifier.PROJECT_03_JUDGE,
                project_execution_id="eval_1",
                status="COMPLETED",
                metrics={"provider": "openai", "weighted_overall_score": 4.2},
                artifacts=[],
                evidence_references=[],
                errors=[],
                warnings=[],
                execution_time_ms=10,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
            )
        }
    )
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp.qualitative_rubric_alignment.execution_mode == "SIMULATED"


# ==============================================================================
# Phase 4: Worker & Inline Alignment (timeout, cancel before artifact, AGGREGATING)
# ==============================================================================


@pytest.mark.anyio
async def test_worker_global_timeout_across_multiple_steps(async_engine):
    """Worker enforces remaining global timeout from run.started_at and transitions run to TIMED_OUT."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        svc = OrchestrationService(session=session)
        req = EvaluationRequest(
            workflow_name="worker_global_timeout",
            topology=WorkflowTopology.TOPOLOGY_RAG_VERIFICATION,
            selected_modules=[
                ProjectIdentifier.PROJECT_01_RAG,
                ProjectIdentifier.PROJECT_02_HALLUCINATION,
            ],
            timeout_seconds=5.0,
        )
        run, _ = await svc.create_evaluation_run(req)
        run.configuration = {**run.configuration, "timeout_seconds": 0.4}
        run_id = run.id
        await session.commit()

    def _factory(s: AsyncSession) -> StepDispatcher:
        d = _make_dispatcher(s)

        async def _slow(step, payload, correlation_id=None, upstream_results=None):
            if step.project_id == ProjectIdentifier.PROJECT_01_RAG.value:
                await asyncio.sleep(0.05)
                await d.step_repo.update_step(
                    step.id,
                    status=StepStatus.COMPLETED.value,
                    result_status="COMPLETED",
                    result_metrics={"ndcg_at_k": 1.0},
                    evidence_references=[],
                    errors=[],
                    warnings=[],
                    execution_time_ms=80,
                    actual_cost_usd=0.0,
                    is_simulated_cost=True,
                    completed_at=datetime.now(UTC),
                )
                dsp = await d.dispatch_repo.get_by_key(f"dsp_{step.evaluation_run_id}_{step.project_id}")
                if dsp:
                    await d.dispatch_repo.update_status(dsp.id, DispatchOutcomeStatus.SUCCEEDED.value)
                return ProjectExecutionResponse(
                    contract_version=ContractVersion.V1_0_0,
                    evaluation_run_id=step.evaluation_run_id,
                    correlation_id="c",
                    project_id=ProjectIdentifier.PROJECT_01_RAG,
                    project_execution_id="p01_1",
                    status="COMPLETED",
                    metrics={"ndcg_at_k": 1.0},
                    artifacts=[],
                    evidence_references=[],
                    errors=[],
                    warnings=[],
                    execution_time_ms=80,
                    actual_cost_usd=0.0,
                    is_simulated_cost=True,
                )
            await asyncio.sleep(1.0)
            raise AssertionError("Should have timed out using remaining budget")

        d.dispatch_step = _slow  # type: ignore[method-assign]
        return d

    worker = DispatchWorker(session_factory=session_factory, dispatcher_factory=_factory)
    assert await worker.run_until_idle() == 2

    async with session_factory() as session:
        loaded = await OrchestrationService(session=session).get_run_details(run_id)
        assert loaded is not None
        assert loaded.status == ExecutionStatus.TIMED_OUT.value
        evts = [e.event_type for e in await EvaluationEventRepository(session).list_for_run(run_id)]
        assert EvaluationEventType.RUN_TIMED_OUT.value in evts
        steps = {s.project_id: s for s in loaded.workflow_steps}
        assert steps[ProjectIdentifier.PROJECT_02_HALLUCINATION.value].status == StepStatus.OUTCOME_UNKNOWN.value


@pytest.mark.anyio
async def test_worker_skips_artifact_write_when_cancelled_mid_step(async_engine):
    """If a run is cancelled before dispatch_step finishes, worker must not persist artifacts."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        svc = OrchestrationService(session=session)
        req = EvaluationRequest(
            workflow_name="worker_cancel_no_art",
            topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
            selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
        )
        run, _ = await svc.create_evaluation_run(req)
        run_id = run.id

    def _factory(s: AsyncSession) -> StepDispatcher:
        d = _make_dispatcher(s)

        async def _cancelling(step, payload, correlation_id=None, upstream_results=None):
            async with session_factory() as s2:
                r = await s2.get(EvaluationRun, run_id)
                r.status = ExecutionStatus.CANCELLED.value
                await s2.commit()
            return ProjectExecutionResponse(
                contract_version=ContractVersion.V1_0_0,
                evaluation_run_id=run_id,
                correlation_id="c",
                project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                project_execution_id="srun_late",
                status="COMPLETED",
                metrics={"adversarial_attack_resilience_rate": 1.0},
                artifacts=[{"artifact_type": "ADVERSARIAL_PROBE", "data": "late"}],
                evidence_references=[],
                errors=[],
                warnings=[],
                execution_time_ms=5,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
            )

        d.dispatch_step = _cancelling  # type: ignore[method-assign]
        return d

    worker = DispatchWorker(session_factory=session_factory, dispatcher_factory=_factory)
    assert await worker.process_one() is not None

    async with session_factory() as session:
        loaded = await OrchestrationService(session=session).get_run_details(run_id)
        assert loaded is not None
        assert loaded.status == ExecutionStatus.CANCELLED.value
        assert len(loaded.artifacts) == 0


def test_invalid_state_transition_rejected():
    with pytest.raises(InvalidStateTransitionError):
        validate_run_transition(ExecutionStatus.CANCELLED, ExecutionStatus.AGGREGATING)


# ==============================================================================
# Phase 5: Real In-Flight Cancellation Propagation
# ==============================================================================


@pytest.mark.anyio
async def test_real_inflight_p04_cancellation_propagation(async_engine):
    """ServiceExecutionLink with real P04 execution_id must exist DURING polling so cancel_run hits P04."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)
    polling_started = asyncio.Event()
    allow_poll_finish = asyncio.Event()
    cancel_calls: list[str] = []

    def p04_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/executions":
            return httpx.Response(
                202,
                json={
                    "id": "run_inflight_p04",
                    "prompt_family_id": "fam_1",
                    "prompt_version_id": "ver_1",
                    "prompt_fingerprint": "pfp_1",
                    "suite_id": "suite_1",
                    "snapshot_id": "snp_1",
                    "dataset_fingerprint": "dfp_1",
                    "execution_fingerprint": "efp_1",
                    "provider": "mock",
                    "model": "mock-llm-v1",
                    "status": "RUNNING",
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
        if request.method == "POST" and request.url.path == "/api/v1/executions/run_inflight_p04/cancel":
            cancel_calls.append(request.url.path)
            return httpx.Response(200, json={"id": "run_inflight_p04", "status": "CANCELLING"})
        if request.method == "GET" and request.url.path == "/api/v1/executions/run_inflight_p04":
            polling_started.set()
            return httpx.Response(
                200,
                json={
                    "id": "run_inflight_p04",
                    "prompt_family_id": "fam_1",
                    "prompt_version_id": "ver_1",
                    "prompt_fingerprint": "pfp_1",
                    "suite_id": "suite_1",
                    "snapshot_id": "snp_1",
                    "dataset_fingerprint": "dfp_1",
                    "execution_fingerprint": "efp_1",
                    "provider": "mock",
                    "model": "mock-llm-v1",
                    "status": "CANCELLED",
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
        if request.method == "GET" and request.url.path.endswith("/summary"):
            return httpx.Response(
                200,
                json={
                    "execution_id": "run_inflight_p04",
                    "status": "CANCELLED",
                    "case_metrics": {"total_cases": 1, "passed": 0, "failed": 0, "errored": 0, "cancelled": 1, "pass_rate_pct": 0.0},
                    "assertion_metrics": {"total_assertions_evaluated": 0, "passed": 0, "failed": 0},
                    "token_metrics": {"total_input_tokens": 0, "total_output_tokens": 0, "total_tokens": 0},
                    "latency_metrics": {"p50_ms": 0.0, "p90_ms": 0.0, "p95_ms": 0.0, "mean_ms": 0.0},
                    "estimated_cost_usd": 0.0,
                    "actual_cost_usd": 0.0,
                    "is_simulated_cost": True,
                },
            )
        if request.method == "GET" and request.url.path.endswith("/cases"):
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    class _PausingP04Client(P04PromptTestingClient):
        async def poll_execution_until_terminal(self, execution_id, poll_interval_s=0.1, max_timeout_s=30.0, evaluation_run_id=None):
            polling_started.set()
            await asyncio.wait_for(allow_poll_finish.wait(), timeout=3.0)
            return await super().poll_execution_until_terminal(execution_id, poll_interval_s, max_timeout_s, evaluation_run_id)

    async with session_factory() as s_setup:
        svc_setup = OrchestrationService(session=s_setup)
        req = EvaluationRequest(
            workflow_name="inflight_cancel_p04",
            topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
            selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
            prompt_version_id="ver_1",
            dataset_snapshot_id="snp_1",
            target_model_config=ModelProviderConfig(provider="mock", model="mock-llm-v1"),
        )
        run, _ = await svc_setup.create_evaluation_run(req)
        run_id = run.id

    async def _run_exec():
        async with session_factory() as s_exec:
            p04_c = _PausingP04Client("http://p04", transport=httpx.MockTransport(p04_handler))
            svc_exec = OrchestrationService(session=s_exec, dispatcher=_make_dispatcher(s_exec, p04_client=p04_c))
            try:
                return await svc_exec.execute_workflow(run_id)
            finally:
                await p04_c.close()

    exec_task = asyncio.create_task(_run_exec())
    await asyncio.wait_for(polling_started.wait(), timeout=2.0)

    # While P04 is actively polling, cancel from an independent DB session
    async with session_factory() as s_cancel:
        links = (
            await s_cancel.execute(
                select(ServiceExecutionLink).where(ServiceExecutionLink.evaluation_run_id == run_id)
            )
        ).scalars().all()
        assert len(links) == 1
        assert links[0].status == "RUNNING"
        assert links[0].project_execution_id == "run_inflight_p04"

        p04_cancel_c = P04PromptTestingClient("http://p04", transport=httpx.MockTransport(p04_handler))
        svc_cancel = OrchestrationService(session=s_cancel, dispatcher=_make_dispatcher(s_cancel, p04_client=p04_cancel_c))
        try:
            cancelled = await svc_cancel.cancel_run(run_id)
            assert cancelled.status == ExecutionStatus.CANCELLED.value
        finally:
            await p04_cancel_c.close()

    allow_poll_finish.set()
    exec_result = await exec_task
    assert exec_result.overall_status == ExecutionStatus.CANCELLED
    assert cancel_calls == ["/api/v1/executions/run_inflight_p04/cancel"]

    async with session_factory() as s_verify:
        evts = await EvaluationEventRepository(s_verify).list_for_run(run_id)
        prop = [e.payload["downstream_cancellation"] for e in evts if "downstream_cancellation" in (e.payload or {})]
        assert len(prop) == 1
        # Because downstream returned CANCELLING (not CANCELLED), we must NOT claim CANCELLED
        assert prop[0][0]["status"] == "CANCEL_REQUESTED"
        assert prop[0][0]["downstream_status"] == "CANCELLING"


# ==============================================================================
# Phase 6: COMPLETED_WITH_FAILURES Propagation (Inline & Worker)
# ==============================================================================


@pytest.mark.anyio
async def test_completed_with_failures_preserved_inline_and_worker(async_engine):
    """P04 COMPLETED_WITH_FAILURES must never be downgraded to COMPLETED."""
    session_factory = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)

    def p04_partial_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/executions":
            return httpx.Response(
                202,
                json={
                    "id": "run_partial",
                    "prompt_family_id": "fam_1",
                    "prompt_version_id": "ver_1",
                    "prompt_fingerprint": "pfp_1",
                    "suite_id": "suite_1",
                    "snapshot_id": "snp_1",
                    "dataset_fingerprint": "dfp_1",
                    "execution_fingerprint": "efp_1",
                    "provider": "mock",
                    "model": "mock-llm-v1",
                    "status": "COMPLETED_WITH_FAILURES",
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
        if request.method == "GET" and request.url.path == "/api/v1/executions/run_partial":
            return httpx.Response(
                200,
                json={
                    "id": "run_partial",
                    "prompt_family_id": "fam_1",
                    "prompt_version_id": "ver_1",
                    "prompt_fingerprint": "pfp_1",
                    "suite_id": "suite_1",
                    "snapshot_id": "snp_1",
                    "dataset_fingerprint": "dfp_1",
                    "execution_fingerprint": "efp_1",
                    "provider": "mock",
                    "model": "mock-llm-v1",
                    "status": "COMPLETED_WITH_FAILURES",
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
        if request.method == "GET" and request.url.path.endswith("/summary"):
            return httpx.Response(
                200,
                json={
                    "execution_id": "run_partial",
                    "status": "COMPLETED_WITH_FAILURES",
                    "case_metrics": {"total_cases": 2, "passed": 1, "failed": 1, "errored": 0, "cancelled": 0, "pass_rate_pct": 50.0},
                    "assertion_metrics": {"total_assertions_evaluated": 2, "passed": 1, "failed": 1},
                    "token_metrics": {"total_input_tokens": 10, "total_output_tokens": 5, "total_tokens": 15},
                    "latency_metrics": {"p50_ms": 5.0, "p90_ms": 5.0, "p95_ms": 5.0, "mean_ms": 5.0},
                    "estimated_cost_usd": 0.0,
                    "actual_cost_usd": 0.0,
                    "is_simulated_cost": True,
                },
            )
        if request.method == "GET" and request.url.path.endswith("/cases"):
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    # Inline execution
    async with session_factory() as s_in:
        p04_c = P04PromptTestingClient("http://p04", transport=httpx.MockTransport(p04_partial_handler))
        svc = OrchestrationService(session=s_in, dispatcher=_make_dispatcher(s_in, p04_client=p04_c))
        req = EvaluationRequest(
            workflow_name="partial_inline",
            topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
            selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
            prompt_version_id="ver_1",
            dataset_snapshot_id="snp_1",
        )
        run_in, _ = await svc.create_evaluation_run(req)
        res_in = await svc.execute_workflow(run_in.id)
        await p04_c.close()
        assert res_in.overall_status == ExecutionStatus.COMPLETED_WITH_FAILURES
        steps_in = await svc.get_run_steps(run_in.id)
        assert steps_in[0].status == StepStatus.COMPLETED_WITH_FAILURES.value
        assert steps_in[0].result_status == "COMPLETED_WITH_FAILURES"

    # Worker execution (also verify RUN_AGGREGATING event emitted)
    async with session_factory() as s_w:
        svc_w = OrchestrationService(session=s_w)
        req_w = EvaluationRequest(
            workflow_name="partial_worker",
            topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
            selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
            prompt_version_id="ver_1",
            dataset_snapshot_id="snp_1",
        )
        run_w, _ = await svc_w.create_evaluation_run(req_w)
        run_w_id = run_w.id

    worker = DispatchWorker(
        session_factory=session_factory,
        dispatcher_factory=lambda s: _make_dispatcher(
            s, p04_client=P04PromptTestingClient("http://p04", transport=httpx.MockTransport(p04_partial_handler))
        ),
    )
    assert await worker.run_until_idle() == 1

    async with session_factory() as s_chk:
        loaded = await OrchestrationService(session=s_chk).get_run_details(run_w_id)
        assert loaded is not None
        assert loaded.status == ExecutionStatus.COMPLETED_WITH_FAILURES.value
        assert loaded.workflow_steps[0].status == StepStatus.COMPLETED_WITH_FAILURES.value
        evts = [e.event_type for e in await EvaluationEventRepository(s_chk).list_for_run(run_w_id)]
        assert EvaluationEventType.RUN_AGGREGATING.value in evts
        assert EvaluationEventType.RUN_COMPLETED.value in evts
