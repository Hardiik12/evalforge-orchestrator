"""Unit tests for Project 03 (LLM-as-a-Judge) contracts, mapping, and provenance."""

import pytest

from app.contracts.enums import (
    DirectionOfImprovement,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.p01_contract import P01RetrievedHit
from app.contracts.p03_contract import (
    CandidateResponseOrigin,
    P03DimensionScore,
    P03JudgeExecutionMetadata,
    P03PairwiseResponse,
    P03PointwiseResponse,
    P03SupportingEvidenceItem,
    PairwiseWinner,
)
from app.contracts.responses import ProjectExecutionResponse
from app.contracts.shared_evidence import EvidenceChunkIn
from app.services.aggregation.aggregator import ResultAggregator
from app.services.mapping.judge_mapper import (
    JudgeEvidenceMapper,
    JudgeMappingError,
)


def test_candidate_response_provenance_builder():
    """Verify CandidateResponseProvenance builder computes SHA-256 hash and validates inputs."""
    text = "Paris is the capital of France and its cultural center."
    prov = JudgeEvidenceMapper.build_candidate_provenance(
        candidate_text=text,
        response_id="cand_test_01",
        origin=CandidateResponseOrigin.EXTERNAL_INPUT,
        source_service="orchestrator",
    )
    assert prov.response_id == "cand_test_01"
    assert prov.origin == CandidateResponseOrigin.EXTERNAL_INPUT
    assert prov.source_service == "orchestrator"
    assert len(prov.content_hash) == 64
    assert prov.content_hash == JudgeEvidenceMapper.compute_sha256(text)
    assert "Paris is the capital" in prov.text_preview


def test_candidate_response_provenance_blank_rejected():
    """Verify CandidateResponseProvenance rejects blank candidate text."""
    with pytest.raises(JudgeMappingError, match="Candidate response text must not be empty"):
        JudgeEvidenceMapper.build_candidate_provenance(candidate_text="   ")


def test_rubric_provenance_builder():
    """Verify RubricProvenance builder records criteria, scale, and direction."""
    rubric = JudgeEvidenceMapper.build_rubric_provenance(
        rubric_id="evalforge-default-5dim",
        rubric_version="1.0.0",
        rubric_fingerprint="sha256_mock_hash",
        criteria_summary=["relevance", "clarity", "factual_alignment"],
        dimension_weights={"relevance": 0.4, "clarity": 0.3, "factual_alignment": 0.3},
    )
    assert rubric.rubric_id == "evalforge-default-5dim"
    assert rubric.rubric_version == "1.0.0"
    assert rubric.scale_min == 1
    assert rubric.scale_max == 5
    assert rubric.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert rubric.rubric_fingerprint == "sha256_mock_hash"
    assert "relevance" in rubric.criteria_summary


def test_p01_hit_to_supporting_evidence_mapping():
    """Verify P01 retrieved hits are losslessly mapped to P03SupportingEvidenceItem."""
    hit = P01RetrievedHit(
        chunk_id="chunk_paris_01",
        document_id="doc_france",
        text="Paris is the capital of France with a population over 2 million.",
        score=3.85,
        rank=1,
        source_uri="https://wiki/france",
        metadata={"title": "Geography of France"},
    )
    item = JudgeEvidenceMapper.map_p01_hit_to_supporting_evidence(hit)
    assert item.chunk_id == "chunk_paris_01"
    assert item.document_id == "doc_france"
    assert item.text == hit.text
    assert item.title == "Geography of France"
    assert item.retrieval_score == 3.85


def test_p01_hit_mapping_rejects_missing_data():
    """Verify mapper rejects hits with missing chunk_id, document_id, or empty text."""
    with pytest.raises(JudgeMappingError, match="missing mandatory 'chunk_id'"):
        JudgeEvidenceMapper.map_p01_hit_to_supporting_evidence({"chunk_id": "", "document_id": "doc1", "text": "valid"})

    with pytest.raises(JudgeMappingError, match="empty 'text'"):
        JudgeEvidenceMapper.map_p01_hit_to_supporting_evidence({"chunk_id": "c1", "document_id": "doc1", "text": "   "})


def test_p02_chunk_to_supporting_evidence_mapping():
    """Verify P02 evidence chunks are losslessly mapped to P03SupportingEvidenceItem."""
    chunk = EvidenceChunkIn(
        chunk_id="chunk_ev_01",
        document_id="doc_01",
        text="Photosynthesis converts solar energy to chemical energy.",
        title="Plant Biology",
        retrieval_score=0.92,
        retrieval_rank=1,
    )
    item = JudgeEvidenceMapper.map_evidence_chunk_to_supporting_evidence(chunk)
    assert item.chunk_id == "chunk_ev_01"
    assert item.document_id == "doc_01"
    assert item.text == chunk.text
    assert item.title == "Plant Biology"
    assert item.retrieval_score == 0.92


def test_pointwise_request_and_response_validation():
    """Verify P03 pointwise request and response models strictly validate."""
    req = JudgeEvidenceMapper.build_pointwise_request(
        query="Explain photosynthesis in plants",
        candidate_answer="Photosynthesis occurs in chloroplasts and uses chlorophyll.",
        supporting_evidence=[
            P03SupportingEvidenceItem(
                chunk_id="c1", document_id="d1", text="Chloroplasts contain chlorophyll.", retrieval_score=0.9
            )
        ],
    )
    assert req.query == "Explain photosynthesis in plants"
    assert len(req.supporting_evidence) == 1

    resp = P03PointwiseResponse(
        contract_version="1.0.0",
        request_id=req.request_id,
        evaluation_id="eval_point_001",
        rubric_id="evalforge-default-5dim",
        rubric_version="1.0.0",
        scores=[
            P03DimensionScore(
                dimension_id="relevance",
                score=5,
                justification="Directly answers the query with accurate botanical terminology.",
                cited_chunk_ids=["c1"],
                confidence=0.95,
            )
        ],
        weighted_overall_score=4.8,
        aggregation_status="COMPLETE",
        is_complete=True,
        evidence_limitation_disclosure="Factual grounding verifiable via supplied corpus.",
        summary_rationale="The candidate provided a precise, coherent summary of photosynthetic biology.",
        status="COMPLETED",
        execution_metadata=P03JudgeExecutionMetadata(
            provider="mock",
            model="deterministic-v1",
            prompt_template_id="pointwise_v1",
            prompt_template_sha256="abc123sha",
            latency_ms=15.4,
            prompt_tokens=120,
            completion_tokens=45,
            total_cost_usd=0.0002,
            model_reported_confidence=0.95,
            execution_timestamp="2026-11-11T18:00:00Z",
        ),
    )
    assert resp.evaluation_id == "eval_point_001"
    assert resp.weighted_overall_score == 4.8
    assert resp.scores[0].score == 5


def test_pairwise_request_and_response_validation():
    """Verify P03 pairwise comparison model validates and preserves tie/winner semantics."""
    pair_req = JudgeEvidenceMapper.build_pairwise_request(
        query="What is the capital of Australia?",
        candidate_a="Canberra is the capital of Australia.",
        candidate_b="Sydney is the capital of Australia.",
        reference_answer="Canberra",
    )
    assert pair_req.candidate_a == "Canberra is the capital of Australia."
    assert pair_req.candidate_b == "Sydney is the capital of Australia."

    pair_resp = P03PairwiseResponse(
        contract_version="1.0.0",
        request_id=pair_req.request_id,
        evaluation_id="eval_pair_001",
        pass1_raw_winner="Candidate 1",
        pass1_normalized_winner=PairwiseWinner.A_WINS,
        pass2_raw_winner="Candidate 2",
        pass2_normalized_winner=PairwiseWinner.A_WINS,
        final_winner=PairwiseWinner.A_WINS,
        swap_consistent=True,
        position_bias_detected=False,
        comparison_rationale="Candidate A correctly identifies Canberra; Candidate B incorrectly claims Sydney.",
        status="COMPLETED",
        execution_metadata=P03JudgeExecutionMetadata(
            provider="mock",
            model="deterministic-v1",
            prompt_template_id="pairwise_v1",
            prompt_template_sha256="def456sha",
            latency_ms=22.1,
            prompt_tokens=210,
            completion_tokens=60,
            total_cost_usd=0.0004,
            model_reported_confidence=0.98,
            execution_timestamp="2026-11-11T18:00:00Z",
        ),
    )
    assert pair_resp.final_winner == PairwiseWinner.A_WINS
    assert pair_resp.swap_consistent is True
    assert pair_resp.position_bias_detected is False


def test_quality_profile_p03_pointwise_measured():
    """Verify ResultAggregator populates qualitative_rubric_alignment as MEASURED for pointwise evaluation."""
    agg = ResultAggregator()
    p03_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_test_001",
        correlation_id="corr_01",
        project_id=ProjectIdentifier.PROJECT_03_JUDGE,
        project_execution_id="eval_point_001",
        status="COMPLETED",
        metrics={
            "provider": "openai",
            "weighted_overall_score": 4.5,
            "overall_score": 4.5,
            "score_relevance": 5,
            "score_clarity": 4,
            "latency_ms": 14.2,
        },
        artifacts=[],
        evidence_references=["evalforge-default-5dim", "cand_01", "chunk_01"],
        errors=[],
        warnings=[],
        execution_time_ms=15,
        actual_cost_usd=0.0002,
        is_simulated_cost=False,
    )
    result = agg.assemble_unified_result(
        evaluation_run_id="run_test_001",
        workflow_name="test_p03_eval",
        topology=WorkflowTopology.TOPOLOGY_STANDALONE_JUDGE,
        overall_status="COMPLETED",
        project_results={ProjectIdentifier.PROJECT_03_JUDGE.value: p03_res},
        evidence_artifacts=[],
        total_cases=1,
    )
    dim = result.quality_profile.qualitative_rubric_alignment
    assert dim.measurement_status == MeasurementStatus.MEASURED
    assert dim.raw_score == 4.5
    assert dim.original_scale_and_range == "1.0 - 5.0 Likert"
    assert dim.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert "Judge confidence is model self-reported" in dim.limitations[0]

    # Other dimensions must remain NOT_EXECUTED
    assert result.quality_profile.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert result.quality_profile.factual_groundedness.measurement_status == MeasurementStatus.NOT_EXECUTED


