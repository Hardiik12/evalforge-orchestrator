"""Unit tests for Project 04 contracts, mappings, provenance extraction, and quality profile aggregation."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.contracts.enums import (
    DirectionOfImprovement,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.p04_contract import (
    P04AssertionMetrics,
    P04CaseMetrics,
    P04ExecutionCreateRequest,
    P04ExecutionRunResponse,
    P04ExecutionSummaryResponse,
    P04LatencyMetrics,
    P04TokenMetrics,
)
from app.contracts.requests import EvaluationRequest, ModelProviderConfig
from app.contracts.responses import ProjectExecutionResponse
from app.services.aggregation.aggregator import ResultAggregator
from app.services.mapping.prompt_mapper import PromptTestingMapper


def test_p04_execution_create_request_valid():
    """Verify valid P04 execution creation payload schema."""
    req = P04ExecutionCreateRequest(
        prompt_version_id="ver_abc123",
        snapshot_id="snp_xyz789",
        provider="mock",
        model="mock-llm-v1",
        execution_config={"temperature": 0.0, "max_tokens": 128},
        assertion_config={"strict": True},
        max_budget_usd=Decimal("5.00"),
        idempotency_key="idemp_run_1",
        auto_start=True,
    )
    assert req.prompt_version_id == "ver_abc123"
    assert req.snapshot_id == "snp_xyz789"
    assert req.provider == "mock"
    assert req.auto_start is True


def test_p04_execution_create_request_extra_forbidden():
    """Ensure unexpected fields are rejected by strict validation."""
    with pytest.raises(ValidationError):
        P04ExecutionCreateRequest(
            prompt_version_id="ver_abc123",
            snapshot_id="snp_xyz789",
            provider="mock",
            extra_field="disallowed",
        )


def test_prompt_mapper_build_execution_create_request():
    """Test mapping an EvaluationRequest into a validated P04ExecutionCreateRequest."""
    eval_req = EvaluationRequest(
        workflow_name="test_prompt_workflow",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
        prompt_family_id="pmt_sentiment",
        prompt_version="ver_sent_v1",
        dataset_snapshot_id="snp_ecommerce_v1",
        target_model_config=ModelProviderConfig(
            provider="mock",
            model="mock-v1",
            temperature=0.2,
            max_tokens=64,
            timeout_seconds=45.0,
        ),
        prompt_execution_config={"custom_param": "value"},
        prompt_assertion_config={"contains_check": True},
        max_budget_usd=2.50,
    )

    create_req = PromptTestingMapper.build_execution_create_request(
        request=eval_req,
        prompt_version_id="ver_sent_v1",
        snapshot_id="snp_ecommerce_v1",
        idempotency_key="dsp_test_123",
    )

    assert create_req.prompt_version_id == "ver_sent_v1"
    assert create_req.snapshot_id == "snp_ecommerce_v1"
    assert create_req.provider == "mock"
    assert create_req.model == "mock-v1"
    assert create_req.execution_config["temperature"] == 0.2
    assert create_req.execution_config["max_tokens"] == 64
    assert create_req.execution_config["custom_param"] == "value"
    assert create_req.assertion_config["contains_check"] is True
    assert create_req.max_budget_usd == Decimal("2.5")
    assert create_req.idempotency_key == "dsp_test_123"


def test_prompt_mapper_rejects_empty_ids():
    """Mapper must fail closed when prompt version or snapshot ID is empty."""
    eval_req = EvaluationRequest(
        workflow_name="test_empty",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
    )
    with pytest.raises(ValueError, match="prompt_version_id must not be empty"):
        PromptTestingMapper.build_execution_create_request(eval_req, "", "snp_123")

    with pytest.raises(ValueError, match="snapshot_id must not be empty"):
        PromptTestingMapper.build_execution_create_request(eval_req, "ver_123", "")


def test_prompt_mapper_extract_provenance():
    """Verify prompt and snapshot provenance metadata extraction."""
    mock_run = P04ExecutionRunResponse(
        id="run_12345",
        prompt_family_id="pmt_test_fam",
        prompt_version_id="ver_test_ver",
        prompt_fingerprint="PROMPT_V1:abc123456",
        prompt_fingerprint_version="PROMPT_V1",
        suite_id="ts_test_suite",
        snapshot_id="snp_test_snap",
        dataset_fingerprint="DATASET_V1:xyz987654",
        dataset_fingerprint_version="DATASET_V1",
        execution_fingerprint="EXEC_V1:fff444",
        provider="mock",
        model="mock-model",
        execution_config={},
        assertion_config={},
        status="COMPLETED",
        created_at=datetime.now(UTC),
    )

    prompt_prov = PromptTestingMapper.extract_prompt_provenance(mock_run)
    assert prompt_prov["prompt_family_id"] == "pmt_test_fam"
    assert prompt_prov["prompt_version_id"] == "ver_test_ver"
    assert prompt_prov["prompt_fingerprint"] == "PROMPT_V1:abc123456"

    snap_prov = PromptTestingMapper.extract_snapshot_provenance(mock_run)
    assert snap_prov["suite_id"] == "ts_test_suite"
    assert snap_prov["snapshot_id"] == "snp_test_snap"
    assert snap_prov["dataset_fingerprint"] == "DATASET_V1:xyz987654"


def test_prompt_mapper_extract_execution_trace():
    """Verify trace extraction with analytical metrics."""
    mock_run = P04ExecutionRunResponse(
        id="run_trace_1",
        prompt_family_id="pmt_f",
        prompt_version_id="ver_v",
        prompt_fingerprint="PROMPT_V1:p",
        suite_id="ts_s",
        snapshot_id="snp_s",
        dataset_fingerprint="DATASET_V1:d",
        execution_fingerprint="EXEC_V1:e",
        provider="openai",
        model="gpt-4o-mini",
        execution_config={},
        assertion_config={},
        status="COMPLETED",
        created_at=datetime.now(UTC),
    )

    summary = P04ExecutionSummaryResponse(
        execution_id="run_trace_1",
        status="COMPLETED",
        duration_seconds=1.45,
        case_metrics=P04CaseMetrics(total_cases=10, passed=8, failed=2, pass_rate_pct=80.0),
        token_metrics=P04TokenMetrics(total_input_tokens=150, total_output_tokens=50, total_tokens=200),
        latency_metrics=P04LatencyMetrics(p50_ms=120, p90_ms=180, mean_ms=135.0),
        assertion_metrics=P04AssertionMetrics(total_assertions_evaluated=10, passed=8, failed=2),
        is_simulated_cost=False,
    )

    trace = PromptTestingMapper.extract_execution_trace(mock_run, summary)
    assert trace["execution_id"] == "run_trace_1"
    assert trace["is_simulated_cost"] is False
    assert trace["duration_seconds"] == 1.45
    assert trace["case_metrics"]["pass_rate_pct"] == 80.0
    assert trace["token_metrics"]["total_tokens"] == 200


def test_rag_context_compatibility_fail_closed():
    """Dynamic variable injection into P04 execution creation must fail closed."""
    # When dynamic variables are requested across P04 boundary in Topology B
    with pytest.raises(ValueError, match="P04 contract boundary limitation"):
        PromptTestingMapper.validate_rag_context_compatibility(
            WorkflowTopology.TOPOLOGY_RAG_PROMPT_TESTING,
            has_dynamic_variables=True,
        )

    # When no dynamic variables are attempted, it passes
    PromptTestingMapper.validate_rag_context_compatibility(
        WorkflowTopology.TOPOLOGY_RAG_PROMPT_TESTING,
        has_dynamic_variables=False,
    )


def test_quality_profile_p04_simulated_mode():
    """When P04 runs in simulated/mock mode, measurement_status must be SIMULATED."""
    agg = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id="evr_sim",
            correlation_id="corr_sim",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="run_mock_001",
            status="COMPLETED",
            metrics={
                "assertion_pass_rate_pct": 100.0,
                "pass_rate": 100.0,
                "total_cases": 5,
                "passed_cases": 5,
                "provider": "mock",
            },
            evidence_references=["run_mock_001"],
            execution_time_ms=120,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )
    }

    profile = agg.build_quality_profile(project_results)
    p04_dim = profile.prompt_robustness_and_determinism

    assert p04_dim.measurement_status == MeasurementStatus.SIMULATED
    assert p04_dim.execution_mode == "SIMULATED"
    assert p04_dim.raw_score == 100.0
    assert p04_dim.metric_identifier == "assertion_pass_rate_pct"
    assert (
        p04_dim.metric_description
        == "Percentage of configured assertions passed in the selected P04 execution and test-suite snapshot."
    )
    assert p04_dim.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert any("Percentage of configured assertions passed" in lim for lim in p04_dim.limitations)
    assert any("currently unmeasured" in lim for lim in p04_dim.limitations)


def test_quality_profile_p04_live_mode():
    """When P04 runs with real provider, measurement_status must be MEASURED."""
    agg = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id="evr_live",
            correlation_id="corr_live",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="run_openai_001",
            status="COMPLETED",
            metrics={
                "assertion_pass_rate_pct": 75.0,
                "pass_rate": 75.0,
                "total_cases": 4,
                "passed_cases": 3,
                "failed_cases": 1,
                "provider": "openai",
            },
            evidence_references=["run_openai_001"],
            execution_time_ms=850,
            actual_cost_usd=0.00045,
            is_simulated_cost=False,
        )
    }

    profile = agg.build_quality_profile(project_results)
    p04_dim = profile.prompt_robustness_and_determinism

    assert p04_dim.measurement_status == MeasurementStatus.MEASURED
    assert p04_dim.execution_mode == "LIVE"
    assert p04_dim.raw_score == 75.0
    assert p04_dim.metric_identifier == "assertion_pass_rate_pct"
    assert (
        p04_dim.metric_description
        == "Percentage of configured assertions passed in the selected P04 execution and test-suite snapshot."
    )


def test_quality_profile_p04_provider_mode_from_execution_record():
    """Provider mode must be derived from the P04 execution record, not requested intent."""
    agg = ResultAggregator()
    # Even if caller intended a live model, if P04 executed mock with simulated cost, status must be SIMULATED
    res_mock = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="evr_rec_mock",
        correlation_id="corr_1",
        project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        project_execution_id="run_rec_01",
        status="COMPLETED",
        metrics={"assertion_pass_rate_pct": 90.0, "provider": "mock"},
        execution_time_ms=100,
        is_simulated_cost=True,
    )
    prof_mock = agg.build_quality_profile({ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: res_mock})
    assert prof_mock.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.SIMULATED
    assert prof_mock.prompt_robustness_and_determinism.execution_mode == "SIMULATED"

    # When P04 record indicates real provider and actual non-simulated cost, status must be MEASURED
    res_real = ProjectExecutionResponse(
        contract_version="1.0.0",
        evaluation_run_id="evr_rec_real",
        correlation_id="corr_2",
        project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        project_execution_id="run_rec_02",
        status="COMPLETED",
        metrics={"assertion_pass_rate_pct": 90.0, "provider": "anthropic"},
        execution_time_ms=750,
        actual_cost_usd=0.012,
        is_simulated_cost=False,
    )
    prof_real = agg.build_quality_profile({ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: res_real})
    assert prof_real.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.MEASURED
    assert prof_real.prompt_robustness_and_determinism.execution_mode == "LIVE"


def test_quality_profile_p04_outcome_unknown():
    """When P04 times out with unknown outcome, measurement_status must be INSUFFICIENT_EVIDENCE."""
    agg = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id="evr_timeout",
            correlation_id="corr_timeout",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="ambiguous_run_1",
            status="OUTCOME_UNKNOWN",
            metrics={},
            errors=["In-flight POST timed out"],
            execution_time_ms=30000,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )
    }

    profile = agg.build_quality_profile(project_results)
    p04_dim = profile.prompt_robustness_and_determinism

    assert p04_dim.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert p04_dim.raw_score is None


def test_quality_profile_p04_skipped_upstream_failure():
    """When P04 is skipped due to upstream failure, measurement_status must be EXECUTION_FAILED (not NOT_APPLICABLE)."""
    agg = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id="evr_skip",
            correlation_id="corr_skip",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="skipped_p04_1",
            status="SKIPPED",
            metrics={},
            errors=["P04 prompt testing skipped due to upstream P01 status: FAILED"],
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )
    }

    profile = agg.build_quality_profile(project_results)
    p04_dim = profile.prompt_robustness_and_determinism

    # Must be EXECUTION_FAILED because it was requested and applicable, but aborted by upstream dependency failure
    assert p04_dim.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert p04_dim.applicability_status == "APPLICABLE"
    assert p04_dim.raw_score is None
    assert any("upstream dependency failure" in lim for lim in p04_dim.limitations)


def test_quality_profile_p04_skipped_upstream_ambiguous():
    """When P04 is skipped due to ambiguous upstream outcome, measurement_status must be INSUFFICIENT_EVIDENCE."""
    agg = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id="evr_skip_ambig",
            correlation_id="corr_skip_ambig",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="skipped_p04_ambig",
            status="SKIPPED",
            metrics={},
            errors=["P04 prompt testing skipped due to upstream P01 status: OUTCOME_UNKNOWN"],
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )
    }

    profile = agg.build_quality_profile(project_results)
    p04_dim = profile.prompt_robustness_and_determinism

    assert p04_dim.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert p04_dim.applicability_status == "APPLICABLE"
    assert p04_dim.raw_score is None
    assert any("ambiguous upstream outcome" in lim for lim in p04_dim.limitations)


def test_quality_profile_p04_skipped_topology_not_applicable():
    """When P04 is genuinely skipped by topology configuration, measurement_status is NOT_APPLICABLE."""
    agg = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id="evr_skip_topo",
            correlation_id="corr_skip_topo",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="skipped_p04_topo",
            status="SKIPPED",
            metrics={},
            errors=[],  # No upstream error; pure topology skipping
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )
    }

    profile = agg.build_quality_profile(project_results)
    p04_dim = profile.prompt_robustness_and_determinism

    assert p04_dim.measurement_status == MeasurementStatus.NOT_APPLICABLE
    assert p04_dim.applicability_status == "NOT_APPLICABLE"
    assert p04_dim.raw_score is None


def test_quality_profile_p04_execution_failed():
    """When P04 execution fails, measurement_status must be EXECUTION_FAILED."""
    agg = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id="evr_fail",
            correlation_id="corr_fail",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="failed_p04_1",
            status="FAILED",
            metrics={},
            errors=["Execution reached terminal FAILED state"],
            execution_time_ms=500,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )
    }

    profile = agg.build_quality_profile(project_results)
    p04_dim = profile.prompt_robustness_and_determinism

    assert p04_dim.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert p04_dim.applicability_status == "APPLICABLE"
    assert p04_dim.raw_score is None


def test_quality_profile_p04_not_executed():
    """When P04 was omitted from selected modules, measurement_status must be NOT_EXECUTED."""
    agg = ResultAggregator()
    profile = agg.build_quality_profile({})
    p04_dim = profile.prompt_robustness_and_determinism

    assert p04_dim.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert p04_dim.applicability_status == "APPLICABLE"
    assert p04_dim.raw_score is None

