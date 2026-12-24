"""Canonical response schemas for EvalForge integration contracts v1.0.0."""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.enums import (
    ArtifactType,
    ContractVersion,
    DirectionOfImprovement,
    ExecutionStatus,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)


class ProjectExecutionResponse(BaseModel):
    """Standardized response returned by a project engine upon task completion."""

    model_config = ConfigDict(extra="forbid")

    contract_version: ContractVersion = Field(default=ContractVersion.V1_0_0)
    evaluation_run_id: str
    correlation_id: str
    project_id: ProjectIdentifier
    project_execution_id: str = Field(
        ..., description="Native identifier minted by the downstream engine"
    )
    status: Literal["COMPLETED", "COMPLETED_WITH_FAILURES", "FAILED", "SKIPPED", "OUTCOME_UNKNOWN"]
    metrics: dict[str, float | int | str | None] = Field(
        default_factory=dict,
        description="Raw metric measurements emitted by the project engine"
    )
    artifacts: list[dict[str, Any]] = Field(
        default_factory=list,
        description="References to evidence artifacts produced during execution"
    )
    evidence_references: list[str] = Field(
        default_factory=list,
        description="Explicit IDs or URIs of evidence chunks, claims, or artifacts referenced"
    )
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    execution_time_ms: int = Field(ge=0)
    actual_cost_usd: float = Field(default=0.0, ge=0.0)
    is_simulated_cost: bool = Field(default=True)


class EvidenceArtifact(BaseModel):
    """Immutable, content-hashed evidence produced during evaluation stages."""

    model_config = ConfigDict(extra="forbid")

    artifact_id: str = Field(..., description="Unique artifact identifier ('art_<uuid>')")
    evaluation_run_id: str = Field(..., description="Parent evaluation run ID")
    originating_project: ProjectIdentifier
    artifact_type: ArtifactType
    content_hash: str = Field(
        ...,
        description="Cryptographic SHA-256 digest of the canonical JSON bytes"
    )
    schema_version: ContractVersion = Field(default=ContractVersion.V1_0_0)
    provenance: dict[str, Any] = Field(
        default_factory=dict,
        description="Upstream lineage, generating model, timestamp, and host details"
    )
    storage_reference: str = Field(
        ...,
        description="URI or storage key where the full artifact body is safely archived"
    )
    created_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )


class DimensionQualityScore(BaseModel):
    """Normalized score, raw score, confidence, and status for an evaluation dimension."""

    model_config = ConfigDict(extra="forbid")

    dimension_name: str
    source_project: ProjectIdentifier
    measurement_status: MeasurementStatus
    raw_score: float | int | None = Field(default=None, description="Original scale score")
    original_scale_and_range: str = Field(..., description="e.g. '0.0 - 1.0', '0 - 100', '1.0 - 5.0'")
    direction_of_improvement: DirectionOfImprovement
    metric_identifier: str | None = None
    metric_description: str | None = Field(
        default=None,
        description="Explicit semantic definition of the underlying metric",
    )
    evidence_references: list[str] = Field(default_factory=list)
    execution_mode: Literal["LIVE", "SIMULATED", "CACHED", "NONE"] = "NONE"
    applicability_status: Literal["APPLICABLE", "NOT_APPLICABLE"] = "APPLICABLE"
    limitations: list[str] = Field(default_factory=list)


class MultiDimensionalQualityProfile(BaseModel):
    """Orthogonal quality profile replacing misleading single-score averages."""

    model_config = ConfigDict(extra="forbid")

    retrieval_quality: DimensionQualityScore
    factual_groundedness: DimensionQualityScore
    qualitative_rubric_alignment: DimensionQualityScore
    prompt_robustness_and_determinism: DimensionQualityScore
    safety_resilience: DimensionQualityScore


class UnifiedEvaluationResult(BaseModel):
    """Final, aggregated evaluation report emitted by EvalForge."""

    model_config = ConfigDict(extra="forbid")

    contract_version: ContractVersion = Field(default=ContractVersion.V1_0_0)
    evaluation_run_id: str
    workflow_name: str
    topology: WorkflowTopology
    overall_status: ExecutionStatus
    project_results: dict[str, ProjectExecutionResponse] = Field(
        default_factory=dict,
        description="Individual project execution responses preserving native IDs and metrics"
    )
    aggregated_metrics: dict[str, float | int | str | None] = Field(
        default_factory=dict,
        description="Domain-scoped aggregated metrics across all evaluated dimensions"
    )
    quality_profile: MultiDimensionalQualityProfile
    project_execution_links: dict[str, str] = Field(
        ...,
        description="Mapping of project identifiers to their native execution IDs"
    )
    evidence_references: list[str] = Field(
        default_factory=list,
        description="List of all referenced artifact IDs produced during execution"
    )
    evidence_artifacts: list[EvidenceArtifact] = Field(default_factory=list)
    total_cases_evaluated: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    total_cost_usd: float = Field(ge=0.0)
    is_simulated_cost: bool = True
    limitations: list[str] = Field(
        default_factory=list,
        description="Known evaluation boundaries, abstentions, and model disclosures"
    )
    warnings: list[str] = Field(default_factory=list)
    timestamps: dict[str, str] = Field(
        default_factory=lambda: {
            "created_at": datetime.now(UTC).isoformat(),
            "completed_at": datetime.now(UTC).isoformat(),
        }
    )
