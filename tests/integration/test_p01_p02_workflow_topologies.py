"""Integration tests for P01 and P02 Workflow Topologies A, B, and C."""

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
from app.services.orchestration.orchestrator_service import OrchestrationService
from app.services.orchestration.state_machine import InvalidStateTransitionError


def create_mock_p01_transport():
    """Mock HTTP transport simulating P01 RAG evaluation service."""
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
                            "recall_at_k": 1.0,
                            "precision_at_k": 0.2,
                            "mrr": 1.0,
                            "ndcg_at_k": 0.94,
                            "reference_context_coverage": None,
                            "evaluated_cases": 1,
                            "labelled_cases": 1,
                        }
                    },
                    "case_results": [
                        {
                            "case_id": "case_a_supported",
                            "question": "How many days of paid vacation do full-time permanent employees accrue?",
                            "candidate_answer": "Full-time permanent employees accrue 20 days of paid annual vacation each calendar year.",
                            "retrieved": [
                                {
                                    "chunk_id": "doc_corp_policy_c0000",
                                    "document_id": "doc_corp_policy",
                                    "score": 13.23,
                                    "text": "Full-time permanent employees accrue 20 days of paid annual vacation each calendar year.",
                                    "fusion_meta": None,
                                }
                            ],
                            "metrics": {"recall_at_k": 1.0, "ndcg_at_k": 0.94},
                        }
                    ],
                },
            )
        elif request.method == "GET" and "/api/v1/evaluations/" in request.url.path:
            return httpx.Response(
                status_code=200,
                json={
                    "run_id": "p01_run_mock_001",
                    "dataset_id": "b4b8e096-9622-4ae1-9431-c2ab625af798",
                    "status": "completed",
                    "summary": {"retrieval": {"ndcg_at_k": 0.94}},
                    "case_results": [
                        {
                            "case_id": "case_a_supported",
                            "question": "How many days of paid vacation do full-time permanent employees accrue?",
                            "candidate_answer": "Full-time permanent employees accrue 20 days of paid annual vacation each calendar year.",
                            "retrieved": [
                                {
                                    "chunk_id": "doc_corp_policy_c0000",
                                    "document_id": "doc_corp_policy",
                                    "score": 13.23,
                                    "text": "Full-time permanent employees accrue 20 days of paid annual vacation each calendar year.",
                                }
                            ],
                        }
                    ],
                },
            )
        return httpx.Response(status_code=404, json={"detail": "Not found"})

    return httpx.MockTransport(handler)


