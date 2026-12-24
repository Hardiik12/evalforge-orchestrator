"""Unit tests for P01 contracts, P02 contracts, and EvidenceMapper fidelity."""

import pytest
from pydantic import ValidationError

from app.contracts.p01_contract import (
    HybridConfig,
    P01EvaluationRequest,
    P01EvaluationRunOut,
)
from app.contracts.shared_evidence import (
    EvidenceChunkIn,
    SharedEvidenceRequest,
    SharedVerificationResponse,
    Verdict,
)
from app.services.mapping.evidence_mapper import (
    EvidenceMapper,
    EvidenceMappingError,
)


def test_p01_request_validation():
    """Verify P01 request model validation."""
    valid_req = P01EvaluationRequest(
        dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        top_k=5,
        retriever_type="bm25",
        hybrid_config=HybridConfig(bm25_weight=1.5, dense_weight=0.5, rrf_k=60),
    )
    assert valid_req.dataset_id == "b4b8e096-9622-4ae1-9431-c2ab625af798"
    assert valid_req.top_k == 5
    assert valid_req.retriever_type == "bm25"
    assert valid_req.hybrid_config.bm25_weight == 1.5

    # Extra fields forbidden
    with pytest.raises(ValidationError):
        P01EvaluationRequest(
            dataset_id="ds_123",
            unknown_param="disallowed",
        )


def test_p01_response_validation():
    """Verify P01 response parsing and metrics preservation."""
    raw = {
        "run_id": "run_p01_123",
        "dataset_id": "ds_123",
        "status": "completed",
        "config": {"top_k": 5, "retriever_type": "bm25"},
        "summary": {
            "retrieval": {
                "recall_at_k": 0.85,
                "precision_at_k": 0.35,
                "mrr": 0.90,
                "ndcg_at_k": 0.88,
                "evaluated_cases": 10,
                "labelled_cases": 10,
            }
        },
        "case_results": [
            {
                "case_id": "case_1",
                "question": "What is the corporate travel policy?",
                "candidate_answer": "Travel reports must be submitted in 14 days.",
                "retrieved": [
                    {
                        "chunk_id": "c_001",
                        "document_id": "doc_travel",
                        "score": 14.5,
                        "text": "All travel reports must be submitted within 14 calendar days.",
                    }
                ],
            }
        ],
    }
    validated = P01EvaluationRunOut.model_validate(raw)
    assert validated.run_id == "run_p01_123"
    assert validated.status == "completed"
    assert validated.summary["retrieval"]["ndcg_at_k"] == 0.88
    assert len(validated.case_results) == 1


def test_p02_shared_contract_validation():
    """Verify P02 SharedEvidenceRequest and SharedVerificationResponse parsing."""
    chunk = EvidenceChunkIn(
        chunk_id="chunk_101",
        document_id="doc_policy",
        text="Vacation accrues at 20 days per calendar year.",
        retrieval_score=12.5,
        retrieval_rank=1,
        retrieval_strategy="bm25",
        title="Policy Document",
        effective_date="2024-01-01",
        source_metadata={"department": "HR"},
    )
    assert chunk.chunk_id == "chunk_101"
    assert chunk.retrieval_rank == 1

    # Blank text rejected
    with pytest.raises(ValidationError):
        EvidenceChunkIn(
            chunk_id="chunk_err",
            document_id="doc_policy",
            text="   ",
            retrieval_score=1.0,
            retrieval_rank=1,
        )

    # Negative rank rejected
    with pytest.raises(ValidationError):
        EvidenceChunkIn(
            chunk_id="chunk_err",
            document_id="doc_policy",
            text="Valid text",
            retrieval_score=1.0,
            retrieval_rank=0,
        )

    # Valid SharedEvidenceRequest
    req = SharedEvidenceRequest(
        contract_version="1.0.0",
        request_id="req_ver_01",
        query="How many vacation days?",
        answer="Employees receive 20 days of vacation.",
        evidence_chunks=[chunk],
    )
    assert req.contract_version == "1.0.0"
    assert len(req.evidence_chunks) == 1

    # Response parsing
    resp_raw = {
        "contract_version": "1.0.0",
        "request_id": "req_ver_01",
        "analysis_id": "ana_999",
        "status": "completed",
        "verifier": "calibrated_deberta_v3",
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
                "text": "Employees receive 20 days of vacation.",
                "answer_start": 0,
                "answer_end": 38,
                "verdict": "SUPPORTED",
                "explanation": "Directly entailed by policy chunk.",
                "heuristic_score": 0.92,
                "supporting_chunk_ids": ["chunk_101"],
            }
        ],
    }
    resp = SharedVerificationResponse.model_validate(resp_raw)
    assert resp.analysis_id == "ana_999"
    assert resp.summary.supported == 1
    assert resp.claims[0].verdict == Verdict.SUPPORTED


