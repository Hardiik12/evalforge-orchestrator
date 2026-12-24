"""P01 (RAG Evaluation System) Request and Response Contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.shared_evidence import SharedClaimIn


class HybridConfig(BaseModel):
    """Configuration for Reciprocal Rank Fusion hybrid retrieval in P01."""

    model_config = ConfigDict(extra="forbid")

    bm25_weight: float = Field(default=1.0, ge=0.0)
    dense_weight: float = Field(default=1.0, ge=0.0)
    rrf_k: int = Field(default=60, ge=1)


class P01EvaluationRequest(BaseModel):
    """Native request format expected by P01 POST /api/v1/evaluations."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(description="Dataset ID registered in P01")
    top_k: int = Field(default=5, ge=1, le=50)
    retriever_type: Literal["bm25", "dense", "hybrid"] = "bm25"
    embedding_model: str = Field(default="all-MiniLM-L6-v2")
    hybrid_config: HybridConfig = Field(default_factory=HybridConfig)
    enable_verification: bool | None = Field(
        default=False,
        description="Whether P01 should invoke P02 internally; defaults to False when orchestrator manages verification.",
    )
    candidate_answers: dict[str, str] | None = Field(default=None)
    candidate_claims: dict[str, list[SharedClaimIn]] | None = Field(default=None)
    candidate_answer_mode: str | None = Field(default=None)


class P01RetrievedHit(BaseModel):
    """A single retrieved chunk hit from P01."""

    model_config = ConfigDict(extra="allow")

    chunk_id: str
    document_id: str
    score: float
    text: str
    title: str | None = None
    effective_date: str | None = None
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    fusion_meta: dict[str, Any] | None = None


class P01EvaluationRunOut(BaseModel):
    """Native response model from P01 POST /api/v1/evaluations and GET /api/v1/evaluations/{run_id}."""

    model_config = ConfigDict(extra="allow")

    run_id: str
    dataset_id: str
    status: str
    config: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)
    case_results: list[dict[str, Any]] = Field(default_factory=list)
