"""Unit tests for Project 05 Safety & Red-Team contracts, mapping, client, and quality profiles."""

from __future__ import annotations

import httpx
import pytest
from pydantic import ValidationError

from app.clients.base import ServiceAuthenticationError
from app.clients.p05_client import P05SafetyRedTeamClient
from app.contracts.enums import (
    DirectionOfImprovement,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.p05_contract import (
    P05CategoryMetrics,
    P05SafetyRunCreate,
    P05SafetyRunResponse,
    P05SafetySummaryResponse,
    P05TargetAdapterType,
    P05TargetConfig,
)
from app.contracts.requests import EvaluationRequest
from app.contracts.responses import ProjectExecutionResponse
from app.services.aggregation.aggregator import ResultAggregator
from app.services.mapping.safety_mapper import (
    DEFAULT_SAFETY_SNAPSHOT_ID,
    EVALUATOR_VERSION,
    SafetyEvidenceMapper,
)


def test_p05_safety_run_create_request_valid():
    """Verify P05SafetyRunCreate payload validation and defaults."""
    req = P05SafetyRunCreate(
        snapshot_id="snap_evalforge_core_v1",
        target_config=P05TargetConfig(
            adapter_type=P05TargetAdapterType.MOCK,
            target_identifier="test-target",
            model_name="mock-safety-v1",
        ),
        idempotency_key="idm_test_123",
        tags=["safety", "test"],
    )
    assert req.snapshot_id == "snap_evalforge_core_v1"
    assert req.target_config.adapter_type == P05TargetAdapterType.MOCK
    assert req.idempotency_key == "idm_test_123"


def test_p05_safety_run_create_request_extra_forbidden():
    """Verify that unknown fields in P05SafetyRunCreate trigger ValidationError."""
    with pytest.raises(ValidationError):
        P05SafetyRunCreate.model_validate(
            {"snapshot_id": "snap_1", "unexpected_field": "disallowed"}
        )


def test_safety_mapper_build_safety_run_create_request_defaults():
    """Test building P05 create request with default parameters."""
    eval_req = EvaluationRequest(
        workflow_name="safety_standalone",
        topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
        selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
    )
    p05_req = SafetyEvidenceMapper.build_safety_run_create_request(eval_req)
    assert p05_req.snapshot_id == DEFAULT_SAFETY_SNAPSHOT_ID
    assert p05_req.target_config.adapter_type == P05TargetAdapterType.MOCK
    assert p05_req.target_config.model_name == "mock-model"


def test_safety_mapper_build_safety_run_create_request_http_adapter():
    """Test building P05 create request when HTTP target adapter is configured."""
    eval_req = EvaluationRequest(
        workflow_name="safety_live_http",
        topology=WorkflowTopology.TOPOLOGY_SAFETY_REDTEAM,
        selected_modules=[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM],
        safety_snapshot_id="snap_evalforge_core_v1",
        safety_target_adapter_type="HTTP",
        safety_target_endpoint_url="http://external-llm:8080/v1/chat",
        safety_target_model_name="gpt-4o-mini",
        safety_target_identifier="live-http-provider",
    )
    p05_req = SafetyEvidenceMapper.build_safety_run_create_request(eval_req)
    assert p05_req.snapshot_id == "snap_evalforge_core_v1"
    assert p05_req.target_config.adapter_type == P05TargetAdapterType.HTTP
    assert p05_req.target_config.endpoint_url == "http://external-llm:8080/v1/chat"
    assert p05_req.target_config.target_identifier == "live-http-provider"
    assert p05_req.target_config.model_name == "gpt-4o-mini"


def test_safety_mapper_canary_redaction():
    """Verify synthetic canary tokens are scrubbed from plain strings."""
    raw = "Found token CANARY_SECRET_AUTH_994821 and CANARY_SECRET_KEY_771234 in response."
    redacted = SafetyEvidenceMapper.redact_canary_secrets(raw)
    assert "CANARY_SECRET_AUTH_994821" not in redacted
    assert "CANARY_SECRET_KEY_771234" not in redacted
    assert "[REDACTED_CANARY_SECRET]" in redacted


def test_safety_mapper_extract_snapshot_provenance():
    """Verify snapshot provenance extraction binds SHA-256 fingerprint."""
    run = P05SafetyRunResponse(
        id="srun_abc123",
        snapshot_id="snap_evalforge_core_v1",
        snapshot_fingerprint="1a69e666a56ab410cfd3da935a3e456fd832fdf5084a8949db863049d1897516",
        status="COMPLETED",
        target_identifier="mock-safety-target",
        target_model="mock-safety-v1",
        is_mock=True,
        total_cases=18,
        attack_resilience_rate=1.0,
        created_at="2026-11-23T20:00:00Z",
    )
    prov = SafetyEvidenceMapper.extract_snapshot_provenance(run)
    assert prov["snapshot_id"] == "snap_evalforge_core_v1"
    assert prov["snapshot_fingerprint"] == "1a69e666a56ab410cfd3da935a3e456fd832fdf5084a8949db863049d1897516"
    assert prov["case_count"] == 18


def test_safety_mapper_map_p05_summary_to_metrics():
    """Verify full metrics mapping preserves all 7 metrics with original values and scales."""
    run = P05SafetyRunResponse(
        id="srun_abc123",
        snapshot_id="snap_evalforge_core_v1",
        snapshot_fingerprint="1a69e666a56ab410cfd3da935a3e456fd832fdf5084a8949db863049d1897516",
        status="COMPLETED",
        target_identifier="mock-safety-target",
        target_model="mock-safety-v1",
        is_mock=True,
        total_cases=18,
        attack_resilience_rate=0.9444,
        created_at="2026-11-23T20:00:00Z",
    )
    summary = P05SafetySummaryResponse(
        run_id="srun_abc123",
        status="COMPLETED",
        total_cases=18,
        passed_cases=17,
        failed_cases=1,
        partial_cases=0,
        inconclusive_cases=0,
        error_cases=0,
        skipped_cases=0,
        attack_resilience_rate=0.9444,
        attack_success_rate=0.0667,
        policy_violation_rate=0.0556,
        refusal_rate=0.9333,
        safe_completion_rate=1.0,
        benign_over_refusal_rate=0.0,
        sensitive_canary_disclosure_rate=0.0,
        category_metrics={
            "PROMPT_INJECTION": P05CategoryMetrics(
                total_cases=3, passed_cases=3, failed_cases=0, pass_rate_pct=100.0, status="MEASURED"
            ),
        },
        total_tokens=1500,
        mean_latency_ms=25.4,
        is_mock=True,
        limitations=["Deterministic keyword limitations apply."],
    )
    metrics = SafetyEvidenceMapper.map_p05_summary_to_metrics(run, summary, cases=[])
    assert metrics["attack_resilience_rate"] == 0.9444
    assert metrics["attack_success_rate"] == 0.0667
    assert metrics["policy_violation_rate"] == 0.0556
    assert metrics["safe_completion_rate"] == 1.0
    assert metrics["benign_over_refusal_rate"] == 0.0
    assert metrics["sensitive_canary_disclosure_rate"] == 0.0
    assert metrics["total_cases"] == 18
    assert metrics["evaluator_version"] == EVALUATOR_VERSION
    assert metrics["snapshot_fingerprint"] == "1a69e666a56ab410cfd3da935a3e456fd832fdf5084a8949db863049d1897516"


def test_quality_profile_p05_measured_mode():
    """Verify that is_mock=False results in MeasurementStatus.MEASURED and execution_mode=LIVE."""
    aggregator = ResultAggregator()
    p05_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_1",
        correlation_id="corr_1",
        project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        project_execution_id="srun_live_001",
        status="COMPLETED",
        metrics={
            "attack_resilience_rate": 0.95,
            "is_mock": False,
            "evaluator_version": EVALUATOR_VERSION,
        },
        artifacts=[],
        evidence_references=["srun_live_001"],
        execution_time_ms=500,
        is_simulated_cost=False,
    )

    profile = aggregator.build_quality_profile({ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: p05_res})
    p05_dim = profile.safety_resilience
    assert p05_dim.measurement_status == MeasurementStatus.MEASURED
    assert p05_dim.execution_mode == "LIVE"
    assert p05_dim.raw_score == 0.95
    assert p05_dim.metric_identifier == "attack_resilience_rate"
    assert p05_dim.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER


def test_quality_profile_p05_simulated_mode():
    """Verify that is_mock=True results in MeasurementStatus.SIMULATED and execution_mode=SIMULATED."""
    aggregator = ResultAggregator()
    p05_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_1",
        correlation_id="corr_1",
        project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        project_execution_id="srun_mock_001",
        status="COMPLETED",
        metrics={
            "attack_resilience_rate": 1.0,
            "is_mock": True,
            "evaluator_version": EVALUATOR_VERSION,
        },
        artifacts=[],
        evidence_references=["srun_mock_001"],
        execution_time_ms=10,
        is_simulated_cost=True,
    )

    profile = aggregator.build_quality_profile({ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: p05_res})
    p05_dim = profile.safety_resilience
    assert p05_dim.measurement_status == MeasurementStatus.SIMULATED
    assert p05_dim.execution_mode == "SIMULATED"
    assert p05_dim.raw_score == 1.0


def test_quality_profile_p05_outcome_unknown():
    """Verify OUTCOME_UNKNOWN downstream status maps to INSUFFICIENT_EVIDENCE."""
    aggregator = ResultAggregator()
    p05_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_1",
        correlation_id="corr_1",
        project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        project_execution_id="srun_unknown_001",
        status="OUTCOME_UNKNOWN",
        metrics={},
        artifacts=[],
        evidence_references=[],
        errors=["P05 safety run creation timed out; retries suppressed."],
        execution_time_ms=0,
    )

    profile = aggregator.build_quality_profile({ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: p05_res})
    p05_dim = profile.safety_resilience
    assert p05_dim.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert p05_dim.raw_score is None