def test_evidence_mapper_preserves_all_fields():
    """Verify EvidenceMapper preserves all 9 fields without synthetic distortion."""
    hit = {
        "chunk_id": "c_vacation_01",
        "document_id": "doc_hr_2024",
        "text": "Full-time employees receive 20 days paid leave.",
        "score": 15.75,
        "title": "Employee Leave Policy",
        "effective_date": "2024-01-15",
        "source_metadata": {"author": "HR Director", "confidential": False},
        "fusion_meta": {"bm25_rank": 1, "dense_rank": 2},
    }

    chunk = EvidenceMapper.map_p01_hit_to_evidence_chunk(
        hit=hit,
        rank=1,
        default_strategy="hybrid",
        p01_execution_id="p01_exec_777",
    )

    assert chunk.chunk_id == "c_vacation_01"
    assert chunk.document_id == "doc_hr_2024"
    assert chunk.text == "Full-time employees receive 20 days paid leave."
    assert chunk.retrieval_score == 15.75
    assert chunk.retrieval_rank == 1
    assert chunk.retrieval_strategy == "hybrid"
    assert chunk.title == "Employee Leave Policy"
    assert chunk.effective_date == "2024-01-15"
    assert chunk.source_metadata["author"] == "HR Director"
    assert chunk.source_metadata["fusion_meta"]["bm25_rank"] == 1
    # Provenance attribution
    assert chunk.source_metadata["_provenance"]["origin"] == "project_01_rag"
    assert chunk.source_metadata["_provenance"]["p01_execution_id"] == "p01_exec_777"


def test_evidence_mapper_rejects_missing_data():
    """Verify EvidenceMapper raises explicit EvidenceMappingError rather than inventing data."""
    # Missing chunk_id
    with pytest.raises(EvidenceMappingError, match="missing valid 'chunk_id'"):
        EvidenceMapper.map_p01_hit_to_evidence_chunk(
            {"document_id": "doc_1", "text": "hello", "score": 1.0},
            rank=1,
        )

    # Empty text
    with pytest.raises(EvidenceMappingError, match="empty text"):
        EvidenceMapper.map_p01_hit_to_evidence_chunk(
            {"chunk_id": "c_1", "document_id": "doc_1", "text": "   ", "score": 1.0},
            rank=1,
        )

    # Non-finite score
    with pytest.raises(EvidenceMappingError, match="non-finite"):
        EvidenceMapper.map_p01_hit_to_evidence_chunk(
            {"chunk_id": "c_1", "document_id": "doc_1", "text": "valid", "score": float("nan")},
            rank=1,
        )

    # Rank < 1
    with pytest.raises(EvidenceMappingError, match="rank must be >= 1"):
        EvidenceMapper.map_p01_hit_to_evidence_chunk(
            {"chunk_id": "c_1", "document_id": "doc_1", "text": "valid", "score": 1.0},
            rank=0,
        )


def test_evidence_mapper_build_p02_request():
    """Verify build_p02_request_from_p01_case extracts query, answer, and hits accurately."""
    case_result = {
        "case_id": "case_med_01",
        "question": "What is the recommended dose of ibuprofen?",
        "candidate_answer": "The recommended adult dose is 400mg every 4 to 6 hours.",
        "retrieved": [
            {
                "chunk_id": "chunk_ibup_01",
                "document_id": "doc_med_guide",
                "score": 11.2,
                "text": "For adults, 400 mg every 4 to 6 hours as needed.",
            }
        ],
    }

    p02_req = EvidenceMapper.build_p02_request_from_p01_case(
        case_result=case_result,
        p01_execution_id="run_p01_888",
        request_id="req_case_med_01",
        default_strategy="bm25",
    )

    assert p02_req.contract_version == "1.0.0"
    assert p02_req.request_id == "req_case_med_01"
    assert p02_req.query == "What is the recommended dose of ibuprofen?"
    assert p02_req.answer == "The recommended adult dose is 400mg every 4 to 6 hours."
    assert len(p02_req.evidence_chunks) == 1
    assert p02_req.evidence_chunks[0].chunk_id == "chunk_ibup_01"
    assert p02_req.evidence_chunks[0].retrieval_rank == 1
    assert p02_req.claims is None  # P02 will extract claims
