"""Project 03 (LLM-as-a-Judge) contract models and provenance specifications.

Strictly models the actual endpoints and response structures of evalforge-llm-judge:
- Pointwise evaluation (/api/v1/evaluations/pointwise)
- Pairwise evaluation (/api/v1/evaluations/pairwise)
- Cross-project evaluation (/api/v1/ecosystem/evaluate)
- Ecosystem run execution (/api/v1/ecosystem/runs)
- Rubrics (/api/v1/rubrics)
- System prompts (/api/v1/prompts)
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.enums import DirectionOfImprovement


class CandidateResponseOrigin(StrEnum):
    """Explicit provenance origin of an evaluated candidate response."""

    EXTERNAL_INPUT = "EXTERNAL_INPUT"
    DOWNSTREAM_SERVICE = "DOWNSTREAM_SERVICE"
    GENERATED_BY_SUPPORTED_COMPONENT = "GENERATED_BY_SUPPORTED_COMPONENT"


class PairwiseWinner(StrEnum):
    """Normalized pairwise comparison outcome."""

    A_WINS = "A_WINS"
    B_WINS = "B_WINS"
    TIE = "TIE"
    UNABLE_TO_DETERMINE = "UNABLE_TO_DETERMINE"


class CandidateResponseProvenance(BaseModel):
    """Cryptographic and contextual provenance for an evaluated candidate response."""

    model_config = ConfigDict(extra="forbid")

    response_id: str = Field(..., description="Unique candidate response identifier")
    origin: CandidateResponseOrigin = Field(..., description="Origin source category")
    source_service: str = Field(..., description="Service emitting or ingesting the candidate response")
    content_hash: str = Field(..., description="SHA-256 digest of verbatim candidate text")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    text_preview: str = Field(..., description="Truncated or complete preview of candidate text")
    claims: list[dict[str, Any]] | None = Field(default=None, description="Pre-extracted claims if present")
    metadata: dict[str, Any] = Field(default_factory=dict)


class RubricProvenance(BaseModel):
    """Provenance and specification metadata for the evaluation rubric."""

    model_config = ConfigDict(extra="forbid")

    rubric_id: str
    rubric_version: str
    rubric_fingerprint: str | None = None
    criteria_summary: list[str] = Field(default_factory=list)
    scale_min: int = Field(default=1)
    scale_max: int = Field(default=5)
    direction_of_improvement: DirectionOfImprovement = Field(default=DirectionOfImprovement.HIGHER_IS_BETTER)
    dimension_weights: dict[str, float] = Field(default_factory=dict)
    is_active: bool = True


class P03SupportingEvidenceItem(BaseModel):
    """Evidence passage formatted for P03 evaluation."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    document_id: str
    text: str = Field(..., min_length=1)
    title: str | None = None
    retrieval_score: float | None = None


class P03DimensionScore(BaseModel):
    """Scoring and rationale for a single rubric dimension."""

    model_config = ConfigDict(extra="forbid")

    dimension_id: str
    score: int | None = Field(default=None, ge=1, le=5)
    justification: str
    cited_chunk_ids: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    is_abstained: bool = False
    abstention_reason: str | None = None


class P03JudgeExecutionMetadata(BaseModel):
    """Execution telemetry and token metrics from the judge invocation."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    model_revision: str | None = None
    prompt_template_id: str
    prompt_template_sha256: str
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    latency_ms: float = Field(ge=0.0)
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_cost_usd: float | None = None
    model_reported_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    calibrated_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence_is_calibrated: bool = False
    execution_timestamp: str


class P03PointwiseRequest(BaseModel):
    """Request payload for pointwise candidate evaluation against a rubric."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    query: str = Field(..., min_length=3)
    candidate_answer: str = Field(..., min_length=1)
    reference_answer: str | None = None
    supporting_evidence: list[P03SupportingEvidenceItem] = Field(default_factory=list)
    rubric_id: str = "evalforge-default-5dim"
    rubric_version: str = "1.0.0"
    judge_provider: str = "mock"
    judge_model: str = "deterministic-v1"
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)


