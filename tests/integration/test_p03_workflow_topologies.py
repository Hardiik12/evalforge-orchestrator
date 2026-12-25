"""Integration tests for Project 03 (LLM-as-a-Judge) Topologies A, B, C, and D.

Validates:
1. Topology A — Standalone P03 judge (pointwise & pairwise).
2. Topology B — P01 RAG Retrieval -> P03 Judge.
3. Topology C — P01 RAG Retrieval -> P02 NLI Verification -> P03 Judge.
4. Topology D — P02 NLI Verification -> P03 Judge.
5. Upstream failure isolation and skip behavior.
6. Ambiguous outcome handling on timeout.
7. Validation fail-closed on missing candidate response.
"""

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.p01_client import P01RAGClient
from app.clients.p02_client import P02HallucinationClient
from app.clients.p03_client import P03JudgeClient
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
                        "entity_mismatch_count": 0,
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


def create_mock_p03_transport(pointwise_score: float = 4.8, fail_mode: str | None = None):
    """Mock HTTP transport for P03 LLM-as-a-Judge service."""
    def handler(request: httpx.Request) -> httpx.Response:
        if fail_mode == "timeout":
            raise httpx.ReadTimeout("P03 simulated socket timeout", request=request)
        if fail_mode == "500":
            return httpx.Response(status_code=500, json={"detail": "Internal Judge Engine Failure"})

        if request.method == "GET" and request.url.path == "/api/v1/health":
            return httpx.Response(status_code=200, json={"status": "healthy", "service": "evalforge-llm-judge"})

        if request.method == "GET" and request.url.path == "/api/v1/ready":
            return httpx.Response(status_code=200, json={"status": "ready", "adapters_available": ["mock"]})

        if request.method == "POST" and request.url.path == "/api/v1/evaluations/pointwise":
            return httpx.Response(
                status_code=200,
                json={
                    "contract_version": "1.0.0",
                    "request_id": "req_mock_p03",
                    "evaluation_id": "eval_p03_mock_point_001",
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
                            "dimension_id": "clarity",
                            "score": 5,
                            "justification": "Clear and grammatically correct phrasing.",
                            "cited_chunk_ids": [],
                            "confidence": 0.90,
                            "is_abstained": False,
                            "abstention_reason": None,
                        },
                        {
                            "dimension_id": "completeness",
                            "score": 4,
                            "justification": "Adequate information.",
                            "cited_chunk_ids": [],
                            "confidence": 0.85,
                            "is_abstained": False,
                            "abstention_reason": None,
                        },
                        {
                            "dimension_id": "logical_coherence",
                            "score": 5,
                            "justification": "Logically structured.",
                            "cited_chunk_ids": [],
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
                    "weighted_overall_score": pointwise_score,
                    "aggregation_status": "COMPLETE",
                    "is_complete": True,
                    "evidence_limitation_disclosure": "Grounded in supplied evidence chunks.",
                    "summary_rationale": "High quality answer accurately addressing the prompt.",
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

        if request.method == "POST" and request.url.path == "/api/v1/evaluations/pairwise":
            return httpx.Response(
                status_code=200,
                json={
                    "contract_version": "1.0.0",
                    "request_id": "req_mock_pair",
                    "evaluation_id": "eval_p03_mock_pair_001",
                    "pass1_raw_winner": "Candidate 1",
                    "pass1_normalized_winner": "A_WINS",
                    "pass2_raw_winner": "Candidate 2",
                    "pass2_normalized_winner": "A_WINS",
                    "final_winner": "A_WINS",
                    "swap_consistent": True,
                    "position_bias_detected": False,
                    "position_sensitivity_note": None,
                    "comparison_rationale": "Candidate A provides a significantly more accurate response than Candidate B.",
                    "status": "COMPLETED",
                    "execution_metadata": {
                        "provider": "mock",
                        "model": "deterministic-v1",
                        "prompt_template_id": "pairwise_v1",
                        "prompt_template_sha256": "sha256_mock_pair_prompt",
                        "temperature": 0.0,
                        "latency_ms": 24.2,
                        "prompt_tokens": 280,
                        "completion_tokens": 70,
                        "total_cost_usd": 0.0006,
                        "model_reported_confidence": 0.98,
                        "calibrated_confidence": None,
                        "confidence_is_calibrated": False,
                        "execution_timestamp": "2026-11-11T18:00:00Z",
                    },
                },
            )

        return httpx.Response(status_code=404, json={"detail": "Not found"})
    return httpx.MockTransport(handler)


def build_test_orchestrator(
    session: AsyncSession,
    p01_transport: httpx.MockTransport | None = None,
    p02_transport: httpx.MockTransport | None = None,
    p03_transport: httpx.MockTransport | None = None,
) -> OrchestrationService:
    """Build OrchestrationService wired with mock transports."""
    p01_client = P01RAGClient("http://mock-p01:8000", transport=p01_transport or create_mock_p01_transport())
    p02_client = P02HallucinationClient("http://mock-p02:8001", transport=p02_transport or create_mock_p02_transport())
    p03_client = P03JudgeClient("http://mock-p03:8002", transport=p03_transport or create_mock_p03_transport())

    svc = OrchestrationService(session=session)
    svc.dispatcher = StepDispatcher(
        step_repo=svc.step_repo,
        link_repo=svc.link_repo,
        dispatch_repo=svc.dispatch_repo,
        event_repo=svc.event_repo,
        p01_client=p01_client,
        p02_client=p02_client,
        p03_client=p03_client,
    )
    return svc


@pytest.mark.anyio
async def test_topology_a_p03_standalone_pointwise(async_session: AsyncSession):
    """Topology A: Standalone P03 judge evaluation (pointwise)."""
    svc = build_test_orchestrator(async_session)
    req = EvaluationRequest(
        workflow_name="topo_a_standalone_pointwise",
        topology=WorkflowTopology.TOPOLOGY_STANDALONE_JUDGE,
        selected_modules=[ProjectIdentifier.PROJECT_03_JUDGE],
        judge_query="What is the capital of France?",
        candidate_answer="Paris is the capital of France.",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, created = await svc.create_evaluation_run(req)
    assert created is True

    result = await svc.execute_workflow(run.id)
    assert result.overall_status == ExecutionStatus.COMPLETED
    assert ProjectIdentifier.PROJECT_03_JUDGE.value in result.project_results
    assert result.project_results[ProjectIdentifier.PROJECT_03_JUDGE.value].status == "COMPLETED"

    # Verify quality profile
    qp = result.quality_profile
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp.qualitative_rubric_alignment.raw_score == 4.8
    assert qp.qualitative_rubric_alignment.original_scale_and_range == "1.0 - 5.0 Likert"

    # Non-executed dimensions must be NOT_EXECUTED
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.NOT_EXECUTED


@pytest.mark.anyio
async def test_topology_a_p03_standalone_pairwise(async_session: AsyncSession):
    """Topology A: Standalone P03 judge evaluation (pairwise)."""
    svc = build_test_orchestrator(async_session)
    req = EvaluationRequest(
        workflow_name="topo_a_standalone_pairwise",
        topology=WorkflowTopology.TOPOLOGY_STANDALONE_JUDGE,
        selected_modules=[ProjectIdentifier.PROJECT_03_JUDGE],
        judge_evaluation_mode="pairwise",
        judge_query="What is the capital of France?",
        judge_candidate_a="Paris is the capital of France.",
        judge_candidate_b="Marseille is the capital of France.",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, created = await svc.create_evaluation_run(req)
    assert created is True

    result = await svc.execute_workflow(run.id)
    assert result.overall_status == ExecutionStatus.COMPLETED

    qp = result.quality_profile
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp.qualitative_rubric_alignment.metric_identifier == "final_winner"
    assert "Pairwise outcome: A_WINS" in qp.qualitative_rubric_alignment.limitations[0]


@pytest.mark.anyio
async def test_topology_b_p01_to_p03(async_session: AsyncSession):
    """Topology B: P01 RAG Retrieval -> P03 Judge with evidence mapping."""
    svc = build_test_orchestrator(async_session)
    req = EvaluationRequest(
        workflow_name="topo_b_p01_to_p03",
        topology=WorkflowTopology.TOPOLOGY_RAG_JUDGE,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_03_JUDGE,
        ],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        candidate_answer="Paris is the capital of France.",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert ProjectIdentifier.PROJECT_01_RAG.value in result.project_results
    assert ProjectIdentifier.PROJECT_03_JUDGE.value in result.project_results

    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.retrieval_quality.raw_score == 0.88  # ndcg_at_k
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp.qualitative_rubric_alignment.raw_score == 4.8
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.NOT_EXECUTED


@pytest.mark.anyio
async def test_topology_c_p01_to_p02_to_p03(async_session: AsyncSession):
    """Topology C: Complete chain P01 RAG -> P02 NLI -> P03 Judge."""
    svc = build_test_orchestrator(async_session)
    req = EvaluationRequest(
        workflow_name="topo_c_three_stage_chain",
        topology=WorkflowTopology.TOPOLOGY_RAG_NLI_JUDGE,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
            ProjectIdentifier.PROJECT_03_JUDGE,
        ],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        candidate_answer="Paris is the capital of France.",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert len(result.project_results) == 3

    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.NOT_EXECUTED


@pytest.mark.anyio
async def test_topology_d_p02_to_p03(async_session: AsyncSession):
    """Topology D: External evidence -> P02 Verification -> P03 Judge."""
    svc = build_test_orchestrator(async_session)
    req = EvaluationRequest(
        workflow_name="topo_d_p02_to_p03",
        topology=WorkflowTopology.TOPOLOGY_VERIFICATION_JUDGE,
        selected_modules=[
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
            ProjectIdentifier.PROJECT_03_JUDGE,
        ],
        verification_query="What is the capital of France?",
        verification_answer="Paris is the capital of France.",
        candidate_answer="Paris is the capital of France.",
        verification_evidence_chunks=[
            {
                "chunk_id": "chunk_ext_01",
                "document_id": "doc_ext",
                "text": "Paris is the official capital and seat of government of France.",
                "retrieval_score": 0.95,
                "retrieval_rank": 1,
            }
        ],
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert ProjectIdentifier.PROJECT_02_HALLUCINATION.value in result.project_results
    assert ProjectIdentifier.PROJECT_03_JUDGE.value in result.project_results

    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED


@pytest.mark.anyio
async def test_topology_b_p01_failure_skips_p03(async_session: AsyncSession):
    """Upstream P01 failure automatically short-circuits and skips downstream P03."""
    def p01_fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=500, json={"detail": "P01 Database Disk Full"})

    svc = build_test_orchestrator(async_session, p01_transport=httpx.MockTransport(p01_fail_handler))
    req = EvaluationRequest(
        workflow_name="topo_b_p01_failure",
        topology=WorkflowTopology.TOPOLOGY_RAG_JUDGE,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_03_JUDGE,
        ],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        candidate_answer="Paris is the capital of France.",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED_WITH_FAILURES
    assert result.project_results[ProjectIdentifier.PROJECT_01_RAG.value].status == "FAILED"
    assert result.project_results[ProjectIdentifier.PROJECT_03_JUDGE.value].status == "SKIPPED"

    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert qp.qualitative_rubric_alignment.applicability_status == "APPLICABLE"


@pytest.mark.anyio
async def test_p03_in_flight_timeout_outcome_unknown(async_session: AsyncSession):
    """P03 read timeout sets OUTCOME_UNKNOWN and marks quality dimension INSUFFICIENT_EVIDENCE."""
    svc = build_test_orchestrator(async_session, p03_transport=create_mock_p03_transport(fail_mode="timeout"))
    req = EvaluationRequest(
        workflow_name="topo_a_timeout",
        topology=WorkflowTopology.TOPOLOGY_STANDALONE_JUDGE,
        selected_modules=[ProjectIdentifier.PROJECT_03_JUDGE],
        judge_query="What is the capital of France?",
        candidate_answer="Paris is the capital of France.",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED_WITH_FAILURES
    assert result.project_results[ProjectIdentifier.PROJECT_03_JUDGE.value].status == "OUTCOME_UNKNOWN"

    qp = result.quality_profile
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert qp.qualitative_rubric_alignment.raw_score is None


@pytest.mark.anyio
async def test_p03_missing_candidate_response_fails_closed(async_session: AsyncSession):
    """Fails closed when candidate response is omitted in Topology A without fallback."""
    svc = build_test_orchestrator(async_session)
    req = EvaluationRequest(
        workflow_name="topo_a_no_candidate",
        topology=WorkflowTopology.TOPOLOGY_STANDALONE_JUDGE,
        selected_modules=[ProjectIdentifier.PROJECT_03_JUDGE],
        judge_query="What is the capital of France?",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED_WITH_FAILURES
    assert result.project_results[ProjectIdentifier.PROJECT_03_JUDGE.value].status == "FAILED"
    assert "requires an explicit candidate response" in result.project_results[ProjectIdentifier.PROJECT_03_JUDGE.value].errors[0]
