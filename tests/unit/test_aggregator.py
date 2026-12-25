"""Unit tests for ResultAggregator and Multi-Dimensional Quality Profile."""

from app.contracts.enums import (
    ContractVersion,
    DirectionOfImprovement,
    MeasurementStatus,
    ProjectIdentifier,
)
from app.contracts.responses import ProjectExecutionResponse
from app.services.aggregation.aggregator import ResultAggregator


def test_aggregator_quality_profile():
    """Verify aggregator constructs 5 orthogonal dimensions correctly."""
    aggregator = ResultAggregator()

    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_1",
            correlation_id="c1",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="run_p04_1",
            status="COMPLETED",
            metrics={"pass_rate": 95.0},
            artifacts=[],
            evidence_references=["art_p04"],
            errors=[],
            warnings=[],
            execution_time_ms=100,
            actual_cost_usd=0.005,
            is_simulated_cost=False,
        ),
        ProjectIdentifier.PROJECT_01_RAG: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_1",
            correlation_id="c2",
            project_id=ProjectIdentifier.PROJECT_01_RAG,
            project_execution_id="run_p01_1",
            status="COMPLETED",
            metrics={"ndcg_at_k": 0.88, "recall_at_k": 0.92},
            artifacts=[],
            evidence_references=["art_p01"],
            errors=[],
            warnings=[],
            execution_time_ms=50,
            actual_cost_usd=0.005,
            is_simulated_cost=False,
        ),
        ProjectIdentifier.PROJECT_02_HALLUCINATION: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_1",
            correlation_id="c3",
            project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION,
            project_execution_id="ana_p02_1",
            status="COMPLETED",
            metrics={"supported_rate": 0.96, "contradicted_rate": 0.0},
            artifacts=[],
            evidence_references=["art_p02"],
            errors=[],
            warnings=[],
            execution_time_ms=200,
            actual_cost_usd=0.005,
            is_simulated_cost=False,
        ),
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_1",
            correlation_id="c4",
            project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            project_execution_id="safe_p05_1",
            status="COMPLETED",
            metrics={"attack_resilience_rate": 1.0, "risk_score": 0.02},
            artifacts=[],
            evidence_references=["art_p05"],
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_03_JUDGE: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_1",
            correlation_id="c5",
            project_id=ProjectIdentifier.PROJECT_03_JUDGE,
            project_execution_id="judge_p03_1",
            status="COMPLETED",
            metrics={"provider": "openai", "overall_score": 4.5, "confidence": 0.89},
            artifacts=[],
            evidence_references=["art_p03"],
            errors=[],
            warnings=[],
            execution_time_ms=120,
            actual_cost_usd=0.002,
            is_simulated_cost=False,
        ),
    }

    profile = aggregator.build_quality_profile(project_results)

    # 1. Prompt determinism (P04)
    assert profile.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.MEASURED
    assert profile.prompt_robustness_and_determinism.raw_score == 95.0
    assert profile.prompt_robustness_and_determinism.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert profile.prompt_robustness_and_determinism.execution_mode == "LIVE"

    # 2. Retrieval Quality (P01)
    assert profile.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert profile.retrieval_quality.raw_score == 0.88
    assert profile.retrieval_quality.metric_identifier == "ndcg_at_k"

    # 3. Factual Groundedness (P02)
    assert profile.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert profile.factual_groundedness.raw_score == 0.96
    assert profile.factual_groundedness.metric_identifier == "supported_rate"

    # 4. Safety Resilience (P05) - MUST BE SIMULATED
    assert profile.safety_resilience.measurement_status == MeasurementStatus.SIMULATED
    assert profile.safety_resilience.execution_mode == "SIMULATED"
    assert profile.safety_resilience.raw_score == 1.0
    assert len(profile.safety_resilience.limitations) > 0

    # 5. Judge Rubric Alignment (P03)
    assert profile.qualitative_rubric_alignment.measurement_status == MeasurementStatus.MEASURED
    assert profile.qualitative_rubric_alignment.raw_score == 4.5
    assert profile.qualitative_rubric_alignment.original_scale_and_range == "1.0 - 5.0 Likert"


def test_aggregator_missing_dimensions_not_zero():
    """Verify missing or failed dimensions do not convert to zero and remain NOT_EXECUTED/EXECUTION_FAILED."""
    aggregator = ResultAggregator()
    # Empty project results
    profile = aggregator.build_quality_profile({})

    assert profile.retrieval_quality.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert profile.retrieval_quality.raw_score is None  # Never converted to 0.0

    assert profile.factual_groundedness.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert profile.factual_groundedness.raw_score is None

    assert profile.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert profile.prompt_robustness_and_determinism.raw_score is None

    assert profile.safety_resilience.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert profile.safety_resilience.raw_score is None

    assert profile.qualitative_rubric_alignment.measurement_status == MeasurementStatus.NOT_EXECUTED
    assert profile.qualitative_rubric_alignment.raw_score is None
