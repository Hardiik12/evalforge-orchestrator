"""Live HTTP integration tests against independently running P01 and P02 services.

These tests communicate over actual TCP sockets to:
- P01 RAG Evaluation System on port 8000
- P02 Hallucination Detector on port 8001
- EvalForge Orchestrator service workflows (Topologies A, B, and C)
"""

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.p01_client import P01RAGClient
from app.clients.p02_client import P02HallucinationClient
from app.contracts.enums import (
    ExecutionStatus,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.requests import EvaluationRequest, ModelProviderConfig
from app.contracts.shared_evidence import EvidenceChunkIn, SharedEvidenceRequest
from app.services.orchestration.orchestrator_service import OrchestrationService

P01_LIVE_URL = "http://127.0.0.1:8000"
P02_LIVE_URL = "http://127.0.0.1:8001"


async def check_live_services_available() -> tuple[bool, bool]:
    """Check whether P01 and P02 are reachable on localhost."""
    p01_up = False
    p02_up = False
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{P01_LIVE_URL}/health")
            if resp.status_code == 200:
                p01_up = True
    except Exception:
        pass

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{P02_LIVE_URL}/health")
            if resp.status_code == 200:
                p02_up = True
    except Exception:
        pass

    return p01_up, p02_up


@pytest.mark.anyio
async def test_live_p01_health_and_evaluation():
    """Real HTTP test: P01 health and evaluation execution on live port 8000."""
    p01_up, _ = await check_live_services_available()
    if not p01_up:
        pytest.skip("P01 service is not running on port 8000")

    client = P01RAGClient(base_url=P01_LIVE_URL)
    health = await client.check_health()
    assert health["status"] == "ok"
    assert health["service"] == "rag-evaluation-system"

    # Execute real evaluation against P01's seeded dataset
    run_out = await client.execute_evaluation(
        payload={
            "dataset_id": "b4b8e096-9622-4ae1-9431-c2ab625af798",
            "top_k": 3,
            "retriever_type": "bm25",
            "enable_verification": False,
        },
        evaluation_run_id="evr_live_p01_01",
        correlation_id="corr_live_p01_01",
    )
    assert run_out.run_id is not None
    assert run_out.status == "completed"
    assert len(run_out.case_results) > 0

    # Fetch evaluation by ID
    run_fetch = await client.get_evaluation(run_out.run_id)
    assert run_fetch.run_id == run_out.run_id
    assert run_fetch.status == "completed"
    await client.close()


@pytest.mark.anyio
async def test_live_p02_health_and_verification():
    """Real HTTP test: P02 health, ready, and direct verification on live port 8001."""
    _, p02_up = await check_live_services_available()
    if not p02_up:
        pytest.skip("P02 service is not running on port 8001")

    client = P02HallucinationClient(base_url=P02_LIVE_URL)
    health = await client.check_health()
    assert health["status"] == "ok"

    ready = await client.check_ready(warmup=False)
    assert ready["status"] == "ready"

    # Send valid SharedEvidenceRequest over real HTTP
    chunk = EvidenceChunkIn(
        chunk_id="chunk_live_01",
        document_id="doc_live_corp",
        text="Full-time permanent employees accrue 20 days of paid annual vacation each calendar year.",
        retrieval_score=14.2,
        retrieval_rank=1,
        retrieval_strategy="bm25",
    )
    req = SharedEvidenceRequest(
        contract_version="1.0.0",
        request_id="req_live_test_p02",
        query="How many days of paid vacation do employees accrue?",
        answer="Full-time permanent employees accrue 20 days of paid annual vacation each calendar year.",
        evidence_chunks=[chunk],
        verification_strategy="conflict_aware_composite",
    )
    resp = await client.verify_evidence(
        payload=req,
        evaluation_run_id="evr_live_p02_01",
        correlation_id="corr_live_p02_01",
    )
    assert resp.status == "completed"
    assert resp.summary.total_claims >= 1
    assert resp.verifier is not None
    assert resp.score_semantics is not None
    await client.close()


@pytest.mark.anyio
async def test_live_topology_a_p01_workflow(async_session: AsyncSession):
    """Real HTTP test: Orchestrator Topology A executing against live P01 service."""
    p01_up, _ = await check_live_services_available()
    if not p01_up:
        pytest.skip("P01 service is not running on port 8000")

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p01 = P01RAGClient(base_url=P01_LIVE_URL)

    req = EvaluationRequest(
        workflow_name="live_topology_a_eval",
        topology=WorkflowTopology.TOPOLOGY_RAG_BENCHMARK,
        selected_modules=[ProjectIdentifier.PROJECT_01_RAG],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        rag_top_k=3,
        rag_retriever_type="bm25",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, is_created = await svc.create_evaluation_run(req)
    assert is_created is True

    result = await svc.execute_workflow(run.id)
    assert result.overall_status == ExecutionStatus.COMPLETED
    assert ProjectIdentifier.PROJECT_01_RAG.value in result.project_results

    # Quality Profile checks
    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.retrieval_quality.raw_score is not None
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.NOT_EXECUTED


@pytest.mark.anyio
async def test_live_topology_b_p01_p02_chaining(async_session: AsyncSession):
    """Real HTTP test: Orchestrator Topology B (P01 -> EvidenceMapper -> P02) over real HTTP."""
    p01_up, p02_up = await check_live_services_available()
    if not p01_up or not p02_up:
        pytest.skip("P01 or P02 service is not running on live ports")

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p01 = P01RAGClient(base_url=P01_LIVE_URL)
    svc.dispatcher.p02 = P02HallucinationClient(base_url=P02_LIVE_URL)

    req = EvaluationRequest(
        workflow_name="live_topology_b_eval",
        topology=WorkflowTopology.TOPOLOGY_RAG_VERIFICATION,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
        ],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        rag_top_k=3,
        rag_retriever_type="bm25",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert ProjectIdentifier.PROJECT_01_RAG.value in result.project_results
    assert ProjectIdentifier.PROJECT_02_HALLUCINATION.value in result.project_results

    qp = result.quality_profile
    # Both P01 and P02 are MEASURED
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.retrieval_quality.raw_score is not None
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.factual_groundedness.raw_score is not None
    assert "Heuristic scores are not calibrated probabilities" in qp.factual_groundedness.limitations[0]

    # Verify artifacts and evidence references
    p01_res = result.project_results[ProjectIdentifier.PROJECT_01_RAG.value]
    p02_res = result.project_results[ProjectIdentifier.PROJECT_02_HALLUCINATION.value]
    assert len(p01_res.evidence_references) > 0
    assert len(p02_res.evidence_references) > 0


@pytest.mark.anyio
async def test_live_topology_c_p02_standalone(async_session: AsyncSession):
    """Real HTTP test: Orchestrator Topology C (P02 Standalone) over real HTTP."""
    _, p02_up = await check_live_services_available()
    if not p02_up:
        pytest.skip("P02 service is not running on port 8001")

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p02 = P02HallucinationClient(base_url=P02_LIVE_URL)

    req = EvaluationRequest(
        workflow_name="live_topology_c_eval",
        topology=WorkflowTopology.TOPOLOGY_HALLUCINATION_AUDIT,
        selected_modules=[ProjectIdentifier.PROJECT_02_HALLUCINATION],
        verification_query="Where is the company cafeteria located?",
        verification_answer="The corporate headquarters cafeteria is located on the second floor.",
        verification_evidence_chunks=[
            {
                "chunk_id": "chunk_live_cafeteria",
                "document_id": "doc_facilities",
                "text": "The corporate headquarters cafeteria is located on the second floor and serves lunch between 11:30 AM and 2:00 PM on weekdays.",
                "retrieval_score": 11.5,
                "retrieval_rank": 1,
                "retrieval_strategy": "bm25",
            }
        ],
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert ProjectIdentifier.PROJECT_02_HALLUCINATION.value in result.project_results

    qp = result.quality_profile
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.factual_groundedness.raw_score is not None
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED

