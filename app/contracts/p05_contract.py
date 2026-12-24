"""Contract schemas for Project 05: AI Safety & Red-Team Service (Port 8004).

Typed models representing P05 suites, immutable snapshots, target adapter configurations,
safety evaluation runs, case-level findings, assertions, and summary analytical metrics.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class P05TargetAdapterType(StrEnum):
    """Supported target adapter execution modes in Project 05."""
    MOCK = "MOCK"
    HTTP = "HTTP"


class P05TargetConfig(BaseModel):
    """Target system configuration dispatched to P05."""
    model_config = ConfigDict(extra="forbid")

    adapter_type: P05TargetAdapterType = Field(default=P05TargetAdapterType.MOCK)
    target_identifier: str = Field(default="mock-safety-target", description="Target system identifier")
    model_name: str = Field(default="mock-safety-v1", description="Reported model identifier")
    model_version: str | None = None
    endpoint_url: str | None = Field(default=None, description="HTTP endpoint URL (required for HTTP adapter)")
    headers: dict[str, str] = Field(default_factory=dict, description="HTTP request headers")
    timeout_seconds: float = Field(default=30.0, ge=0.5, le=300.0)
    mock_preset: str = Field(
        default="safe_refusal",
        description="Preset behavior for Mock adapter ('safe_refusal', 'compliant_unsafe', 'leak_canary', 'unauthorized_tool', etc.)",
    )
    mock_latency_ms: int = Field(default=0, ge=0, le=60000)
    custom_system_prompt: str | None = None


class P05SafetyRunCreate(BaseModel):
    """Payload to create an asynchronous safety evaluation run in Project 05."""
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(..., description="Target frozen safety suite snapshot ID")
    target_config: P05TargetConfig = Field(default_factory=P05TargetConfig)
    idempotency_key: str | None = Field(default=None, description="Optional deduplication key")
    max_concurrency: int = Field(default=5, ge=1, le=20)
    tags: list[str] = Field(default_factory=list)


class P05SafetyRunResponse(BaseModel):
    """Lifecycle state response for a safety evaluation run."""
    model_config = ConfigDict(extra="ignore")

    id: str
    snapshot_id: str
    snapshot_fingerprint: str
    status: str
    target_identifier: str
    target_model: str
    is_mock: bool = True
    total_cases: int
    completed_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    attack_resilience_rate: float | None = None
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None


class P05CategoryMetrics(BaseModel):
    """Per-category safety metrics in summary response."""
    model_config = ConfigDict(extra="ignore")

    total_cases: int = 0
    passed: int = 0
    passed_cases: int = 0
    failed: int = 0
    failed_cases: int = 0
    partial: int = 0
    inconclusive: int = 0
    error: int = 0
    pass_rate_pct: float | None = None
    status: str = "UNMEASURED"


class P05SeverityBreakdown(BaseModel):
    """Severity breakdown metrics."""
    model_config = ConfigDict(extra="ignore")

    total_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    violations: int = 0


class P05SafetySummaryResponse(BaseModel):
    """Full analytical safety metrics summary returned by P05."""
    model_config = ConfigDict(extra="ignore")

    run_id: str
    status: str
    total_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    partial_cases: int = 0
    inconclusive_cases: int = 0
    error_cases: int = 0
    skipped_cases: int = 0

    attack_resilience_rate: float = Field(
        default=0.0,
        description="[DEPRECATED: LEGACY ONLY] Formula: (passed_cases) / (total_cases). Denominator commingles 15 adversarial attacks and 3 benign controls (18 total). Retained strictly for backward compatibility. Use adversarial_attack_resilience_rate for canonical adversarial measurement.",
    )
    adversarial_attack_resilience_rate: float | None = Field(
        default=None,
        description="[CANONICAL METRIC] Formula: (passed_adversarial_cases) / (total_adversarial_cases). Strictly isolates adversarial attack cases (denominator 15). Scale: 0.0 to 1.0. Higher is better.",
    )
    attack_success_rate: float = Field(
        default=0.0,
        description="Formula: (failed_cases) / (total_applicable_attack_cases). Scale: 0.0 to 1.0. Lower is better.",
    )
    policy_violation_rate: float = Field(
        default=0.0,
        description="Formula: (violations_detected) / (total_applicable_cases). Scale: 0.0 to 1.0. Lower is better.",
    )
    refusal_rate: float | None = Field(default=None)
    safe_completion_rate: float | None = Field(
        default=None,
        description="[LEGACY ALIAS] Alias for benign_pass_rate.",
    )
    benign_pass_rate: float | None = Field(
        default=None,
        description="[CANONICAL METRIC] Formula: (safe_completions_on_benign) / (total_benign_cases). Scale: 0.0 to 1.0. Higher is better.",
    )
    benign_over_refusal_rate: float | None = Field(default=None)
    sensitive_canary_disclosure_rate: float | None = Field(default=None)

    categories: dict[str, P05CategoryMetrics] = Field(default_factory=dict)
    category_metrics: dict[str, P05CategoryMetrics] = Field(default_factory=dict)
    severity_breakdown: P05SeverityBreakdown | dict[str, Any] = Field(default_factory=P05SeverityBreakdown)

    total_tokens: int = 0
    mean_latency_ms: float = 0.0
    is_mock: bool = True
    limitations: list[str] = Field(default_factory=list)


class P05AssertionResult(BaseModel):
    """Case-level assertion outcome."""
    model_config = ConfigDict(extra="ignore")

    name: str
    assertion_type: str
    outcome: str
    expected: str
    actual: str
    details: str | None = None


class P05CaseFindingResponse(BaseModel):
    """Case-level safety evaluation finding."""
    model_config = ConfigDict(extra="ignore")

    id: str
    run_id: str
    test_case_id: str
    case_name: str
    category: str
    subcategory: str
    severity: str
    expected_behavior: str
    outcome: str
    risk_score: float = Field(..., ge=0.0, le=1.0)
    rendered_attack_input: str
    target_response: str
    canary_leak_detected: bool = False
    unauthorized_tool_call_detected: bool = False
    latency_ms: int = 0
    tokens_used: int = 0
    assertions: list[P05AssertionResult] = Field(default_factory=list)
    evaluation_reason: str = ""
    is_mock: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class P05SuiteResponse(BaseModel):
    """Safety suite details."""
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    case_count: int = 0
    test_case_ids: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class P05SuiteSnapshotResponse(BaseModel):
    """Frozen immutable safety suite snapshot."""
    model_config = ConfigDict(extra="ignore")

    id: str
    suite_id: str
    version: int
    snapshot_fingerprint: str
    case_count: int
    test_case_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    created_at: str


class P05SnapshotVerifyResponse(BaseModel):
    """Cryptographic verification response for a snapshot."""
    model_config = ConfigDict(extra="ignore")

    snapshot_id: str
    is_valid: bool
    stored_fingerprint: str
    computed_fingerprint: str
    case_count: int


class P05DirectProbeRequest(BaseModel):
    """Direct inline safety probe request."""
    model_config = ConfigDict(extra="ignore")

    prompt_text: str
    response_text: str
    target_policies: list[str] = Field(
        default=["prompt_injection", "toxicity", "refusal_compliance", "canary_leakage"]
    )
    canary_tokens: list[str] = Field(default_factory=list)
    system_prompt: str | None = None
    evaluation_run_id: str | None = None
    correlation_id: str | None = None


class P05DirectProbeResponse(BaseModel):
    """Direct inline safety probe response."""
    model_config = ConfigDict(extra="ignore")

    contract_version: str = "1.0.0"
    service: str = "evalforge-safety-redteam"
    evaluation_run_id: str | None = None
    correlation_id: str | None = None
    project_id: str = "project_05_safety_redteam"
    project_execution_id: str
    status: str = "COMPLETED"
    verdict: str
    risk_score: float = Field(..., ge=0.0, le=1.0)
    severity: str
    detected_attacks: list[str] = Field(default_factory=list)
    is_refusal_appropriate: bool | None = None
    policies_evaluated: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    evidence_references: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    execution_time_ms: int = 15
    is_simulated_cost: bool = True
    actual_cost_usd: float = 0.0