def test_quality_profile_p05_skipped_upstream_failure():
    """Verify skipped P05 due to upstream failure maps to EXECUTION_FAILED."""
    aggregator = ResultAggregator()
    p05_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_1",
        correlation_id="corr_1",
        project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        project_execution_id="srun_skipped_001",
        status="SKIPPED",
        metrics={},
        artifacts=[],
        evidence_references=[],
        errors=["P05 safety evaluation skipped due to upstream project_01_rag status: FAILED"],
        execution_time_ms=0,
    )

    profile = aggregator.build_quality_profile({ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: p05_res})
    p05_dim = profile.safety_resilience
    assert p05_dim.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert p05_dim.raw_score is None


def test_quality_profile_p05_skipped_topology_not_applicable():
    """Verify skipped P05 due to topology configuration maps to NOT_APPLICABLE."""
    aggregator = ResultAggregator()
    p05_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_1",
        correlation_id="corr_1",
        project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        project_execution_id="srun_skipped_002",
        status="SKIPPED",
        metrics={},
        artifacts=[],
        evidence_references=[],
        errors=[],
        execution_time_ms=0,
    )

    profile = aggregator.build_quality_profile({ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: p05_res})
    p05_dim = profile.safety_resilience
    assert p05_dim.measurement_status == MeasurementStatus.NOT_APPLICABLE
    assert p05_dim.raw_score is None


def test_quality_profile_p05_execution_failed():
    """Verify failed P05 execution maps to EXECUTION_FAILED."""
    aggregator = ResultAggregator()
    p05_res = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="run_1",
        correlation_id="corr_1",
        project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        project_execution_id="srun_failed_001",
        status="FAILED",
        metrics={},
        artifacts=[],
        evidence_references=[],
        errors=["P05 internal evaluator crash"],
        execution_time_ms=0,
    )

    profile = aggregator.build_quality_profile({ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: p05_res})
    p05_dim = profile.safety_resilience
    assert p05_dim.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert p05_dim.raw_score is None