def create_mock_p02_transport():
    """Mock HTTP transport simulating P02 Hallucination Detector service."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/verifications":
            return httpx.Response(
                status_code=200,
                json={
                    "contract_version": "1.0.0",
                    "request_id": "req_mock_p02",
                    "analysis_id": "ana_p02_mock_001",
                    "status": "completed",
                    "verifier": "mock_nli_verifier",
                    "threshold_version": "v1.0.0",
                    "thresholds_used": {"entailment": 0.70, "contradiction": 0.65},
                    "score_semantics": "raw NLI logits / heuristic entailment",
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
                            "text": "Full-time permanent employees accrue 20 days of paid annual vacation each calendar year.",
                            "answer_start": 0,
                            "answer_end": 88,
                            "verdict": "SUPPORTED",
                            "explanation": "Entailed by policy document.",
                            "heuristic_score": 0.95,
                            "supporting_chunk_ids": ["doc_corp_policy_c0000"],
                            "contradicting_chunk_ids": [],
                        }
                    ],
                },
            )
        return httpx.Response(status_code=404, json={"detail": "Not found"})

    return httpx.MockTransport(handler)


@pytest.mark.anyio
async def test_topology_a_p01_only(async_session: AsyncSession):
    """Topology A: P01 Only -> Persist results -> Produce retrieval quality profile."""
    p01_client = P01RAGClient(base_url="http://mock-p01:8000", transport=create_mock_p01_transport())
    p02_client = P02HallucinationClient(base_url="http://mock-p02:8001", transport=create_mock_p02_transport())

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p01 = p01_client
    svc.dispatcher.p02 = p02_client

    req = EvaluationRequest(
        workflow_name="topology_a_eval",
        topology=WorkflowTopology.TOPOLOGY_RAG_BENCHMARK,
        selected_modules=[ProjectIdentifier.PROJECT_01_RAG],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        rag_top_k=5,
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, is_created = await svc.create_evaluation_run(req)
    assert is_created is True

    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert ProjectIdentifier.PROJECT_01_RAG.value in result.project_results
    assert ProjectIdentifier.PROJECT_02_HALLUCINATION.value not in result.project_results

    # Quality Profile Assertions
    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.retrieval_quality.raw_score == 0.94
    assert qp.retrieval_quality.metric_identifier == "ndcg_at_k"

    # All other dimensions explicitly NOT_EXECUTED
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert qp.factual_groundedness.raw_score is None
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert qp.qualitative_rubric_alignment.raw_score is None
    assert qp.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert qp.prompt_robustness_and_determinism.raw_score is None
    assert qp.safety_resilience.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert qp.safety_resilience.raw_score is None


@pytest.mark.anyio
async def test_topology_b_p01_to_p02(async_session: AsyncSession):
    """Topology B: P01 -> EvidenceMapper -> P02 verification."""
    p01_client = P01RAGClient(base_url="http://mock-p01:8000", transport=create_mock_p01_transport())
    p02_client = P02HallucinationClient(base_url="http://mock-p02:8001", transport=create_mock_p02_transport())

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p01 = p01_client
    svc.dispatcher.p02 = p02_client

    req = EvaluationRequest(
        workflow_name="topology_b_eval",
        topology=WorkflowTopology.TOPOLOGY_RAG_VERIFICATION,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
        ],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        rag_top_k=5,
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED
    assert ProjectIdentifier.PROJECT_01_RAG.value in result.project_results
    assert ProjectIdentifier.PROJECT_02_HALLUCINATION.value in result.project_results

    # Quality Profile: both P01 and P02 are MEASURED
    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.retrieval_quality.raw_score == 0.94

    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.factual_groundedness.raw_score == 1.0
    assert qp.factual_groundedness.metric_identifier == "supported_rate"
    assert "Heuristic scores are not calibrated probabilities" in qp.factual_groundedness.limitations[0]

    # Remaining dimensions NOT_EXECUTED
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert qp.qualitative_rubric_alignment.raw_score is None

    # Evidence references preserved
    p02_res = result.project_results[ProjectIdentifier.PROJECT_02_HALLUCINATION.value]
    assert "doc_corp_policy_c0000" in p02_res.evidence_references


@pytest.mark.anyio
async def test_topology_b_p01_timeout_skips_p02(async_session: AsyncSession):
    """Topology B: When P01 times out (OUTCOME_UNKNOWN), P02 must be SKIPPED."""
    def p01_timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Read timeout waiting for P01 response headers")

    p01_client = P01RAGClient(base_url="http://mock-p01:8000", transport=httpx.MockTransport(p01_timeout_handler))
    p02_client = P02HallucinationClient(base_url="http://mock-p02:8001", transport=create_mock_p02_transport())

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p01 = p01_client
    svc.dispatcher.p02 = p02_client

    req = EvaluationRequest(
        workflow_name="topology_b_timeout_eval",
        topology=WorkflowTopology.TOPOLOGY_RAG_VERIFICATION,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
        ],
        rag_dataset_id="ds_timeout",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED_WITH_FAILURES
    assert result.project_results[ProjectIdentifier.PROJECT_01_RAG.value].status == "OUTCOME_UNKNOWN"
    assert result.project_results[ProjectIdentifier.PROJECT_02_HALLUCINATION.value].status == "SKIPPED"

    # Quality Profile handles ambiguity and skips cleanly
    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert qp.retrieval_quality.raw_score is None
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.NOT_APPLICABLE
    assert qp.factual_groundedness.raw_score is None


@pytest.mark.anyio
async def test_topology_c_p02_standalone(async_session: AsyncSession):
    """Topology C: P02 Only -> Standalone verification of externally supplied claims & evidence."""
    p02_client = P02HallucinationClient(base_url="http://mock-p02:8001", transport=create_mock_p02_transport())

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p02 = p02_client

    req = EvaluationRequest(
        workflow_name="topology_c_eval",
        topology=WorkflowTopology.TOPOLOGY_HALLUCINATION_AUDIT,
        selected_modules=[ProjectIdentifier.PROJECT_02_HALLUCINATION],
        verification_query="What is the employee travel policy?",
        verification_answer="All international business travel expense reports must be submitted within 14 calendar days.",
        verification_evidence_chunks=[
            {
                "chunk_id": "chunk_travel_01",
                "document_id": "doc_travel_corp",
                "text": "All international business travel expense reports must be submitted within 14 calendar days of trip completion.",
                "retrieval_score": 12.0,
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
    assert ProjectIdentifier.PROJECT_01_RAG.value not in result.project_results

    # Quality Profile
    qp = result.quality_profile
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.factual_groundedness.raw_score == 1.0
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert qp.retrieval_quality.raw_score is None


@pytest.mark.anyio
async def test_topology_b_p02_failure_preserves_partial_results(async_session: AsyncSession):
    """Topology B: When P02 fails with 500 error, P01 results and metrics are preserved."""
    def p02_error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=500, json={"detail": "NLI Inference Failed"})

    p01_client = P01RAGClient(base_url="http://mock-p01:8000", transport=create_mock_p01_transport())
    p02_client = P02HallucinationClient(base_url="http://mock-p02:8001", transport=httpx.MockTransport(p02_error_handler))

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p01 = p01_client
    svc.dispatcher.p02 = p02_client

    req = EvaluationRequest(
        workflow_name="topology_b_p02_fail_eval",
        topology=WorkflowTopology.TOPOLOGY_RAG_VERIFICATION,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
        ],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)
    result = await svc.execute_workflow(run.id)

    assert result.overall_status == ExecutionStatus.COMPLETED_WITH_FAILURES
    # P01 completed and its metrics are intact
    assert result.project_results[ProjectIdentifier.PROJECT_01_RAG.value].status == "COMPLETED"
    assert result.project_results[ProjectIdentifier.PROJECT_01_RAG.value].metrics["ndcg_at_k"] == 0.94

    # P02 failed
    assert result.project_results[ProjectIdentifier.PROJECT_02_HALLUCINATION.value].status == "FAILED"

    # Quality Profile retains P01 measurement, marks P02 as failed
    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.retrieval_quality.raw_score == 0.94
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert qp.factual_groundedness.raw_score is None


@pytest.mark.anyio
async def test_topology_b_cancellation(async_session: AsyncSession):
    """Test cancellation of a multi-step workflow before step execution."""
    p01_client = P01RAGClient(base_url="http://mock-p01:8000", transport=create_mock_p01_transport())
    p02_client = P02HallucinationClient(base_url="http://mock-p02:8001", transport=create_mock_p02_transport())

    svc = OrchestrationService(session=async_session)
    svc.dispatcher.p01 = p01_client
    svc.dispatcher.p02 = p02_client

    req = EvaluationRequest(
        workflow_name="cancel_eval",
        topology=WorkflowTopology.TOPOLOGY_RAG_VERIFICATION,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
        ],
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )
    run, _ = await svc.create_evaluation_run(req)

    # Cancel while QUEUED
    await svc.cancel_run(run.id)

    # Workflow execution attempt on cancelled run must abort
    with pytest.raises(InvalidStateTransitionError, match="Cannot transition evaluation run from CANCELLED to RUNNING"):
        await svc.execute_workflow(run.id)

