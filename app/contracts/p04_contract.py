"""Canonical Pydantic models for Project 04 Prompt Testing integration contracts v1.0.0."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class P04ExecutionCreateRequest(BaseModel):
    """Payload to create and verify a new ExecutionRun in Project 04."""

    model_config = ConfigDict(extra="forbid")

    prompt_version_id: str = Field(..., description="Target immutable prompt version ID (must be PUBLISHED)")
    snapshot_id: str = Field(..., description="Target frozen test suite snapshot ID")
    provider: str = Field(..., description="Provider identifier (e.g. 'mock', 'openai', 'anthropic')")
    model: str = Field(default="", description="Model identifier (e.g. 'mock-model', 'gpt-4o-mini')")
    execution_config: dict[str, Any] = Field(default_factory=dict, description="Execution parameters (temperature, seed, etc.)")
    assertion_config: dict[str, Any] = Field(default_factory=dict, description="Assertion configurations")
    max_budget_usd: float | Decimal | None = Field(default=None, ge=0, description="Optional maximum financial budget cap in USD")
    parent_execution_id: str | None = Field(default=None, description="Optional parent execution ID for lineage tracking")
    idempotency_key: str | None = Field(default=None, description="Client-supplied idempotency key for deduplication")
    auto_start: bool | None = Field(default=True, description="Whether to immediately schedule execution in background")


class P04ExecutionRunResponse(BaseModel):
    """Execution run entity representation returned by Project 04."""

    model_config = ConfigDict(extra="ignore", from_attributes=True)

    id: str
    parent_execution_id: str | None = None
    prompt_family_id: str
    prompt_version_id: str
    prompt_fingerprint: str
    prompt_fingerprint_version: str = "PROMPT_V1"
    suite_id: str
    snapshot_id: str
    dataset_fingerprint: str
    dataset_fingerprint_version: str = "DATASET_V1"
    execution_fingerprint: str
    provider: str
    model: str
    execution_config: dict[str, Any] = Field(default_factory=dict)
    assertion_config: dict[str, Any] = Field(default_factory=dict)
    status: str
    max_budget_usd: Decimal | float | None = None
    reserved_budget_usd: Decimal | float = Decimal("0.000000")
    actual_cost_usd: Decimal | float = Decimal("0.000000")
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    cancellation_requested_at: datetime | None = None
    failure_code: str | None = None
    failure_summary: str | None = None
    idempotency_key: str | None = None


class P04CaseMetrics(BaseModel):
    """Aggregate case execution metrics from Project 04."""

    model_config = ConfigDict(extra="ignore")

    total_cases: int = 0
    passed: int = 0
    failed: int = 0
    errored: int = 0
    cancelled: int = 0
    pass_rate_pct: float = 0.0


class P04TokenMetrics(BaseModel):
    """Aggregate token consumption and monetary expenditure from Project 04."""

    model_config = ConfigDict(extra="ignore")

    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: Decimal | float = Decimal("0.000000")
    actual_cost_usd: Decimal | float = Decimal("0.000000")


class P04LatencyMetrics(BaseModel):
    """Execution latency percentiles in milliseconds from Project 04."""

    model_config = ConfigDict(extra="ignore")

    min_ms: int = 0
    p50_ms: int = 0
    p90_ms: int = 0
    p95_ms: int = 0
    p99_ms: int = 0
    max_ms: int = 0
    mean_ms: float = 0.0


class P04AssertionMetrics(BaseModel):
    """Aggregate assertion verification statistics from Project 04."""

    model_config = ConfigDict(extra="ignore")

    total_assertions_evaluated: int = 0
    passed: int = 0
    failed: int = 0
    errored: int = 0
    failure_breakdown_by_evaluator: dict[str, int] = Field(default_factory=dict)


class P04ProviderAttemptMetrics(BaseModel):
    """Audit metrics for provider invocations and retries from Project 04."""

    model_config = ConfigDict(extra="ignore")

    total_attempts: int = 0
    initial_attempts: int = 0
    retried_attempts: int = 0
    rate_limits_encountered: int = 0
    ambiguous_timeouts_encountered: int = 0


class P04ExecutionSummaryResponse(BaseModel):
    """Comprehensive analytical summary for an execution run in Project 04."""

    model_config = ConfigDict(extra="ignore")

    execution_id: str
    status: str
    duration_seconds: float = 0.0
    case_metrics: P04CaseMetrics = Field(default_factory=P04CaseMetrics)
    token_metrics: P04TokenMetrics = Field(default_factory=P04TokenMetrics)
    latency_metrics: P04LatencyMetrics = Field(default_factory=P04LatencyMetrics)
    assertion_metrics: P04AssertionMetrics = Field(default_factory=P04AssertionMetrics)
    provider_attempt_metrics: P04ProviderAttemptMetrics = Field(default_factory=P04ProviderAttemptMetrics)
    estimated_cost_usd: Decimal | float = Decimal("0.000000")
    actual_cost_usd: Decimal | float = Decimal("0.000000")
    reserved_budget_usd: Decimal | float = Decimal("0.000000")
    is_simulated_cost: bool = True
    pricing_snapshot: dict[str, Any] | None = None


class P04CaseResultResponse(BaseModel):
    """Individual case result entity representation returned by Project 04."""

    model_config = ConfigDict(extra="ignore")

    id: str
    execution_run_id: str
    test_case_source_id: str
    case_order: int
    rendered_prompt: Any = Field(default_factory=list)
    status: str
    response_content: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    estimated_cost_usd: Decimal | float = Decimal("0.000000")
    actual_cost_usd: Decimal | float = Decimal("0.000000")
    failure_code: str | None = None
    failure_summary: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class P04AssertionResultResponse(BaseModel):
    """Individual assertion outcome representation returned by Project 04."""

    model_config = ConfigDict(extra="ignore")

    id: str
    execution_case_result_id: str
    assertion_type: str
    assertion_specification: dict[str, Any] = Field(default_factory=dict)
    status: str
    expected_value: Any | None = None
    actual_value: Any | None = None
    failure_message: str | None = None
    execution_duration_ms: int = 0
    created_at: datetime | None = None


class P04ProviderAttemptResponse(BaseModel):
    """Individual provider network attempt representation returned by Project 04."""

    model_config = ConfigDict(extra="ignore")

    id: str
    execution_case_result_id: str
    attempt_number: int
    provider: str
    model: str
    status: str
    error_category: str | None = None
    retryable: bool = False
    ambiguous_outcome: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    estimated_cost_usd: Decimal | float = Decimal("0.000000")
    actual_cost_usd: Decimal | float = Decimal("0.000000")


class P04PromptVersionResponse(BaseModel):
    """Prompt version metadata returned by Project 04."""

    model_config = ConfigDict(extra="ignore")

    id: str
    prompt_family_id: str
    version_number: str
    status: str
    prompt_fingerprint: str
    messages: list[dict[str, Any]] = Field(default_factory=list)
    variable_definitions: list[dict[str, Any]] = Field(default_factory=list)
    change_summary: str | None = None
    created_at: datetime | None = None
    published_at: datetime | None = None


class P04SuiteSnapshotResponse(BaseModel):
    """Test suite snapshot metadata returned by Project 04."""

    model_config = ConfigDict(extra="ignore")

    id: str
    suite_id: str
    snapshot_version: int
    snapshot_fingerprint: str
    case_count: int
    snapshot_content: dict[str, Any] = Field(default_factory=dict)
    provenance_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None