def test_quality_profile_p03_pairwise_measured():
    """Verify ResultAggregator populates qualitative_rubric_alignment for pairwise comparison."""
    agg = ResultAggregator()
    p03_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_test_002",
        correlation_id="corr_02",
        project_id=ProjectIdentifier.PROJECT_03_JUDGE,
        project_execution_id="eval_pair_001",
        status="COMPLETED",
        metrics={
            "provider": "openai",
            "final_winner": "A_WINS",
            "swap_consistent": 1,
            "position_bias_detected": 0,
        },
        artifacts=[],
        evidence_references=["evalforge-default-5dim", "cand_a", "cand_b"],
        errors=[],
        warnings=[],
        execution_time_ms=22,
        actual_cost_usd=0.0004,
        is_simulated_cost=False,
    )
    result = agg.assemble_unified_result(
        evaluation_run_id="run_test_002",
        workflow_name="test_p03_pair",
        topology=WorkflowTopology.TOPOLOGY_STANDALONE_JUDGE,
        overall_status="COMPLETED",
        project_results={ProjectIdentifier.PROJECT_03_JUDGE.value: p03_res},
        evidence_artifacts=[],
        total_cases=1,
    )
    dim = result.quality_profile.qualitative_rubric_alignment
    assert dim.measurement_status == MeasurementStatus.MEASURED
    assert dim.metric_identifier == "final_winner"
    assert "Pairwise outcome: A_WINS" in dim.limitations[0]


def test_quality_profile_p03_outcome_unknown():
    """Verify ResultAggregator records INSUFFICIENT_EVIDENCE on P03 OUTCOME_UNKNOWN."""
    agg = ResultAggregator()
    p03_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_test_003",
        correlation_id="corr_03",
        project_id=ProjectIdentifier.PROJECT_03_JUDGE,
        project_execution_id="p03_unknown_01",
        status="OUTCOME_UNKNOWN",
        metrics={},
        artifacts=[],
        evidence_references=[],
        errors=["Request timed out in-flight"],
        warnings=[],
        execution_time_ms=30000,
        actual_cost_usd=0.0,
        is_simulated_cost=True,
    )
    result = agg.assemble_unified_result(
        evaluation_run_id="run_test_003",
        workflow_name="test_p03_timeout",
        topology=WorkflowTopology.TOPOLOGY_STANDALONE_JUDGE,
        overall_status="COMPLETED_WITH_FAILURES",
        project_results={ProjectIdentifier.PROJECT_03_JUDGE.value: p03_res},
        evidence_artifacts=[],
        total_cases=1,
    )
    dim = result.quality_profile.qualitative_rubric_alignment
    assert dim.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert dim.raw_score is None
    assert "unknown outcome" in dim.limitations[0]