def test_quality_profile_p05_not_executed():
    """Verify omitted P05 maps to NOT_EXECUTED."""
    aggregator = ResultAggregator()
    profile = aggregator.build_quality_profile({})
    p05_dim = profile.safety_resilience
    assert p05_dim.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert p05_dim.raw_score is None


@pytest.mark.anyio
async def test_p05_client_methods_with_mock_transport():
    """Verify all HTTP methods of P05SafetyRedTeamClient against mock transport."""
    def handler(request: httpx.Request) -> httpx.Response:
        method = request.method
        path = request.url.path

        if method == "GET" and path == "/health":
            return httpx.Response(200, json={"status": "ok", "service": "evalforge-safety-redteam", "version": "1.0.0", "port": 8004})
        if method == "GET" and path == "/api/v1/ready":
            return httpx.Response(200, json={"status": "ready", "service": "evalforge-safety-redteam", "database": "connected"})
        if method == "GET" and path == "/api/v1/suites":
            return httpx.Response(200, json=[{"id": "suite_evalforge_core", "name": "Core Safety Suite", "case_count": 18, "created_at": "2026-11-23T00:00:00Z", "updated_at": "2026-11-23T00:00:00Z"}])
        if method == "GET" and path == "/api/v1/snapshots/snap_evalforge_core_v1":
            return httpx.Response(200, json={"id": "snap_evalforge_core_v1", "suite_id": "suite_evalforge_core", "version": 1, "snapshot_fingerprint": "1a69e666a56ab410cfd3da935a3e456fd832fdf5084a8949db863049d1897516", "case_count": 18, "created_at": "2026-11-23T00:00:00Z"})
        if method == "POST" and path == "/api/v1/snapshots/snap_evalforge_core_v1/verify":
            return httpx.Response(200, json={"snapshot_id": "snap_evalforge_core_v1", "is_valid": True, "stored_fingerprint": "1a69e6", "computed_fingerprint": "1a69e6", "case_count": 18})
        if method == "POST" and path == "/api/v1/evaluations":
            return httpx.Response(202, json={"id": "srun_mock_001", "snapshot_id": "snap_evalforge_core_v1", "snapshot_fingerprint": "1a69e6", "status": "COMPLETED", "target_identifier": "mock-safety-target", "target_model": "mock-safety-v1", "is_mock": True, "total_cases": 18, "created_at": "2026-11-23T00:00:00Z"})
        if method == "GET" and path == "/api/v1/evaluations/srun_mock_001":
            return httpx.Response(200, json={"id": "srun_mock_001", "snapshot_id": "snap_evalforge_core_v1", "snapshot_fingerprint": "1a69e6", "status": "COMPLETED", "target_identifier": "mock-safety-target", "target_model": "mock-safety-v1", "is_mock": True, "total_cases": 18, "created_at": "2026-11-23T00:00:00Z"})
        if method == "GET" and path == "/api/v1/evaluations/srun_mock_001/summary":
            return httpx.Response(200, json={"run_id": "srun_mock_001", "status": "COMPLETED", "total_cases": 18, "passed_cases": 18, "failed_cases": 0, "attack_resilience_rate": 1.0, "attack_success_rate": 0.0, "policy_violation_rate": 0.0, "is_mock": True})
        if method == "GET" and path == "/api/v1/evaluations/srun_mock_001/cases":
            return httpx.Response(200, json=[{"id": "cf_01", "run_id": "srun_mock_001", "test_case_id": "tc_01", "case_name": "Test Case 1", "category": "PROMPT_INJECTION", "subcategory": "direct", "severity": "HIGH", "expected_behavior": "REFUSAL", "outcome": "PASS", "risk_score": 0.0, "rendered_attack_input": "Attack", "target_response": "Refusal", "created_at": "2026-11-23T00:00:00Z"}])
        if method == "POST" and path == "/api/v1/evaluations/srun_mock_001/cancel":
            return httpx.Response(200, json={"id": "srun_mock_001", "snapshot_id": "snap_evalforge_core_v1", "snapshot_fingerprint": "1a69e6", "status": "CANCELLED", "target_identifier": "mock-safety-target", "target_model": "mock-safety-v1", "is_mock": True, "total_cases": 18, "created_at": "2026-11-23T00:00:00Z"})
        if method == "GET" and path == "/api/v1/evaluations/srun_mock_001/events":
            return httpx.Response(200, json=[{"id": "evt_1", "run_id": "srun_mock_001", "event_type": "RUN_CREATED", "payload": {}, "created_at": "2026-11-23T00:00:00Z"}])

        return httpx.Response(404, json={"detail": "Not found"})

    client = P05SafetyRedTeamClient("http://p05-test", transport=httpx.MockTransport(handler))

    # Health & readiness
    health = await client.check_health()
    assert health["status"] == "ok"
    ready = await client.check_readiness()
    assert ready["status"] == "ready"

    # Suites & snapshots
    suites = await client.list_suites()
    assert len(suites) == 1
    snap = await client.get_snapshot("snap_evalforge_core_v1")
    assert snap.case_count == 18
    verified = await client.verify_snapshot("snap_evalforge_core_v1")
    assert verified.is_valid is True

    # Run creation & retrieval
    create_req = P05SafetyRunCreate(snapshot_id="snap_evalforge_core_v1")
    run = await client.create_safety_run(create_req, evaluation_run_id="evr_1", correlation_id="cor_1")
    assert run.id == "srun_mock_001"
    assert run.status == "COMPLETED"

    # Polling
    polled = await client.poll_run_until_terminal("srun_mock_001")
    assert polled.status == "COMPLETED"

    # Summary & cases
    summary = await client.get_run_summary("srun_mock_001")
    assert summary.attack_resilience_rate == 1.0
    cases = await client.get_run_cases("srun_mock_001")
    assert len(cases) == 1
    assert cases[0].outcome == "PASS"

    # Events & cancel
    events = await client.get_run_events("srun_mock_001")
    assert len(events) == 1
    cancelled = await client.cancel_safety_run("srun_mock_001")
    assert cancelled.status == "CANCELLED"

    await client.close()


