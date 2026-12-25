"""Live service HTTP integration tests against running Project 03 (:8002), P01 (:8000), and P02 (:8001).

These tests execute actual HTTP requests across real TCP sockets to independently running services.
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
from app.contracts.p03_contract import (
    P03PairwiseRequest,
    P03PointwiseRequest,
    P03SupportingEvidenceItem,
)
from app.contracts.requests import EvaluationRequest, ModelProviderConfig
from app.services.dispatch.dispatcher import StepDispatcher
from app.services.orchestration.orchestrator_service import OrchestrationService

P01_BASE_URL = "http://127.0.0.1:8000"
P02_BASE_URL = "http://127.0.0.1:8001"
P03_BASE_URL = "http://127.0.0.1:8002"


async def is_service_live(url: str, path: str = "/api/v1/health") -> bool:
    """Check if service is accepting HTTP connections."""
    try:
        async with httpx.AsyncClient(timeout=1.0) as client:
            resp = await client.get(f"{url}{path}")
            return resp.status_code == 200
    except Exception:
        return False


@pytest.mark.anyio
async def test_live_p03_health_and_readiness():
    """Verify live P03 service health and readiness over TCP port 8002."""
    if not await is_service_live(P03_BASE_URL, "/api/v1/health"):
        pytest.skip("P03 service not running on port 8002")

    client = P03JudgeClient(P03_BASE_URL)
    health = await client.check_health()
    assert health["status"] == "healthy"
    assert health["service"] == "evalforge-llm-judge"

    ready = await client.check_ready()
    assert ready["status"] == "ready"


@pytest.mark.anyio
async def test_live_p03_rubrics_and_prompts():
    """Verify live P03 returns canonical default rubric and registered prompts."""
    if not await is_service_live(P03_BASE_URL, "/api/v1/health"):
        pytest.skip("P03 service not running on port 8002")

    client = P03JudgeClient(P03_BASE_URL)
    rubric = await client.get_default_rubric()
    assert rubric["rubric_id"] == "evalforge-default-5dim"
    assert len(rubric["dimensions"]) == 5

    prompts = await client.list_prompt_templates()
    assert len(prompts) >= 2


@pytest.mark.anyio
async def test_live_p03_direct_pointwise_evaluation():
    """Verify live P03 pointwise evaluation endpoint returns valid scores and rationales."""
    if not await is_service_live(P03_BASE_URL, "/api/v1/health"):
        pytest.skip("P03 service not running on port 8002")

    client = P03JudgeClient(P03_BASE_URL)
    req = P03PointwiseRequest(
        request_id="live_test_pointwise_01",
        query="What is the capital of France?",
        candidate_answer="Paris is the capital of France and its largest cultural center.",
        supporting_evidence=[
            P03SupportingEvidenceItem(
                chunk_id="chunk_fr_live_1",
                document_id="doc_fr_live",
                text="Paris is the capital and most populous city of France.",
                retrieval_score=4.82,
            )
        ],
        judge_provider="mock",
        judge_model="deterministic-v1",
    )
    resp = await client.evaluate_pointwise(req, evaluation_run_id="run_live_01", correlation_id="corr_live_01")
    assert resp.status == "COMPLETED"
    assert resp.evaluation_id is not None
    assert resp.weighted_overall_score is not None
    assert len(resp.scores) == 5


@pytest.mark.anyio
async def test_live_p03_direct_pairwise_evaluation():
    """Verify live P03 pairwise evaluation endpoint executes counterbalanced swap comparison."""
    if not await is_service_live(P03_BASE_URL, "/api/v1/health"):
        pytest.skip("P03 service not running on port 8002")

    client = P03JudgeClient(P03_BASE_URL)
    req = P03PairwiseRequest(
        request_id="live_test_pairwise_01",
        query="What is the capital of Australia?",
        candidate_a="Canberra is the capital of Australia.",
        candidate_b="Sydney is the capital of Australia.",
        reference_answer="Canberra",
        judge_provider="mock",
        judge_model="deterministic-v1",
    )
    resp = await client.evaluate_pairwise(req, evaluation_run_id="run_live_pair_01", correlation_id="corr_live_pair_01")
    assert resp.status == "COMPLETED"
    assert resp.final_winner is not None
    assert resp.swap_consistent is True


@pytest.mark.anyio
async def test_live_topology_a_p03_orchestrator(async_session: AsyncSession):
    """Verify live Topology A (P03 Only) through the Orchestrator with real DB persistence."""
    if not await is_service_live(P03_BASE_URL, "/api/v1/health"):
        pytest.skip("P03 service not running on port 8002")

    svc = OrchestrationService(session=async_session)
    svc.dispatcher = StepDispatcher(
        step_repo=svc.step_repo,
        link_repo=svc.link_repo,
        dispatch_repo=svc.dispatch_repo,
        event_repo=svc.event_repo,
        p03_client=P03JudgeClient(P03_BASE_URL),
    )

    req = EvaluationRequest(
        workflow_name="live_topology_a_pointwise",
        topology=WorkflowTopology.TOPOLOGY_STANDALONE_JUDGE,
        selected_modules=[ProjectIdentifier.PROJECT_03_JUDGE],
        judge_query="What is the speed of light in vacuum?",
        candidate_answer="The speed of light in vacuum is approximately 299,792 kilometers per second.",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, created = await svc.create_evaluation_run(req)
    assert created is True

    result = await svc.execute_workflow(run.id)
    assert result.overall_status == ExecutionStatus.COMPLETED
    assert result.quality_profile.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert result.quality_profile.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED


@pytest.mark.anyio
async def test_live_topology_b_p01_p03_orchestrator(async_session: AsyncSession):
    """Verify live Topology B (P01 -> P03) chaining live RAG retrieval into live LLM judge."""
    p01_ok = await is_service_live(P01_BASE_URL, "/health")
    p03_ok = await is_service_live(P03_BASE_URL, "/api/v1/health")
    if not (p01_ok and p03_ok):
        pytest.skip("P01 (:8000) or P03 (:8002) not running")

    svc = OrchestrationService(session=async_session)
    svc.dispatcher = StepDispatcher(
        step_repo=svc.step_repo,
        link_repo=svc.link_repo,
        dispatch_repo=svc.dispatch_repo,
        event_repo=svc.event_repo,
        p01_client=P01RAGClient(P01_BASE_URL),
        p03_client=P03JudgeClient(P03_BASE_URL),
    )

    req = EvaluationRequest(
        workflow_name="live_topology_b_rag_to_judge",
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
    assert result.quality_profile.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert result.quality_profile.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert result.quality_profile.factual_groundedness.measurement_status == MeasurementStatus.NOT_EXECUTED


@pytest.mark.anyio
async def test_live_topology_c_p01_p02_p03_orchestrator(async_session: AsyncSession):
    """Verify live Topology C (P01 -> P02 -> P03) 3-stage chain across all three live microservices."""
    p01_ok = await is_service_live(P01_BASE_URL, "/health")
    p02_ok = await is_service_live(P02_BASE_URL, "/health")
    p03_ok = await is_service_live(P03_BASE_URL, "/api/v1/health")
    if not (p01_ok and p02_ok and p03_ok):
        pytest.skip("P01, P02, or P03 service not running")

    svc = OrchestrationService(session=async_session)
    svc.dispatcher = StepDispatcher(
        step_repo=svc.step_repo,
        link_repo=svc.link_repo,
        dispatch_repo=svc.dispatch_repo,
        event_repo=svc.event_repo,
        p01_client=P01RAGClient(P01_BASE_URL),
        p02_client=P02HallucinationClient(P02_BASE_URL),
        p03_client=P03JudgeClient(P03_BASE_URL),
    )

    req = EvaluationRequest(
        workflow_name="live_topology_c_three_services",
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
    assert result.quality_profile.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert result.quality_profile.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert result.quality_profile.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED


@pytest.mark.anyio
async def test_live_topology_d_p02_p03_orchestrator(async_session: AsyncSession):
    """Verify live Topology D (P02 -> P03) verifying external evidence then judging candidate response."""
    p02_ok = await is_service_live(P02_BASE_URL, "/health")
    p03_ok = await is_service_live(P03_BASE_URL, "/api/v1/health")
    if not (p02_ok and p03_ok):
        pytest.skip("P02 or P03 service not running")

    svc = OrchestrationService(session=async_session)
    svc.dispatcher = StepDispatcher(
        step_repo=svc.step_repo,
        link_repo=svc.link_repo,
        dispatch_repo=svc.dispatch_repo,
        event_repo=svc.event_repo,
        p02_client=P02HallucinationClient(P02_BASE_URL),
        p03_client=P03JudgeClient(P03_BASE_URL),
    )

    req = EvaluationRequest(
        workflow_name="live_topology_d_verification_to_judge",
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
                "chunk_id": "chunk_live_d_01",
                "document_id": "doc_live_d",
                "text": "Paris is the capital and most populous city of France.",
                "retrieval_score": 0.98,
                "retrieval_rank": 1,
            }
        ],
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert result.quality_profile.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert result.quality_profile.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert result.quality_profile.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED

