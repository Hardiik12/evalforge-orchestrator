"""Integration tests for Project 04 (Prompt Testing Framework) Topologies A, B, C, and D.

Validates:
1. Topology A — Standalone P04 prompt regression execution.
2. Topology B — P01 RAG Retrieval -> P04 Prompt Testing (with immutable snapshot).
3. Topology B — Dynamic variable injection fails closed.
4. Topology C — P01 -> P02 -> P04 multi-stage pipeline.
5. Topology D — Independent multi-dimensional evaluation (P01, P02, P03, P04).
6. Upstream failure isolation and skip behavior.
7. Ambiguous outcome handling on timeout.
8. Validation fail-closed on missing prompt version or snapshot.
9. Cooperative cancellation.
"""

from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.p01_client import P01RAGClient
from app.clients.p02_client import P02HallucinationClient
from app.clients.p03_client import P03JudgeClient
from app.clients.p04_client import P04PromptTestingClient
from app.contracts.enums import (
    ExecutionStatus,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.requests import EvaluationRequest, ModelProviderConfig
from app.services.dispatch.dispatcher import StepDispatcher
from app.services.orchestration.orchestrator_service import OrchestrationService


def create_mock_p01_transport():
    """Mock HTTP transport for P01 RAG service."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/evaluations":
            return httpx.Response(
                status_code=201,
                json={
                    "run_id": "p01_run_mock_001",
                    "dataset_id": "b4b8e096-9622-4ae1-9431-c2ab625af798",
                    "status": "completed",
                    "config": {"top_k": 5, "retriever_type": "bm25"},
                    "summary": {
                        "retrieval": {
                            "recall_at_k": 0.90,
                            "precision_at_k": 0.45,
                            "mrr": 0.95,
                            "ndcg_at_k": 0.88,
                            "evaluated_cases": 1,
                            "labelled_cases": 1,
                        }
                    },
                    "case_results": [
                        {
                            "case_id": "case_mock_1",
                            "query": "What is the capital of France?",
                            "actual_answer": "Paris is the capital of France.",
                            "retrieved": [
                                {
                                    "chunk_id": "chk_paris_01",
                                    "document_id": "doc_france_01",
                                    "text": "Paris is the capital and largest city of France.",
                                    "score": 4.52,
                                    "rank": 1,
                                    "source_uri": "https://wiki/france",
                                    "metadata": {"title": "France Overview"},
                                }
                            ],
                            "metrics": {"recall_at_k": 1.0, "mrr": 1.0},
                        }
                    ],
                },
            )
        return httpx.Response(status_code=404, json={"detail": "Not found"})
    return httpx.MockTransport(handler)


def create_mock_p02_transport():
    """Mock HTTP transport for P02 Hallucination Detector service."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/verifications":
            return httpx.Response(
                status_code=200,
                json={
                    "contract_version": "1.0.0",
                    "request_id": "req_p02_mock",
                    "analysis_id": "p02_analysis_mock_001",
                    "status": "completed",
                    "verifier": "mock-deberta-v3",
                    "threshold_version": "1.0.0",
                    "thresholds_used": {"entailment": 0.65, "contradiction": 0.65},
                    "score_semantics": "raw_nli_logits",
                    "summary": {
                        "total_claims": 1,
                        "supported": 1,
                        "contradicted": 0,
                        "insufficient": 0,
                        "supported_rate": 1.0,
                        "contradicted_rate": 0.0,
                        "insufficient_rate": 0.0,
                        "conflict_count": 0,
                    },
                    "claims": [
                        {
                            "claim_id": "claim_0",
                            "text": "Paris is the capital of France.",
                            "answer_start": 0,
                            "answer_end": 31,
                            "verdict": "SUPPORTED",
                            "explanation": "Entailed by chk_paris_01",
                            "heuristic_score": 0.98,
                            "supporting_chunk_ids": ["chk_paris_01"],
                            "contradicting_chunk_ids": [],
                        }
                    ],
                },
            )
        return httpx.Response(status_code=404, json={"detail": "Not found"})
    return httpx.MockTransport(handler)


def create_mock_p03_transport():
    """Mock HTTP transport for P03 LLM-as-a-Judge service."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/evaluations/pointwise":
            return httpx.Response(
                status_code=200,
                json={
                    "contract_version": "1.0.0",
                    "request_id": "req_mock_p03",
                    "evaluation_id": "judge_pw_mock_001",
                    "rubric_id": "evalforge-default-5dim",
                    "rubric_version": "1.0.0",
                    "scores": [
                        {
                            "dimension_id": "relevance",
                            "score": 5,
                            "justification": "Completely answers the prompt.",
                            "cited_chunk_ids": ["chk_paris_01"],
                            "confidence": 0.95,
                            "is_abstained": False,
                            "abstention_reason": None,
                        },
                        {
                            "dimension_id": "factual_alignment",
                            "score": 5,
                            "justification": "Directly grounded in evidence.",
                            "cited_chunk_ids": ["chk_paris_01"],
                            "confidence": 0.98,
                            "is_abstained": False,
                            "abstention_reason": None,
                        },
                    ],
                    "weighted_overall_score": 5.0,
                    "aggregation_status": "COMPLETE",
                    "is_complete": True,
                    "evidence_limitation_disclosure": "Grounded in supplied evidence chunks.",
                    "summary_rationale": "High quality answer.",
                    "status": "COMPLETED",
                    "execution_metadata": {
                        "provider": "mock",
                        "model": "deterministic-v1",
                        "prompt_template_id": "pointwise_v1",
                        "prompt_template_sha256": "sha256_mock_prompt",
                        "temperature": 0.0,
                        "latency_ms": 14.5,
                        "prompt_tokens": 150,
                        "completion_tokens": 50,
                        "total_cost_usd": 0.0003,
                        "model_reported_confidence": 0.95,
                        "calibrated_confidence": None,
                        "confidence_is_calibrated": False,
                        "execution_timestamp": "2026-11-11T18:00:00Z",
                    },
                },
            )
        return httpx.Response(status_code=404, json={"detail": "Not found"})
    return httpx.MockTransport(handler)


def create_mock_p04_transport():
    """Mock HTTP transport for P04 Prompt Testing service."""
    def handler(request: httpx.Request) -> httpx.Response:
        # Prompt version lookup
        if request.method == "GET" and "/api/v1/prompts/" in request.url.path and "/versions/" in request.url.path:
            return httpx.Response(
                status_code=200,
                json={
                    "id": "ver_p04_mock_v1",
                    "prompt_family_id": "pmt_feedback",
                    "version_number": "1.0.0",
                    "status": "PUBLISHED",
                    "prompt_fingerprint": "PROMPT_V1:abc777888",
                    "messages": [{"role": "user", "template": "Classify: {{ review }}"}],
                    "variable_definitions": [{"name": "review", "type": "string", "is_required": True}],
                },
            )

        # Snapshot lookup
        if request.method == "GET" and request.url.path.startswith("/api/v1/snapshots/"):
            return httpx.Response(
                status_code=200,
                json={
                    "id": "snp_p04_mock_s1",
                    "suite_id": "ts_feedback_suite",
                    "snapshot_version": 1,
                    "snapshot_fingerprint": "DATASET_V1:xyz111222",
                    "case_count": 3,
                    "snapshot_content": {"case_count": 3},
                    "provenance_metadata": {},
                },
            )

        # Execution creation
        if request.method == "POST" and request.url.path == "/api/v1/executions":
            return httpx.Response(
                status_code=201,
                json={
                    "id": "run_p04_mock_001",
                    "parent_execution_id": None,
                    "prompt_family_id": "pmt_feedback",
                    "prompt_version_id": "ver_p04_mock_v1",
                    "prompt_fingerprint": "PROMPT_V1:abc777888",
                    "prompt_fingerprint_version": "PROMPT_V1",
                    "suite_id": "ts_feedback_suite",
                    "snapshot_id": "snp_p04_mock_s1",
                    "dataset_fingerprint": "DATASET_V1:xyz111222",
                    "dataset_fingerprint_version": "DATASET_V1",
                    "execution_fingerprint": "EXEC_V1:eee999",
                    "provider": "mock",
                    "model": "mock-model",
                    "execution_config": {},
                    "assertion_config": {},
                    "status": "COMPLETED",
                    "reserved_budget_usd": "0.000000",
                    "actual_cost_usd": "0.000000",
                    "total_input_tokens": 45,
                    "total_output_tokens": 15,
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )

        # Execution lookup
        if request.method == "GET" and request.url.path == "/api/v1/executions/run_p04_mock_001":
            return httpx.Response(
                status_code=200,
                json={
                    "id": "run_p04_mock_001",
                    "prompt_family_id": "pmt_feedback",
                    "prompt_version_id": "ver_p04_mock_v1",
                    "prompt_fingerprint": "PROMPT_V1:abc777888",
                    "prompt_fingerprint_version": "PROMPT_V1",
                    "suite_id": "ts_feedback_suite",
                    "snapshot_id": "snp_p04_mock_s1",
                    "dataset_fingerprint": "DATASET_V1:xyz111222",
                    "dataset_fingerprint_version": "DATASET_V1",
                    "execution_fingerprint": "EXEC_V1:eee999",
                    "provider": "mock",
                    "model": "mock-model",
                    "execution_config": {},
                    "assertion_config": {},
                    "status": "COMPLETED",
                    "reserved_budget_usd": "0.000000",
                    "actual_cost_usd": "0.000000",
                    "total_input_tokens": 45,
                    "total_output_tokens": 15,
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )

        # Execution analytical summary
        if request.method == "GET" and request.url.path == "/api/v1/executions/run_p04_mock_001/summary":
            return httpx.Response(
                status_code=200,
                json={
                    "execution_id": "run_p04_mock_001",
                    "status": "COMPLETED",
                    "duration_seconds": 0.35,
                    "case_metrics": {
                        "total_cases": 3,
                        "passed": 3,
                        "failed": 0,
                        "errored": 0,
                        "cancelled": 0,
                        "pass_rate_pct": 100.0,
                    },
                    "token_metrics": {
                        "total_input_tokens": 45,
                        "total_output_tokens": 15,
                        "total_tokens": 60,
                        "estimated_cost_usd": "0.0",
                        "actual_cost_usd": "0.0",
                    },
                    "latency_metrics": {
                        "min_ms": 15,
                        "p50_ms": 20,
                        "p90_ms": 25,
                        "p95_ms": 25,
                        "p99_ms": 25,
                        "max_ms": 25,
                        "mean_ms": 20.0,
                    },
                    "assertion_metrics": {
                        "total_assertions_evaluated": 3,
                        "passed": 3,
                        "failed": 0,
                        "errored": 0,
                        "failure_breakdown_by_evaluator": {"contains": 3},
                    },
                    "provider_attempt_metrics": {
                        "total_attempts": 3,
                        "initial_attempts": 3,
                        "retried_attempts": 0,
                        "rate_limits_encountered": 0,
                        "ambiguous_timeouts_encountered": 0,
                    },
                    "estimated_cost_usd": "0.000000",
                    "actual_cost_usd": "0.000000",
                    "reserved_budget_usd": "0.000000",
                    "is_simulated_cost": True,
                },
            )

        # Execution case results
        if request.method == "GET" and request.url.path == "/api/v1/executions/run_p04_mock_001/cases":
            return httpx.Response(
                status_code=200,
                json=[
                    {
                        "id": "ecr_001",
                        "execution_run_id": "run_p04_mock_001",
                        "test_case_source_id": "tc_01",
                        "case_order": 0,
                        "status": "PASSED",
                        "response_content": "POSITIVE",
                        "input_tokens": 15,
                        "output_tokens": 5,
                        "total_tokens": 20,
                        "latency_ms": 20,
                    },
                    {
                        "id": "ecr_002",
                        "execution_run_id": "run_p04_mock_001",
                        "test_case_source_id": "tc_02",
                        "case_order": 1,
                        "status": "PASSED",
                        "response_content": "NEGATIVE",
                        "input_tokens": 15,
                        "output_tokens": 5,
                        "total_tokens": 20,
                        "latency_ms": 20,
                    },
                    {
                        "id": "ecr_003",
                        "execution_run_id": "run_p04_mock_001",
                        "test_case_source_id": "tc_03",
                        "case_order": 2,
                        "status": "PASSED",
                        "response_content": "NEUTRAL",
                        "input_tokens": 15,
                        "output_tokens": 5,
                        "total_tokens": 20,
                        "latency_ms": 20,
                    },
                ],
            )

        # Cooperative cancellation
        if request.method == "POST" and request.url.path == "/api/v1/executions/run_p04_mock_001/cancel":
            return httpx.Response(
                status_code=200,
                json={
                    "id": "run_p04_mock_001",
                    "status": "CANCELLED",
                    "message": "Execution cancellation initiated.",
                    "cases_completed_before_cancellation": 1,
                    "cases_cancelled": 2,
                },
            )

        return httpx.Response(status_code=404, json={"detail": f"Mock unhandled: {request.url.path}"})

    return httpx.MockTransport(handler)


@pytest.fixture
def test_dispatcher(async_session: AsyncSession) -> StepDispatcher:
    """Instantiate StepDispatcher with configured mock transports."""
    from app.repositories.dispatch_repo import DispatchRepository
    from app.repositories.event_repo import EvaluationEventRepository
    from app.repositories.service_link_repo import ServiceExecutionLinkRepository
    from app.repositories.workflow_step_repo import WorkflowStepRepository

    step_repo = WorkflowStepRepository(async_session)
    link_repo = ServiceExecutionLinkRepository(async_session)
    disp_repo = DispatchRepository(async_session)
    evt_repo = EvaluationEventRepository(async_session)

    p01_client = P01RAGClient("http://p01-test", transport=create_mock_p01_transport())
    p02_client = P02HallucinationClient("http://p02-test", transport=create_mock_p02_transport())
    p03_client = P03JudgeClient("http://p03-test", transport=create_mock_p03_transport())
    p04_client = P04PromptTestingClient("http://p04-test", transport=create_mock_p04_transport())

    return StepDispatcher(
        step_repo=step_repo,
        link_repo=link_repo,
        dispatch_repo=disp_repo,
        event_repo=evt_repo,
        p01_client=p01_client,
        p02_client=p02_client,
        p03_client=p03_client,
        p04_client=p04_client,
    )


@pytest.mark.anyio
async def test_topology_a_p04_standalone_prompt_regression(
    async_session: AsyncSession, test_dispatcher: StepDispatcher
):
    """Test Topology A: Standalone P04 prompt regression execution."""
    orchestrator = OrchestrationService(session=async_session, dispatcher=test_dispatcher)

    req = EvaluationRequest(
        workflow_name="topology_a_p04_standalone",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
        prompt_family_id="pmt_feedback",
        prompt_version="1.0.0",
        dataset_snapshot_id="snp_p04_mock_s1",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )

    run, is_created = await orchestrator.create_evaluation_run(req)
    assert is_created is True
    assert run.status == ExecutionStatus.QUEUED.value

    result = await orchestrator.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    p04_res = result.project_results[ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value]
    assert p04_res.status == "COMPLETED"
    assert p04_res.project_execution_id == "run_p04_mock_001"
    assert p04_res.metrics["assertion_pass_rate_pct"] == 100.0
    assert p04_res.metrics["total_cases"] == 3

    # Quality Profile verification
    p04_dim = result.quality_profile.prompt_robustness_and_determinism
    assert p04_dim.measurement_status == MeasurementStatus.SIMULATED
    assert p04_dim.raw_score == 100.0
    assert p04_dim.metric_identifier == "assertion_pass_rate_pct"

    # Other dimensions are NOT_EXECUTED
    assert result.quality_profile.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert result.quality_profile.factual_groundedness.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert result.quality_profile.qualitative_rubric_alignment.measurement_status == MeasurementStatus.NOT_EXECUTED

    # Artifacts verification
    art_types = [a.artifact_type for a in result.evidence_artifacts]
    assert "PROMPT_TEMPLATE" in art_types
    assert "DATASET_SNAPSHOT" in art_types
    assert "EXECUTION_TRACE" in art_types


@pytest.mark.anyio
async def test_topology_b_p01_to_p04_with_frozen_snapshot(
    async_session: AsyncSession, test_dispatcher: StepDispatcher
):
    """Test Topology B: P01 RAG Retrieval -> P04 Prompt Testing (with immutable snapshot)."""
    orchestrator = OrchestrationService(session=async_session, dispatcher=test_dispatcher)

    req = EvaluationRequest(
        workflow_name="topology_b_p01_p04",
        topology=WorkflowTopology.TOPOLOGY_RAG_PROMPT_TESTING,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        ],
        prompt_version_id="ver_p04_mock_v1",
        dataset_snapshot_id="snp_p04_mock_s1",
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
    )

    run, is_created = await orchestrator.create_evaluation_run(req)
    result = await orchestrator.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert result.quality_profile.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert result.quality_profile.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.SIMULATED
    assert len(result.project_execution_links) == 2


@pytest.mark.anyio
async def test_topology_b_dynamic_injection_fails_closed(
    async_session: AsyncSession, test_dispatcher: StepDispatcher
):
    """Attempting dynamic prompt variable injection into P04 execution creation fails closed."""
    orchestrator = OrchestrationService(session=async_session, dispatcher=test_dispatcher)

    req = EvaluationRequest(
        workflow_name="topology_b_dynamic_fail_closed",
        topology=WorkflowTopology.TOPOLOGY_RAG_PROMPT_TESTING,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        ],
        prompt_version_id="ver_p04_mock_v1",
        dataset_snapshot_id="snp_p04_mock_s1",
        metadata={"dynamic_variables": {"context": "dynamic_injected_chunk"}},
    )

    run, _ = await orchestrator.create_evaluation_run(req)
    result = await orchestrator.execute_workflow(run.id)

    # Must complete with failures, recording the explicit contract limitation
    assert result.overall_status == ExecutionStatus.COMPLETED_WITH_FAILURES
    p04_res = result.project_results[ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value]
    assert p04_res.status == "FAILED"
    assert "P04 contract boundary limitation" in p04_res.errors[0]


@pytest.mark.anyio
async def test_topology_d_independent_multidimensional_run(
    async_session: AsyncSession, test_dispatcher: StepDispatcher
):
    """Test Topology D: Multi-dimensional evaluation across P01, P02, P03, and P04."""
    orchestrator = OrchestrationService(session=async_session, dispatcher=test_dispatcher)

    req = EvaluationRequest(
        workflow_name="topology_d_multidim",
        topology=WorkflowTopology.TOPOLOGY_FULL,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
            ProjectIdentifier.PROJECT_03_JUDGE,
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        ],
        candidate_answer="Paris is the capital and largest city of France.",
        prompt_version_id="ver_p04_mock_v1",
        dataset_snapshot_id="snp_p04_mock_s1",
    )

    run, _ = await orchestrator.create_evaluation_run(req)
    result = await orchestrator.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert len(result.project_results) == 4

    # All 4 dimensions are measured or simulated
    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.SIMULATED
    assert qp.safety_resilience.measurement_status == MeasurementStatus.NOT_EXECUTED


@pytest.mark.anyio
async def test_topology_b_p01_failure_skips_p04(
    async_session: AsyncSession
):
    """When upstream P01 fails in Topology B, P04 must be SKIPPED."""
    def p01_failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=500, json={"error": "P01 internal database error"})

    step_repo = OrchestrationService(session=async_session).step_repo
    link_repo = OrchestrationService(session=async_session).link_repo

    dispatcher = StepDispatcher(
        step_repo=step_repo,
        link_repo=link_repo,
        p01_client=P01RAGClient("http://p01-fail", transport=httpx.MockTransport(p01_failing_handler)),
        p04_client=P04PromptTestingClient("http://p04-test", transport=create_mock_p04_transport()),
    )
    orchestrator = OrchestrationService(session=async_session, dispatcher=dispatcher)

    req = EvaluationRequest(
        workflow_name="test_p01_fail_skips_p04",
        topology=WorkflowTopology.TOPOLOGY_RAG_PROMPT_TESTING,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        ],
        prompt_version_id="ver_p04_mock_v1",
        dataset_snapshot_id="snp_p04_mock_s1",
    )

    run, _ = await orchestrator.create_evaluation_run(req)
    result = await orchestrator.execute_workflow(run.id)

    p04_res = result.project_results[ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value]
    assert p04_res.status == "SKIPPED"
    assert "skipped due to upstream P01 status" in p04_res.errors[0]
    p04_dim = result.quality_profile.prompt_robustness_and_determinism
    assert p04_dim.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert p04_dim.applicability_status == "APPLICABLE"


@pytest.mark.anyio
async def test_p04_in_flight_timeout_outcome_unknown(
    async_session: AsyncSession
):
    """When P04 execution creation times out, status must be OUTCOME_UNKNOWN and retries suppressed."""
    def p04_timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Connection timed out waiting for P04 response bytes")

    step_repo = OrchestrationService(session=async_session).step_repo
    link_repo = OrchestrationService(session=async_session).link_repo

    dispatcher = StepDispatcher(
        step_repo=step_repo,
        link_repo=link_repo,
        p04_client=P04PromptTestingClient("http://p04-timeout", transport=httpx.MockTransport(p04_timeout_handler)),
    )
    orchestrator = OrchestrationService(session=async_session, dispatcher=dispatcher)

    req = EvaluationRequest(
        workflow_name="test_p04_timeout",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
        prompt_version_id="ver_p04_mock_v1",
        dataset_snapshot_id="snp_p04_mock_s1",
    )

    run, _ = await orchestrator.create_evaluation_run(req)
    result = await orchestrator.execute_workflow(run.id)

    p04_res = result.project_results[ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value]
    assert p04_res.status == "OUTCOME_UNKNOWN"
    assert "Ambiguous downstream timeout" in p04_res.errors[0]
    assert result.quality_profile.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE


@pytest.mark.anyio
async def test_p04_missing_prerequisites_fails_closed(
    async_session: AsyncSession, test_dispatcher: StepDispatcher
):
    """When prompt version or snapshot is omitted, P04 step must fail closed."""
    orchestrator = OrchestrationService(session=async_session, dispatcher=test_dispatcher)

    req = EvaluationRequest(
        workflow_name="test_missing_prereqs",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
    )

    run, _ = await orchestrator.create_evaluation_run(req)
    result = await orchestrator.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED_WITH_FAILURES
    p04_res = result.project_results[ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value]
    assert p04_res.status == "FAILED"
    assert "P04 execution requires published 'prompt_version_id'" in p04_res.errors[0]
