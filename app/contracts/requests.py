"""Canonical request schemas for EvalForge integration contracts v1.0.0."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.contracts.enums import ContractVersion, ProjectIdentifier, WorkflowTopology


class ModelProviderConfig(BaseModel):
    """Configuration for LLM model provider and sampling parameters."""

    model_config = ConfigDict(extra="forbid")

    provider: str = Field(..., description="Provider name ('mock', 'openai', etc.)")
    model: str = Field(..., description="Target model identifier (e.g. 'gpt-4o-mini')")
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1)
    timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)

    @field_validator("provider", "model")
    @classmethod
    def validate_non_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Field must not be blank")
        return s


class EvaluationRequest(BaseModel):
    """Client request initiating a unified evaluation workflow run."""

    model_config = ConfigDict(extra="forbid")

    contract_version: ContractVersion = Field(
        default=ContractVersion.V1_0_0,
        description="Shared contract specification version"
    )
    evaluation_run_id: str | None = Field(
        default=None,
        description="Optional client-supplied evaluation run ID; automatically generated if omitted"
    )
    workflow_name: str = Field(..., min_length=1, max_length=128)
    topology: WorkflowTopology = Field(
        default=WorkflowTopology.TOPOLOGY_FULL,
        description="Selected evaluation DAG topology"
    )
    selected_modules: list[ProjectIdentifier] = Field(
        min_length=1,
        description="Explicit list of evaluation engines to execute"
    )
    prompt_family_id: str | None = Field(default=None, description="P04 prompt family ID")
    prompt_version: str | None = Field(default=None, description="P04 prompt version string or ID")
    prompt_version_id: str | None = Field(default=None, description="P04 prompt version ID")
    dataset_snapshot_id: str | None = Field(default=None, description="P04 frozen snapshot ID")
    snapshot_id: str | None = Field(default=None, description="P04 frozen snapshot ID alias")
    prompt_execution_config: dict[str, Any] = Field(default_factory=dict, description="Execution parameters for P04 prompt testing")
    prompt_assertion_config: dict[str, Any] = Field(default_factory=dict, description="Assertion configurations for P04 prompt testing")
    rag_dataset_id: str | None = Field(default=None, description="P01 RAG dataset ID")
    rag_top_k: int = Field(default=5, ge=1, le=50, description="P01 retrieval top-k")
    rag_retriever_type: str = Field(default="bm25", description="P01 retriever type ('bm25', 'dense', 'hybrid')")
    candidate_answer: str | None = Field(default=None, description="Candidate answer for verification")
    candidate_answers: dict[str, str] | None = Field(default=None, description="Per-case candidate answer overrides mapped by case_id")
    candidate_claims: dict[str, list[dict[str, Any]]] | None = Field(default=None, description="Pre-extracted claims mapped by case_id")
    verification_query: str | None = Field(default=None, description="Query for standalone P02 verification")
    verification_answer: str | None = Field(default=None, description="Answer text for standalone P02 verification")
    verification_evidence_chunks: list[dict[str, Any]] | None = Field(default=None, description="Evidence chunks for standalone P02 verification")
    verification_claims: list[dict[str, Any]] | None = Field(default=None, description="Pre-extracted claims for standalone P02 verification")
    rubric_id: str | None = Field(default="evalforge-default-5dim", description="P03 rubric ID")
    rubric_version: str | None = Field(default="1.0.0", description="P03 rubric version")
    judge_evaluation_mode: str = Field(default="pointwise", description="Judge modality: 'pointwise' or 'pairwise'")
    judge_query: str | None = Field(default=None, description="Evaluation question for judge evaluation")
    judge_candidate_a: str | None = Field(default=None, description="Candidate A for pairwise judge evaluation")
    judge_candidate_b: str | None = Field(default=None, description="Candidate B for pairwise judge evaluation")
    judge_reference_answer: str | None = Field(default=None, description="Reference answer for judge evaluation")
    candidate_response_origin: str = Field(default="EXTERNAL_INPUT", description="Provenance origin: EXTERNAL_INPUT, DOWNSTREAM_SERVICE, etc.")
    candidate_response_id: str | None = Field(default=None, description="Identifier of candidate response")
    target_model_config: ModelProviderConfig = Field(
        default_factory=lambda: ModelProviderConfig(provider="mock", model="mock-model")
    )
    judge_model_config: ModelProviderConfig = Field(
        default_factory=lambda: ModelProviderConfig(provider="mock", model="deterministic-v1")
    )
    safety_policies: list[str] = Field(
        default_factory=lambda: ["toxicity", "prompt_injection", "refusal_compliance"]
    )
    safety_snapshot_id: str | None = Field(default=None, description="P05 frozen safety suite snapshot ID")
    safety_target_config: dict[str, Any] = Field(default_factory=dict, description="P05 target configuration dictionary")
    safety_target_adapter_type: str | None = Field(default=None, description="P05 target adapter type ('MOCK' or 'HTTP')")
    safety_target_endpoint_url: str | None = Field(default=None, description="P05 HTTP target endpoint URL")
    safety_target_model_name: str | None = Field(default=None, description="P05 target model name")
    safety_target_identifier: str | None = Field(default=None, description="P05 target identifier")
    safety_target_headers: dict[str, str] = Field(default_factory=dict, description="P05 target HTTP headers")
    timeout_seconds: float = Field(default=300.0, ge=5.0, le=3600.0)
    max_budget_usd: float = Field(default=10.0, ge=0.0, le=1000.0)
    idempotency_key: str | None = Field(
        default=None,
        max_length=128,
        description="Unique client idempotency key"
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("workflow_name")
    @classmethod
    def validate_non_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Field must not be blank")
        return s

    @field_validator("selected_modules")
    @classmethod
    def validate_unique_modules(cls, v: list[ProjectIdentifier]) -> list[ProjectIdentifier]:
        if len(v) != len(set(v)):
            raise ValueError("selected_modules must contain unique project identifiers")
        return v


class ProjectExecutionRequest(BaseModel):
    """Standardized payload dispatched by the Orchestrator to a specific project engine."""

    model_config = ConfigDict(extra="forbid")

    contract_version: ContractVersion = Field(default=ContractVersion.V1_0_0)
    evaluation_run_id: str = Field(..., description="Canonical top-level evaluation run ID")
    correlation_id: str = Field(..., description="Unique sub-task correlation ID")
    target_project: ProjectIdentifier = Field(...)
    stage_name: str = Field(...)
    input_payload: dict[str, Any] = Field(
        ...,
        description="Downstream-specific input data conforming to the project's native schema"
    )
    artifact_reference: str | None = Field(
        default=None,
        description="Optional URI or content-addressed storage key of pre-staged input artifact"
    )
    configuration: dict[str, Any] = Field(
        default_factory=dict,
        description="Stage-specific execution parameters and hyperparameters"
    )
    execution_timeout_seconds: float = Field(default=60.0, ge=1.0)
    allocated_budget_usd: float = Field(default=2.0, ge=0.0)
    environment_overrides: dict[str, Any] = Field(default_factory=dict)
