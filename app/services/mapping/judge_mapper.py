"""Judge Evidence, Candidate Response, and Rubric Provenance Mapping Layer.

Provides lossless mapping and provenance preservation for Project 03 (LLM-as-a-Judge):
- Translates retrieved evidence chunks from P01 into P03 supporting evidence items.
- Translates verified evidence chunks from P02 into P03 supporting evidence items.
- Constructs immutable CandidateResponseProvenance with cryptographic SHA-256 hashes.
- Constructs RubricProvenance preserving criteria, scale, and direction of improvement.
- Enforces zero data loss, zero synthetic fabrication, and fail-closed validation.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

from app.contracts.enums import DirectionOfImprovement
from app.contracts.p01_contract import P01RetrievedHit
from app.contracts.p03_contract import (
    CandidateResponseOrigin,
    CandidateResponseProvenance,
    P03PairwiseRequest,
    P03PointwiseRequest,
    P03SupportingEvidenceItem,
    RubricProvenance,
)
from app.contracts.shared_evidence import EvidenceChunkIn


class JudgeMappingError(ValueError):
    """Raised when evidence or candidate response fails strict validation."""
    pass


class JudgeEvidenceMapper:
    """Lossless translation and provenance builder for Project 03 LLM-as-a-Judge."""

    @staticmethod
    def compute_sha256(text: str) -> str:
        """Compute SHA-256 hexadecimal digest of text content."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @classmethod
    def build_candidate_provenance(
        cls,
        candidate_text: str,
        response_id: str | None = None,
        origin: CandidateResponseOrigin | str = CandidateResponseOrigin.EXTERNAL_INPUT,
        source_service: str = "orchestrator",
        claims: list[dict[str, Any]] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CandidateResponseProvenance:
        """Construct immutable cryptographic provenance for an evaluated candidate response."""
        stripped = candidate_text.strip()
        if not stripped:
            raise JudgeMappingError("Candidate response text must not be empty or blank")

        content_hash = cls.compute_sha256(stripped)
        resp_id = response_id or f"cand_{content_hash[:12]}"
        now_utc = datetime.now(UTC).isoformat()
        preview = stripped[:200] + ("..." if len(stripped) > 200 else "")

        if isinstance(origin, str):
            origin = CandidateResponseOrigin(origin)

        return CandidateResponseProvenance(
            response_id=resp_id,
            origin=origin,
            source_service=source_service,
            content_hash=content_hash,
            created_at=now_utc,
            text_preview=preview,
            claims=claims,
            metadata=metadata or {},
        )

    @staticmethod
    def build_rubric_provenance(
        rubric_id: str,
        rubric_version: str,
        rubric_fingerprint: str | None = None,
        criteria_summary: list[str] | None = None,
        dimension_weights: dict[str, float] | None = None,
        scale_min: int = 1,
        scale_max: int = 5,
        direction_of_improvement: DirectionOfImprovement = DirectionOfImprovement.HIGHER_IS_BETTER,
    ) -> RubricProvenance:
        """Construct provenance and scoring contract for an evaluation rubric."""
        return RubricProvenance(
            rubric_id=rubric_id,
            rubric_version=rubric_version,
            rubric_fingerprint=rubric_fingerprint,
            criteria_summary=criteria_summary or [
                "relevance", "factual_accuracy", "completeness", "clarity", "instruction_following"
            ],
            dimension_weights=dimension_weights or {
                "relevance": 0.25,
                "factual_accuracy": 0.25,
                "completeness": 0.20,
                "clarity": 0.15,
                "instruction_following": 0.15,
            },
            scale_min=scale_min,
            scale_max=scale_max,
            direction_of_improvement=direction_of_improvement,
            is_active=True,
        )

    @classmethod
    def map_p01_hit_to_supporting_evidence(
        cls,
        hit: P01RetrievedHit | dict[str, Any],
    ) -> P03SupportingEvidenceItem:
        """Translate a Project 01 retrieved hit to a P03 SupportingEvidenceItem losslessly."""
        if isinstance(hit, dict):
            chunk_id = str(hit.get("chunk_id", "")).strip()
            doc_id = str(hit.get("document_id", "")).strip()
            text = str(hit.get("text", "")).strip()
            score = hit.get("score")
            meta = hit.get("metadata", {}) or {}
            title = meta.get("title")
        else:
            chunk_id = hit.chunk_id.strip()
            doc_id = hit.document_id.strip()
            text = hit.text.strip()
            score = hit.score
            title = hit.metadata.get("title") if hit.metadata else None

        if not chunk_id:
            raise JudgeMappingError("P01 retrieved hit missing mandatory 'chunk_id'")
        if not doc_id:
            raise JudgeMappingError("P01 retrieved hit missing mandatory 'document_id'")
        if not text:
            raise JudgeMappingError("P01 retrieved hit has empty 'text'")

        return P03SupportingEvidenceItem(
            chunk_id=chunk_id,
            document_id=doc_id,
            text=text,
            title=title,
            retrieval_score=float(score) if score is not None else None,
        )

    @classmethod
    def map_evidence_chunk_to_supporting_evidence(
        cls,
        chunk: EvidenceChunkIn | dict[str, Any],
    ) -> P03SupportingEvidenceItem:
        """Translate a P02/Shared evidence chunk to a P03 SupportingEvidenceItem losslessly."""
        if isinstance(chunk, dict):
            chunk_id = str(chunk.get("chunk_id", "")).strip()
            doc_id = str(chunk.get("document_id", "")).strip()
            text = str(chunk.get("text", "")).strip()
            title = chunk.get("title")
            score = chunk.get("retrieval_score") if chunk.get("retrieval_score") is not None else chunk.get("score")
        else:
            chunk_id = chunk.chunk_id.strip()
            doc_id = chunk.document_id.strip()
            text = chunk.text.strip()
            title = chunk.title
            score = getattr(chunk, "retrieval_score", None)
            if score is None:
                score = getattr(chunk, "score", None)

        if not chunk_id:
            raise JudgeMappingError("Evidence chunk missing mandatory 'chunk_id'")
        if not doc_id:
            raise JudgeMappingError("Evidence chunk missing mandatory 'document_id'")
        if not text:
            raise JudgeMappingError("Evidence chunk has empty 'text'")

        return P03SupportingEvidenceItem(
            chunk_id=chunk_id,
            document_id=doc_id,
            text=text,
            title=title,
            retrieval_score=float(score) if score is not None else None,
        )

    @classmethod
    def build_pointwise_request(
        cls,
        query: str,
        candidate_answer: str,
        reference_answer: str | None = None,
        supporting_evidence: list[P03SupportingEvidenceItem] | None = None,
        rubric_id: str = "evalforge-default-5dim",
        rubric_version: str = "1.0.0",
        judge_provider: str = "mock",
        judge_model: str = "deterministic-v1",
        temperature: float = 0.0,
        request_id: str | None = None,
    ) -> P03PointwiseRequest:
        """Construct and validate a P03PointwiseRequest."""
        q = query.strip()
        if len(q) < 3:
            raise JudgeMappingError(f"Query must have length >= 3, got: '{q}'")
        ans = candidate_answer.strip()
        if len(ans) < 1:
            raise JudgeMappingError("Candidate answer must not be empty")

        req_id = request_id or f"p03_req_{uuid.uuid4().hex[:12]}"

        return P03PointwiseRequest(
            request_id=req_id,
            query=q,
            candidate_answer=ans,
            reference_answer=reference_answer.strip() if reference_answer else None,
            supporting_evidence=supporting_evidence or [],
            rubric_id=rubric_id,
            rubric_version=rubric_version,
            judge_provider=judge_provider,
            judge_model=judge_model,
            temperature=temperature,
        )

    @classmethod
    def build_pairwise_request(
        cls,
        query: str,
        candidate_a: str,
        candidate_b: str,
        reference_answer: str | None = None,
        supporting_evidence: list[P03SupportingEvidenceItem] | None = None,
        enable_counterbalanced_swap: bool = True,
        rubric_id: str = "evalforge-default-5dim",
        rubric_version: str = "1.0.0",
        judge_provider: str = "mock",
        judge_model: str = "deterministic-v1",
        temperature: float = 0.0,
        request_id: str | None = None,
    ) -> P03PairwiseRequest:
        """Construct and validate a P03PairwiseRequest."""
        q = query.strip()
        if len(q) < 3:
            raise JudgeMappingError(f"Query must have length >= 3, got: '{q}'")
        ca = candidate_a.strip()
        if len(ca) < 1:
            raise JudgeMappingError("Candidate A must not be empty")
        cb = candidate_b.strip()
        if len(cb) < 1:
            raise JudgeMappingError("Candidate B must not be empty")

        req_id = request_id or f"p03_pair_{uuid.uuid4().hex[:12]}"

        return P03PairwiseRequest(
            request_id=req_id,
            query=q,
            candidate_a=ca,
            candidate_b=cb,
            reference_answer=reference_answer.strip() if reference_answer else None,
            supporting_evidence=supporting_evidence or [],
            enable_counterbalanced_swap=enable_counterbalanced_swap,
            rubric_id=rubric_id,
            rubric_version=rubric_version,
            judge_provider=judge_provider,
            judge_model=judge_model,
            temperature=temperature,
        )