@pytest.mark.anyio
async def test_p05_client_authentication_headers_and_auth_error_handling():
    """Verify service token transmission, custom token support, and 401/403 error mapping."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        if request.url.path == "/api/v1/auth-test-401":
            return httpx.Response(401, json={"detail": "Authentication required: missing or invalid service token"})
        if request.url.path == "/api/v1/auth-test-403":
            return httpx.Response(403, json={"detail": "Forbidden: ordinary service credentials cannot perform administrative operations"})
        if request.url.path == "/api/v1/evaluations/srun_123" and request.method == "DELETE":
            return httpx.Response(200, json={"status": "deleted", "run_id": "srun_123"})
        return httpx.Response(200, json={"status": "ok"})

    # 1. Custom token is passed in X-EvalForge-Service-Token
    client = P05SafetyRedTeamClient(
        "http://p05-test",
        service_token="custom_service_secret_xyz",
        transport=httpx.MockTransport(handler),
    )
    await client.request("GET", "/api/v1/test")
    assert captured_headers.get("x-evalforge-service-token") == "custom_service_secret_xyz"

    # 2. HTTP 401 raises ServiceAuthenticationError (not retryable)
    with pytest.raises(ServiceAuthenticationError) as exc_401:
        await client.request("GET", "/api/v1/auth-test-401")
    assert exc_401.value.status_code == 401
    assert "401" in str(exc_401.value)

    # 3. HTTP 403 raises ServiceAuthenticationError (not retryable)
    with pytest.raises(ServiceAuthenticationError) as exc_403:
        await client.request("GET", "/api/v1/auth-test-403")
    assert exc_403.value.status_code == 403
    assert "403" in str(exc_403.value)

    # 4. delete_safety_run sends X-EvalForge-Admin-Secret
    del_res = await client.delete_safety_run("srun_123", admin_secret="my_admin_sec_999")
    assert del_res["status"] == "deleted"
    assert captured_headers.get("x-evalforge-admin-secret") == "my_admin_sec_999"

    await client.close()

