"""Regression tests for honest P03 provider-based simulation vs measurement classification."""

import pytest

from app.contracts.enums import ContractVersion, MeasurementStatus, ProjectIdentifier
from app.contracts.responses import ProjectExecutionResponse
from app.services.aggregation.aggregator import ResultAggregator


def _make_p03_response(metrics: dict, is_simulated_cost: bool = False) -> ProjectExecutionResponse:
    return ProjectExecutionResponse(
        contract_version=ContractVersion.V1_0_0,
        evaluation_run_id="evr_p03_class",
        correlation_id="corr_p03",
        project_id=ProjectIdentifier.PROJECT_03_JUDGE,
        project_execution_id="eval_pw_test",
        status="COMPLETED",
        metrics=metrics,
        artifacts=[],
        evidence_references=["evalforge-default-5dim"],
        errors=[],
        warnings=[],
        execution_time_ms=10,
        actual_cost_usd=0.0,
        is_simulated_cost=is_simulated_cost,
    )


def test_p03_mock_provider_is_simulated():
    """provider='mock' must always classify as SIMULATED even when HTTP succeeded."""
    agg = ResultAggregator()
    qp = agg.build_quality_profile(
        {
            ProjectIdentifier.PROJECT_03_JUDGE: _make_p03_response(
                {"provider": "mock", "model": "deterministic-v1", "weighted_overall_score": 4.65},
                is_simulated_cost=True,
            )
        }
    )
    dim = qp.qualitative_rubric_alignment
    assert dim.measurement_status == MeasurementStatus.SIMULATED
    assert dim.execution_mode == "SIMULATED"
    assert dim.raw_score == 4.65
    assert any("mock" in lim.lower() for lim in dim.limitations)


def test_p03_openai_provider_is_measured():
    """Supported live provider ('openai') classifies as MEASURED / LIVE."""
    agg = ResultAggregator()
    qp = agg.build_quality_profile(
        {
            ProjectIdentifier.PROJECT_03_JUDGE: _make_p03_response(
                {"provider": "openai", "model": "gpt-4o-mini", "weighted_overall_score": 4.2},
                is_simulated_cost=False,
            )
        }
    )
    dim = qp.qualitative_rubric_alignment
    assert dim.measurement_status == MeasurementStatus.MEASURED
    assert dim.execution_mode == "LIVE"
    assert dim.raw_score == 4.2


@pytest.mark.parametrize("provider_value", [None, "", "   ", "unknown", "custom_unverified", 123])
def test_p03_missing_or_ambiguous_provider_is_insufficient_evidence(provider_value):
    """Missing or unrecognized provider metadata must produce INSUFFICIENT_EVIDENCE with raw_score=None."""
    agg = ResultAggregator()
    metrics = {"weighted_overall_score": 4.8}
    if provider_value is not None:
        metrics["provider"] = provider_value
    qp = agg.build_quality_profile({ProjectIdentifier.PROJECT_03_JUDGE: _make_p03_response(metrics)})
    dim = qp.qualitative_rubric_alignment
    assert dim.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert dim.execution_mode == "NONE"
    assert dim.raw_score is None


def test_p03_pairwise_mock_and_missing_provider():
    """Pairwise results follow identical provider-based classification rules."""
    agg = ResultAggregator()
    qp_mock = agg.build_quality_profile(
        {
            ProjectIdentifier.PROJECT_03_JUDGE: _make_p03_response(
                {"provider": "mock", "final_winner": "A_WINS"}
            )
        }
    )
    assert qp_mock.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp_mock.qualitative_rubric_alignment.metric_identifier == "final_winner"

    qp_missing = agg.build_quality_profile(
        {ProjectIdentifier.PROJECT_03_JUDGE: _make_p03_response({"final_winner": "A_WINS"})}
    )
    assert qp_missing.qualitative_rubric_alignment.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE


def test_combined_five_dimensions_preserve_other_project_classifications():
    """Fixing P03 classification must not alter P01, P02, P04, or P05 classifications."""
    agg = ResultAggregator()
    qp = agg.build_quality_profile(
        {
            ProjectIdentifier.PROJECT_01_RAG: ProjectExecutionResponse(
                contract_version=ContractVersion.V1_0_0,
                evaluation_run_id="evr_c",
                correlation_id="c1",
                project_id=ProjectIdentifier.PROJECT_01_RAG,
                project_execution_id="r1",
                status="COMPLETED",
                metrics={"ndcg_at_k": 0.9},
                artifacts=[],
                evidence_references=[],
                errors=[],
                warnings=[],
                execution_time_ms=10,
                is_simulated_cost=False,
            ),
            ProjectIdentifier.PROJECT_02_HALLUCINATION: ProjectExecutionResponse(
                contract_version=ContractVersion.V1_0_0,
                evaluation_run_id="evr_c",
                correlation_id="c2",
                project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION,
                project_execution_id="a1",
                status="COMPLETED",
                metrics={"supported_rate": 0.8},
                artifacts=[],
                evidence_references=[],
                errors=[],
                warnings=[],
                execution_time_ms=10,
                is_simulated_cost=False,
            ),
            ProjectIdentifier.PROJECT_03_JUDGE: _make_p03_response(
                {"provider": "mock", "weighted_overall_score": 4.65}, is_simulated_cost=True
            ),
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING: ProjectExecutionResponse(
                contract_version=ContractVersion.V1_0_0,
                evaluation_run_id="evr_c",
                correlation_id="c4",
                project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
                project_execution_id="p1",
                status="COMPLETED",
                metrics={"assertion_pass_rate_pct": 80.0, "provider": "mock"},
                artifacts=[],
                evidence_references=[],
                errors=[],
                warnings=[],
                execution_time_ms=10,
                is_simulated_cost=True,
            ),
            ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
                contract_version=ContractVersion.V1_0_0,
                evaluation_run_id="evr_c",
                correlation_id="c5",
                project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                project_execution_id="s1",
                status="COMPLETED",
                metrics={"adversarial_attack_resilience_rate": 1.0, "is_mock": True},
                artifacts=[],
                evidence_references=[],
                errors=[],
                warnings=[],
                execution_time_ms=10,
                is_simulated_cost=True,
            ),
        }
    )
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.SIMULATED
    assert qp.safety_resilience.measurement_status == MeasurementStatus.SIMULATED