class P03PointwiseResponse(BaseModel):
    """Response payload emitted by P03 pointwise evaluation."""

    model_config = ConfigDict(extra="forbid")

    contract_version: str = "1.0.0"
    request_id: str
    evaluation_id: str
    rubric_id: str
    rubric_version: str
    scores: list[P03DimensionScore] = Field(..., min_length=1)
    weighted_overall_score: float | None = Field(default=None, ge=1.0, le=5.0)
    aggregation_status: str
    is_complete: bool
    evidence_limitation_disclosure: str
    summary_rationale: str
    status: str
    execution_metadata: P03JudgeExecutionMetadata


class P03PairwiseRequest(BaseModel):
    """Request payload for pairwise candidate comparison."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    query: str = Field(..., min_length=3)
    candidate_a: str = Field(..., min_length=1)
    candidate_b: str = Field(..., min_length=1)
    reference_answer: str | None = None
    supporting_evidence: list[P03SupportingEvidenceItem] = Field(default_factory=list)
    enable_counterbalanced_swap: bool = True
    rubric_id: str = "evalforge-default-5dim"
    rubric_version: str = "1.0.0"
    judge_provider: str = "mock"
    judge_model: str = "deterministic-v1"
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)


class P03PairwiseResponse(BaseModel):
    """Response payload emitted by P03 pairwise evaluation."""

    model_config = ConfigDict(extra="forbid")

    contract_version: str = "1.0.0"
    request_id: str
    evaluation_id: str
    pass1_raw_winner: str
    pass1_normalized_winner: PairwiseWinner
    pass2_raw_winner: str | None = None
    pass2_normalized_winner: PairwiseWinner | None = None
    final_winner: PairwiseWinner
    swap_consistent: bool
    position_bias_detected: bool
    position_sensitivity_note: str | None = None
    comparison_rationale: str
    status: str
    execution_metadata: P03JudgeExecutionMetadata
    pass1_execution_metadata: P03JudgeExecutionMetadata | None = None
    pass2_execution_metadata: P03JudgeExecutionMetadata | None = None


class P03CrossProjectEvaluationRequest(BaseModel):
    """Cross-project request conforming to P03's /api/v1/ecosystem/evaluate schema."""

    model_config = ConfigDict(extra="forbid")

    contract_version: str = "1.0.0"
    request_id: str
    evaluation_id: str
    source_project: str = "standalone"
    source_run_id: str | None = None
    source_case_id: str | None = None
    dataset_id: str | None = None
    dataset_version: str | None = None
    dataset_fingerprint: str | None = None
    query: str
    candidate_answer: str
    reference_answer: str | None = None
    retrieved_evidence: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] | None = None
    verification_result: dict[str, Any] | None = None
    rubric_id: str = "evalforge-default-5dim"
    rubric_version: str = "1.0.0"
    prompt_version: str = "1.0.0"
    judge_provider: str = "mock"
    judge_model: str = "deterministic-v1"
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    evaluation_context: dict[str, Any] = Field(default_factory=dict)
    provenance_metadata: dict[str, Any] = Field(default_factory=dict)


class P03CrossProjectEvaluationResponse(BaseModel):
    """Cross-project response conforming to P03's /api/v1/ecosystem/evaluate schema."""

    model_config = ConfigDict(extra="forbid")

    contract_version: str = "1.0.0"
    request_id: str
    evaluation_id: str
    judge_run_id: str | None = None
    source_project: str
    source_run_id: str | None = None
    source_case_id: str | None = None
    overall_score: float | None = Field(default=None, ge=1.0, le=5.0)
    dimension_scores: list[P03DimensionScore] = Field(default_factory=list)
    justifications: dict[str, str] = Field(default_factory=dict)
    summary_rationale: str
    confidence_type: str = "MODEL_REPORTED"
    confidence_is_calibrated: bool = False
    model_reported_confidence: float | None = None
    calibrated_confidence: float | None = None
    abstention_status: str | None = None
    failure_status: str | None = None
    is_complete: bool = True
    evidence_limitation_disclosure: str | None = None
    provider: str
    model: str
    prompt_fingerprint: str
    rubric_fingerprint: str
    timestamps: dict[str, str] = Field(default_factory=dict)
    verification_summary: dict[str, Any] | None = None
    retrieval_summary: dict[str, Any] | None = None

