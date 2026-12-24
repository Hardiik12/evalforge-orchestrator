"""Evidence Mapping Layer.

Translates Project 01 (RAG) retrieval outputs into Project 02 (Hallucination Detector)
SharedEvidenceRequest models with strict provenance preservation, schema validation,
and zero synthetic data injection.
"""

from __future__ import annotations

import math
from typing import Any

from app.contracts.shared_evidence import (
    EvidenceChunkIn,
    SharedClaimIn,
    SharedEvidenceRequest,
)


class EvidenceMappingError(ValueError):
    """Raised when P01 retrieval outputs cannot be mapped to valid P02 evidence inputs."""
    pass


class EvidenceMapper:
    """Deterministic, versioned mapping layer between P01 and P02."""

    MAPPING_VERSION: str = "1.0.0"

    @classmethod
    def map_p01_hit_to_evidence_chunk(
        cls,
        hit: dict[str, Any],
        rank: int,
        default_strategy: str = "bm25",
        p01_execution_id: str | None = None,
    ) -> EvidenceChunkIn:
        """Map a single P01 retrieval hit to a P02 EvidenceChunkIn model.

        Preserves:
        - Original chunk_id / document_id
        - Verbatim text
        - Retrieval rank and score
        - Retrieval strategy
        - Title and effective_date
        - Source metadata and fusion metadata
        - Downstream execution provenance
        """
        if not isinstance(hit, dict):
            raise EvidenceMappingError(f"Retrieval hit must be a dict, got {type(hit).__name__}")

        raw_chunk_id = hit.get("chunk_id") or hit.get("id")
        if not raw_chunk_id or not str(raw_chunk_id).strip():
            raise EvidenceMappingError("Retrieval hit missing valid 'chunk_id' or 'id'")
        chunk_id = str(raw_chunk_id).strip()

        raw_document_id = hit.get("document_id")
        if not raw_document_id or not str(raw_document_id).strip():
            raise EvidenceMappingError(f"Retrieval hit '{chunk_id}' missing valid 'document_id'")
        document_id = str(raw_document_id).strip()

        raw_text = hit.get("text")
        if raw_text is None or not str(raw_text).strip():
            raise EvidenceMappingError(f"Retrieval hit '{chunk_id}' has empty text")
        text = str(raw_text).strip()

        raw_score = hit.get("score")
        if raw_score is None:
            raise EvidenceMappingError(f"Retrieval hit '{chunk_id}' missing 'score'")
        try:
            score = float(raw_score)
        except (TypeError, ValueError) as exc:
            raise EvidenceMappingError(f"Retrieval hit '{chunk_id}' has non-numeric score '{raw_score}'") from exc

        if not math.isfinite(score):
            raise EvidenceMappingError(f"Retrieval hit '{chunk_id}' has non-finite score {score}")

        if rank < 1:
            raise EvidenceMappingError(f"Retrieval rank must be >= 1, got {rank}")

        raw_title = hit.get("title")
        title = str(raw_title).strip() if raw_title is not None and str(raw_title).strip() else None

        raw_date = hit.get("effective_date")
        effective_date = str(raw_date).strip() if raw_date is not None and str(raw_date).strip() else None

        strategy = str(hit.get("retrieval_strategy") or default_strategy).strip() or "bm25"

        # Preserve metadata without rewriting
        source_meta: dict[str, Any] = {}
        if isinstance(hit.get("source_metadata"), dict):
            source_meta.update(hit["source_metadata"])
        if isinstance(hit.get("fusion_meta"), dict):
            source_meta["fusion_meta"] = hit["fusion_meta"]

        # Provenance attribution
        source_meta["_provenance"] = {
            "origin": "project_01_rag",
            "p01_execution_id": p01_execution_id,
            "mapping_version": cls.MAPPING_VERSION,
        }

        try:
            return EvidenceChunkIn(
                chunk_id=chunk_id,
                document_id=document_id,
                title=title,
                text=text,
                retrieval_score=score,
                retrieval_rank=rank,
                retrieval_strategy=strategy,
                effective_date=effective_date,
                source_metadata=source_meta,
            )
        except Exception as exc:
            raise EvidenceMappingError(f"Validation failure mapping chunk '{chunk_id}': {exc}") from exc

    @classmethod
    def build_p02_request_from_p01_case(
        cls,
        case_result: dict[str, Any],
        p01_execution_id: str,
        request_id: str,
        default_strategy: str = "bm25",
        override_answer: str | None = None,
        pre_extracted_claims: list[dict[str, Any]] | None = None,
    ) -> SharedEvidenceRequest:
        """Construct a validated SharedEvidenceRequest from a P01 evaluation case result.

        Extracts query, candidate answer, and retrieved hits without altering source text.
        """
        # Resolve query
        query = (
            case_result.get("question")
            or case_result.get("case", {}).get("question")
            or case_result.get("query")
        )
        if not query or not str(query).strip():
            raise EvidenceMappingError("Case result missing valid 'question' or 'query'")
        query_str = str(query).strip()

        # Resolve candidate answer
        answer = (
            override_answer
            or case_result.get("candidate_answer")
            or case_result.get("case", {}).get("candidate_answer")
            or case_result.get("reference_answer")
            or case_result.get("case", {}).get("reference_answer")
            or case_result.get("answer")
        )
        if not answer or not str(answer).strip():
            raise EvidenceMappingError(
                f"Case '{case_result.get('case_id', 'unknown')}' missing candidate answer for verification"
            )
        answer_str = str(answer).strip()

        # Resolve retrieved hits
        retrieved_hits = (
            case_result.get("retrieved")
            or case_result.get("retrieval", {}).get("retrieved")
            or case_result.get("retrieved_hits")
            or case_result.get("retrieval", {}).get("retrieved_hits")
        )
        if not retrieved_hits or not isinstance(retrieved_hits, list):
            raise EvidenceMappingError(
                f"Case '{case_result.get('case_id', 'unknown')}' has no retrieved evidence hits"
            )

        evidence_chunks: list[EvidenceChunkIn] = []
        for rank, hit in enumerate(retrieved_hits, start=1):
            chunk = cls.map_p01_hit_to_evidence_chunk(
                hit=hit,
                rank=rank,
                default_strategy=default_strategy,
                p01_execution_id=p01_execution_id,
            )
            evidence_chunks.append(chunk)

        # Resolve pre-extracted claims if provided
        claims: list[SharedClaimIn] | None = None
        if pre_extracted_claims:
            claims = []
            for c in pre_extracted_claims:
                claims.append(SharedClaimIn(**c))

        try:
            return SharedEvidenceRequest(
                contract_version="1.0.0",
                request_id=request_id,
                query=query_str,
                answer=answer_str,
                claims=claims,
                evidence_chunks=evidence_chunks,
                verification_strategy="conflict_aware_composite",
            )
        except Exception as exc:
            raise EvidenceMappingError(f"Failed constructing SharedEvidenceRequest: {exc}") from exc

