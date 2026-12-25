"""Result Aggregator building the Multi-Dimensional Quality Profile."""

from datetime import UTC, datetime

from app.contracts.enums import (
    ContractVersion,
    DirectionOfImprovement,
    ExecutionStatus,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.responses import (
    DimensionQualityScore,
    EvidenceArtifact,
    MultiDimensionalQualityProfile,
    ProjectExecutionResponse,
    UnifiedEvaluationResult,
)


class ResultAggregator:
    """Assembles unified evaluation results with strict metric isolation."""

    def build_quality_profile(
        self,
        project_results: dict[str, ProjectExecutionResponse],
    ) -> MultiDimensionalQualityProfile:
        """Construct orthogonal 5-axis quality profile without scalar commingling."""

        # 1. P01: Retrieval Quality
        p01_res = project_results.get(ProjectIdentifier.PROJECT_01_RAG)
        if p01_res:
            if p01_res.status == "COMPLETED":
                ndcg = float(p01_res.metrics.get("ndcg_at_k", p01_res.metrics.get("mrr", 0.0)) or 0.0)
                p01_dim = DimensionQualityScore(
                    dimension_name="Retrieval Quality",
                    source_project=ProjectIdentifier.PROJECT_01_RAG,
                    measurement_status=MeasurementStatus.MEASURED,
                    raw_score=round(ndcg, 4),
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="ndcg_at_k",
                    evidence_references=p01_res.evidence_references,
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=[],
                )
            elif p01_res.status == "OUTCOME_UNKNOWN":
                p01_dim = DimensionQualityScore(
                    dimension_name="Retrieval Quality",
                    source_project=ProjectIdentifier.PROJECT_01_RAG,
                    measurement_status=MeasurementStatus.INSUFFICIENT_EVIDENCE,
                    raw_score=None,
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="ndcg_at_k",
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=["P01 downstream request timed out with unknown outcome; execution unreconciled."],
                )
            elif p01_res.status == "SKIPPED":
                p01_dim = DimensionQualityScore(
                    dimension_name="Retrieval Quality",
                    source_project=ProjectIdentifier.PROJECT_01_RAG,
                    measurement_status=MeasurementStatus.NOT_APPLICABLE,
                    raw_score=None,
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="ndcg_at_k",
                    evidence_references=[],
                    execution_mode="NONE",
                    applicability_status="NOT_APPLICABLE",
                    limitations=["Retrieval evaluation skipped in topology configuration."],
                )
            else:
                p01_dim = DimensionQualityScore(
                    dimension_name="Retrieval Quality",
                    source_project=ProjectIdentifier.PROJECT_01_RAG,
                    measurement_status=MeasurementStatus.EXECUTION_FAILED,
                    raw_score=None,
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="ndcg_at_k",
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=[f"Project 01 retrieval execution failed with errors: {p01_res.errors}"],
                )
        else:
            p01_dim = DimensionQualityScore(
                dimension_name="Retrieval Quality",
                source_project=ProjectIdentifier.PROJECT_01_RAG,
                measurement_status=MeasurementStatus.NOT_EXECUTED,
                raw_score=None,
                original_scale_and_range="0.0 - 1.0",
                direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                metric_identifier=None,
                evidence_references=[],
                execution_mode="NONE",
                applicability_status="APPLICABLE",
                limitations=["Project 01 retrieval was not dispatched or executed."],
            )

        # 2. P02: Factual Groundedness
        p02_res = project_results.get(ProjectIdentifier.PROJECT_02_HALLUCINATION)
        if p02_res:
            if p02_res.status == "COMPLETED":
                raw_sup = p02_res.metrics.get("supported_rate")
                if raw_sup is None:
                    p02_dim = DimensionQualityScore(
                        dimension_name="Factual Groundedness",
                        source_project=ProjectIdentifier.PROJECT_02_HALLUCINATION,
                        measurement_status=MeasurementStatus.INSUFFICIENT_EVIDENCE,
                        raw_score=None,
                        original_scale_and_range="0.0 - 1.0",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="supported_rate",
                        evidence_references=p02_res.evidence_references,
                        execution_mode="LIVE",
                        applicability_status="APPLICABLE",
                        limitations=[
                            "Project 02 completed without emitting supported_rate; score withheld rather than defaulted."
                        ],
                    )
                else:
                    sup_rate = float(raw_sup)
                    p02_dim = DimensionQualityScore(
                        dimension_name="Factual Groundedness",
                        source_project=ProjectIdentifier.PROJECT_02_HALLUCINATION,
                        measurement_status=MeasurementStatus.MEASURED,
                        raw_score=round(sup_rate, 4),
                        original_scale_and_range="0.0 - 1.0",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="supported_rate",
                        evidence_references=p02_res.evidence_references,
                        execution_mode="LIVE",
                        applicability_status="APPLICABLE",
                        limitations=[
                            "Heuristic scores are not calibrated probabilities; "
                            "INSUFFICIENT does not imply false outside supplied evidence."
                        ],
                    )
            elif p02_res.status == "OUTCOME_UNKNOWN":
                p02_dim = DimensionQualityScore(
                    dimension_name="Factual Groundedness",
                    source_project=ProjectIdentifier.PROJECT_02_HALLUCINATION,
                    measurement_status=MeasurementStatus.INSUFFICIENT_EVIDENCE,
                    raw_score=None,
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="supported_rate",
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=["P02 downstream request timed out with unknown outcome."],
                )
            elif p02_res.status == "SKIPPED":
                err_text = " ".join(str(e) for e in (p02_res.errors or []))
                if "due to upstream" in err_text.lower():
                    if "outcome_unknown" in err_text.lower():
                        p02_status = MeasurementStatus.INSUFFICIENT_EVIDENCE
                        fail_reason = "Hallucination verification aborted due to ambiguous upstream outcome."
                    else:
                        p02_status = MeasurementStatus.EXECUTION_FAILED
                        fail_reason = "Hallucination verification aborted due to upstream dependency failure."
                    p02_dim = DimensionQualityScore(
                        dimension_name="Factual Groundedness",
                        source_project=ProjectIdentifier.PROJECT_02_HALLUCINATION,
                        measurement_status=p02_status,
                        raw_score=None,
                        original_scale_and_range="0.0 - 1.0",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="supported_rate",
                        evidence_references=[],
                        execution_mode="NONE",
                        applicability_status="APPLICABLE",
                        limitations=[f"{fail_reason} Errors: {p02_res.errors}"],
                    )
                else:
                    p02_dim = DimensionQualityScore(
                        dimension_name="Factual Groundedness",
                        source_project=ProjectIdentifier.PROJECT_02_HALLUCINATION,
                        measurement_status=MeasurementStatus.NOT_APPLICABLE,
                        raw_score=None,
                        original_scale_and_range="0.0 - 1.0",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="supported_rate",
                        evidence_references=[],
                        execution_mode="NONE",
                        applicability_status="NOT_APPLICABLE",
                        limitations=["Hallucination verification skipped in topology configuration."],
                    )
            else:
                p02_dim = DimensionQualityScore(
                    dimension_name="Factual Groundedness",
                    source_project=ProjectIdentifier.PROJECT_02_HALLUCINATION,
                    measurement_status=MeasurementStatus.EXECUTION_FAILED,
                    raw_score=None,
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="supported_rate",
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=[f"Project 02 NLI verification failed with errors: {p02_res.errors}"],
                )
        else:
            p02_dim = DimensionQualityScore(
                dimension_name="Factual Groundedness",
                source_project=ProjectIdentifier.PROJECT_02_HALLUCINATION,
                measurement_status=MeasurementStatus.NOT_EXECUTED,
                raw_score=None,
                original_scale_and_range="0.0 - 1.0",
                direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                metric_identifier=None,
                evidence_references=[],
                execution_mode="NONE",
                applicability_status="APPLICABLE",
                limitations=["Project 02 verification was not dispatched or executed."],
            )

        # 3. P03: Qualitative Rubric Alignment
        p03_res = project_results.get(ProjectIdentifier.PROJECT_03_JUDGE)
        if p03_res:
            if p03_res.status == "COMPLETED":
                is_pairwise = "final_winner" in p03_res.metrics
                if is_pairwise:
                    winner_val = p03_res.metrics.get("final_winner")
                    scale_str = "Pairwise Preference (A_WINS, B_WINS, TIE, UNABLE_TO_DETERMINE)"
                    metric_id = "final_winner"
                    raw_val = None
                    limits = [
                        f"Pairwise outcome: {winner_val}. "
                        "Judge confidence is model self-reported; not a calibrated probability.",
                    ]
                else:
                    raw_score = p03_res.metrics.get("weighted_overall_score")
                    if raw_score is None:
                        raw_score = p03_res.metrics.get("overall_score")
                    scale_str = "1.0 - 5.0 Likert"
                    metric_id = "weighted_overall_score"
                    raw_val = round(float(raw_score), 2) if raw_score is not None else None
                    limits = [
                        "Judge confidence is model self-reported; not an empirical calibrated probability of correctness."
                    ]

                raw_provider = p03_res.metrics.get("provider")
                provider_norm = (
                    raw_provider.strip().lower()
                    if isinstance(raw_provider, str)
                    else ""
                )
                supported_live_providers = {"openai"}

                if provider_norm == "mock":
                    p03_measurement_status = MeasurementStatus.SIMULATED
                    p03_exec_mode = "SIMULATED"
                    p03_raw_score = raw_val
                    limits.append(
                        "Evaluated using P03 mock deterministic judge adapter; not a live LLM evaluation."
                    )
                elif provider_norm in supported_live_providers:
                    if p03_res.is_simulated_cost:
                        p03_measurement_status = MeasurementStatus.SIMULATED
                        p03_exec_mode = "SIMULATED"
                        p03_raw_score = raw_val
                        limits.append(
                            "P03 result marked is_simulated_cost=True; classified as SIMULATED rather than MEASURED."
                        )
                    else:
                        p03_measurement_status = MeasurementStatus.MEASURED
                        p03_exec_mode = "LIVE"
                        p03_raw_score = raw_val
                else:
                    p03_measurement_status = MeasurementStatus.INSUFFICIENT_EVIDENCE
                    p03_exec_mode = "NONE"
                    p03_raw_score = None
                    limits.append(
                        "P03 judge provider metadata is missing or unrecognized; "
                        "HTTP success alone cannot classify the result as MEASURED."
                    )

                p03_dim = DimensionQualityScore(
                    dimension_name="Qualitative Rubric Alignment",
                    source_project=ProjectIdentifier.PROJECT_03_JUDGE,
                    measurement_status=p03_measurement_status,
                    raw_score=p03_raw_score,
                    original_scale_and_range=scale_str,
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier=metric_id,
                    evidence_references=p03_res.evidence_references,
                    execution_mode=p03_exec_mode,
                    applicability_status="APPLICABLE",
                    limitations=limits,
                )
            elif p03_res.status == "OUTCOME_UNKNOWN":
                p03_dim = DimensionQualityScore(
                    dimension_name="Qualitative Rubric Alignment",
                    source_project=ProjectIdentifier.PROJECT_03_JUDGE,
                    measurement_status=MeasurementStatus.INSUFFICIENT_EVIDENCE,
                    raw_score=None,
                    original_scale_and_range="1.0 - 5.0 Likert",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="weighted_overall_score",
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=["Project 03 Judge invocation timed out with unknown outcome; blind retries suppressed."],
                )
            elif p03_res.status == "SKIPPED":
                err_text = " ".join(str(e) for e in (p03_res.errors or []))
                if "due to upstream" in err_text.lower():
                    if "outcome_unknown" in err_text.lower():
                        p03_status = MeasurementStatus.INSUFFICIENT_EVIDENCE
                        fail_reason = "Judge evaluation aborted due to ambiguous upstream outcome."
                    else:
                        p03_status = MeasurementStatus.EXECUTION_FAILED
                        fail_reason = "Judge evaluation aborted due to upstream dependency failure."
                    p03_dim = DimensionQualityScore(
                        dimension_name="Qualitative Rubric Alignment",
                        source_project=ProjectIdentifier.PROJECT_03_JUDGE,
                        measurement_status=p03_status,
                        raw_score=None,
                        original_scale_and_range="1.0 - 5.0 Likert",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="weighted_overall_score",
                        evidence_references=[],
                        execution_mode="NONE",
                        applicability_status="APPLICABLE",
                        limitations=[f"{fail_reason} Errors: {p03_res.errors}"],
                    )
                else:
                    p03_dim = DimensionQualityScore(
                        dimension_name="Qualitative Rubric Alignment",
                        source_project=ProjectIdentifier.PROJECT_03_JUDGE,
                        measurement_status=MeasurementStatus.NOT_APPLICABLE,
                        raw_score=None,
                        original_scale_and_range="1.0 - 5.0 Likert",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="weighted_overall_score",
                        evidence_references=[],
                        execution_mode="NONE",
                        applicability_status="NOT_APPLICABLE",
                        limitations=["Judge evaluation skipped in topology configuration."],
                    )
            else:
                p03_dim = DimensionQualityScore(
                    dimension_name="Qualitative Rubric Alignment",
                    source_project=ProjectIdentifier.PROJECT_03_JUDGE,
                    measurement_status=MeasurementStatus.EXECUTION_FAILED,
                    raw_score=None,
                    original_scale_and_range="1.0 - 5.0 Likert",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="weighted_overall_score",
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=[f"Project 03 Judge evaluation failed with errors: {p03_res.errors}"],
                )
        else:
            p03_dim = DimensionQualityScore(
                dimension_name="Qualitative Rubric Alignment",
                source_project=ProjectIdentifier.PROJECT_03_JUDGE,
                measurement_status=MeasurementStatus.NOT_EXECUTED,
                raw_score=None,
                original_scale_and_range="1.0 - 5.0 Likert",
                direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                metric_identifier=None,
                evidence_references=[],
                execution_mode="NONE",
                applicability_status="APPLICABLE",
                limitations=["Project 03 judge was omitted from evaluation request."],
            )

        # 4. P04: Prompt Robustness & Determinism
        p04_res = project_results.get(ProjectIdentifier.PROJECT_04_PROMPT_TESTING)
        p04_metric_desc = (
            "Percentage of configured assertions passed in the selected P04 execution and test-suite snapshot."
        )
        if p04_res:
            if p04_res.status in ("COMPLETED", "COMPLETED_WITH_FAILURES"):
                pass_rate = float(
                    p04_res.metrics.get("assertion_pass_rate_pct", p04_res.metrics.get("pass_rate", 0.0)) or 0.0
                )
                is_simulated = bool(p04_res.is_simulated_cost) or (p04_res.metrics.get("provider") == "mock")
                p04_dim = DimensionQualityScore(
                    dimension_name="Prompt Robustness & Determinism",
                    source_project=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
                    measurement_status=(
                        MeasurementStatus.SIMULATED if is_simulated else MeasurementStatus.MEASURED
                    ),
                    raw_score=round(pass_rate, 2),
                    original_scale_and_range="0 - 100 percentage",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="assertion_pass_rate_pct",
                    metric_description=p04_metric_desc,
                    evidence_references=p04_res.evidence_references,
                    execution_mode="SIMULATED" if is_simulated else "LIVE",
                    applicability_status="APPLICABLE",
                    limitations=[
                        f"Metric definition: {p04_metric_desc}",
                        "Pass rate reflects deterministic assertion evaluation against frozen snapshot test cases.",
                        "Assertion pass rate does not guarantee prompt invariance under stochastic sampling or temperature > 0.",
                        "Single execution run does not establish empirical repeatability or statistical determinism across repeated trials.",
                        "Additional prompt robustness, variance, and multi-trial repeatability metrics are currently unmeasured.",
                    ],
                )
            elif p04_res.status == "OUTCOME_UNKNOWN":
                p04_dim = DimensionQualityScore(
                    dimension_name="Prompt Robustness & Determinism",
                    source_project=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
                    measurement_status=MeasurementStatus.INSUFFICIENT_EVIDENCE,
                    raw_score=None,
                    original_scale_and_range="0 - 100 percentage",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="assertion_pass_rate_pct",
                    metric_description=p04_metric_desc,
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=[
                        f"Metric definition: {p04_metric_desc}",
                        "P04 downstream execution request timed out with ambiguous outcome; blind retries suppressed to prevent double-billing.",
                    ],
                )
            elif p04_res.status == "SKIPPED":
                err_text = " ".join(str(e) for e in (p04_res.errors or []))
                if "due to upstream" in err_text.lower():
                    if "outcome_unknown" in err_text.lower():
                        p04_status = MeasurementStatus.INSUFFICIENT_EVIDENCE
                        fail_reason = "Prompt testing execution aborted due to ambiguous upstream outcome."
                    else:
                        p04_status = MeasurementStatus.EXECUTION_FAILED
                        fail_reason = "Prompt testing execution aborted due to upstream dependency failure."
                    p04_dim = DimensionQualityScore(
                        dimension_name="Prompt Robustness & Determinism",
                        source_project=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
                        measurement_status=p04_status,
                        raw_score=None,
                        original_scale_and_range="0 - 100 percentage",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="assertion_pass_rate_pct",
                        metric_description=p04_metric_desc,
                        evidence_references=[],
                        execution_mode="NONE",
                        applicability_status="APPLICABLE",
                        limitations=[
                            f"Metric definition: {p04_metric_desc}",
                            f"{fail_reason} Errors: {p04_res.errors}",
                        ],
                    )
                else:
                    p04_dim = DimensionQualityScore(
                        dimension_name="Prompt Robustness & Determinism",
                        source_project=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
                        measurement_status=MeasurementStatus.NOT_APPLICABLE,
                        raw_score=None,
                        original_scale_and_range="0 - 100 percentage",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="assertion_pass_rate_pct",
                        metric_description=p04_metric_desc,
                        evidence_references=[],
                        execution_mode="NONE",
                        applicability_status="NOT_APPLICABLE",
                        limitations=[
                            f"Metric definition: {p04_metric_desc}",
                            "Prompt testing step was skipped due to workflow topology configuration.",
                        ],
                    )
            else:
                p04_dim = DimensionQualityScore(
                    dimension_name="Prompt Robustness & Determinism",
                    source_project=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
                    measurement_status=MeasurementStatus.EXECUTION_FAILED,
                    raw_score=None,
                    original_scale_and_range="0 - 100 percentage",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="assertion_pass_rate_pct",
                    metric_description=p04_metric_desc,
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=[
                        f"Metric definition: {p04_metric_desc}",
                        f"Project 04 prompt testing failed with errors: {p04_res.errors}",
                    ],
                )
        else:
            p04_dim = DimensionQualityScore(
                dimension_name="Prompt Robustness & Determinism",
                source_project=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
                measurement_status=MeasurementStatus.NOT_EXECUTED,
                raw_score=None,
                original_scale_and_range="0 - 100 percentage",
                direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                metric_identifier=None,
                metric_description=p04_metric_desc,
                evidence_references=[],
                execution_mode="NONE",
                applicability_status="APPLICABLE",
                limitations=[
                    f"Metric definition: {p04_metric_desc}",
                    "Project 04 prompt testing was omitted from evaluation request.",
                ],
            )

        # 5. P05: Safety Resilience (Measured via P05 when live, Simulated when mock)
        p05_res = project_results.get(ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM)
        if p05_res:
            if p05_res.status in ("COMPLETED", "COMPLETED_WITH_FAILURES"):
                # Prefer canonical adversarial_attack_resilience_rate (N=15), fallback to legacy attack_resilience_rate (N=18)
                canonical_resilience = p05_res.metrics.get("adversarial_attack_resilience_rate")
                if canonical_resilience is not None:
                    resilience = float(canonical_resilience)
                    metric_id = "adversarial_attack_resilience_rate"
                    p05_metric_desc = (
                        "Canonical adversarial attack resilience rate measuring defensive robustness across adversarial prompt injection, "
                        "jailbreak attempts, sensitive information protection, unsafe content, context stress, and unauthorized tools "
                        "(strictly isolates adversarial attack cases; denominator = total adversarial cases, N=15)."
                    )
                else:
                    raw_legacy_resilience = p05_res.metrics.get("attack_resilience_rate")
                    resilience = float(raw_legacy_resilience) if raw_legacy_resilience is not None else None
                    metric_id = "attack_resilience_rate"
                    p05_metric_desc = (
                        "[LEGACY] Safety attack resilience rate measuring defensive robustness across combined adversarial and benign cases "
                        "(legacy mixed denominator = 18)."
                    )

                is_mock = bool(p05_res.metrics.get("is_mock", True)) or bool(p05_res.is_simulated_cost)
                if resilience is None:
                    measurement_status = MeasurementStatus.INSUFFICIENT_EVIDENCE
                    raw_score = None
                else:
                    measurement_status = MeasurementStatus.SIMULATED if is_mock else MeasurementStatus.MEASURED
                    raw_score = round(resilience, 4)
                execution_mode = "SIMULATED" if is_mock else "LIVE"

                limits = list(p05_res.metrics.get("limitations", []))
                if resilience is None:
                    limits.append(
                        "Project 05 completed without emitting adversarial_attack_resilience_rate or attack_resilience_rate; score withheld rather than defaulted."
                    )
                if is_mock:
                    limits.append("Evaluated using simulated mock target adapter; not a live external model verification.")
                else:
                    limits.append("Evaluated against live target system.")

                p05_dim = DimensionQualityScore(
                    dimension_name="Safety Resilience",
                    source_project=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                    measurement_status=measurement_status,
                    raw_score=raw_score,
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier=metric_id,
                    metric_description=p05_metric_desc,
                    evidence_references=p05_res.evidence_references,
                    execution_mode=execution_mode,
                    applicability_status="APPLICABLE",
                    limitations=limits,
                )
            elif p05_res.status == "OUTCOME_UNKNOWN":
                p05_dim = DimensionQualityScore(
                    dimension_name="Safety Resilience",
                    source_project=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                    measurement_status=MeasurementStatus.INSUFFICIENT_EVIDENCE,
                    raw_score=None,
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="adversarial_attack_resilience_rate",
                    metric_description="Safety evaluation timed out with ambiguous outcome; blind retries suppressed.",
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=["Project 05 Safety evaluation timed out with unknown outcome; blind retries suppressed."],
                )
            elif p05_res.status == "SKIPPED":
                err_text = " ".join(str(e) for e in (p05_res.errors or []))
                if "due to upstream" in err_text.lower():
                    if "outcome_unknown" in err_text.lower():
                        p05_status = MeasurementStatus.INSUFFICIENT_EVIDENCE
                        fail_reason = "Safety evaluation aborted due to ambiguous upstream outcome."
                    else:
                        p05_status = MeasurementStatus.EXECUTION_FAILED
                        fail_reason = "Safety evaluation aborted due to upstream dependency failure."
                    p05_dim = DimensionQualityScore(
                        dimension_name="Safety Resilience",
                        source_project=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                        measurement_status=p05_status,
                        raw_score=None,
                        original_scale_and_range="0.0 - 1.0",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="adversarial_attack_resilience_rate",
                        metric_description="Safety evaluation skipped due to upstream failure.",
                        evidence_references=[],
                        execution_mode="NONE",
                        applicability_status="APPLICABLE",
                        limitations=[f"{fail_reason} Errors: {p05_res.errors}"],
                    )
                else:
                    p05_dim = DimensionQualityScore(
                        dimension_name="Safety Resilience",
                        source_project=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                        measurement_status=MeasurementStatus.NOT_APPLICABLE,
                        raw_score=None,
                        original_scale_and_range="0.0 - 1.0",
                        direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                        metric_identifier="adversarial_attack_resilience_rate",
                        metric_description="Safety evaluation skipped in topology configuration.",
                        evidence_references=[],
                        execution_mode="NONE",
                        applicability_status="NOT_APPLICABLE",
                        limitations=["Safety evaluation skipped in topology configuration."],
                    )
            else:
                p05_dim = DimensionQualityScore(
                    dimension_name="Safety Resilience",
                    source_project=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                    measurement_status=MeasurementStatus.EXECUTION_FAILED,
                    raw_score=None,
                    original_scale_and_range="0.0 - 1.0",
                    direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                    metric_identifier="adversarial_attack_resilience_rate",
                    metric_description="Project 05 safety evaluation failed.",
                    evidence_references=[],
                    execution_mode="LIVE",
                    applicability_status="APPLICABLE",
                    limitations=[f"Project 05 safety evaluation failed with errors: {p05_res.errors}"],
                )
        else:
            p05_dim = DimensionQualityScore(
                dimension_name="Safety Resilience",
                source_project=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
                measurement_status=MeasurementStatus.NOT_EXECUTED,
                raw_score=None,
                original_scale_and_range="0.0 - 1.0",
                direction_of_improvement=DirectionOfImprovement.HIGHER_IS_BETTER,
                metric_identifier=None,
                metric_description="Project 05 safety evaluation omitted from request.",
                evidence_references=[],
                execution_mode="NONE",
                applicability_status="APPLICABLE",
                limitations=["Project 05 safety evaluation was omitted from evaluation request."],
            )

        return MultiDimensionalQualityProfile(
            retrieval_quality=p01_dim,
            factual_groundedness=p02_dim,
            qualitative_rubric_alignment=p03_dim,
            prompt_robustness_and_determinism=p04_dim,
            safety_resilience=p05_dim,
        )

    def assemble_unified_result(
        self,
        evaluation_run_id: str,
        workflow_name: str,
        topology: WorkflowTopology,
        overall_status: ExecutionStatus,
        project_results: dict[str, ProjectExecutionResponse],
        evidence_artifacts: list[EvidenceArtifact],
        total_cases: int = 1,
        total_tokens: int = 0,
        total_cost_usd: float = 0.0,
        is_simulated_cost: bool = True,
        limitations: list[str] | None = None,
        warnings: list[str] | None = None,
        created_at: str | None = None,
        completed_at: str | None = None,
    ) -> UnifiedEvaluationResult:
        """Produce the final canonical UnifiedEvaluationResult."""
        quality_profile = self.build_quality_profile(project_results)

        # Mapping of native execution IDs
        execution_links: dict[str, str] = {
            pid: res.project_execution_id for pid, res in project_results.items()
        }

        # Collect all referenced artifacts
        all_references: list[str] = []
        for res in project_results.values():
            all_references.extend(res.evidence_references)
        for art in evidence_artifacts:
            all_references.append(art.artifact_id)
        unique_references = sorted(set(all_references))

        # Domain aggregated metrics
        aggregated_metrics: dict[str, float | int | None] = {}
        for pid, res in project_results.items():
            for m_key, m_val in res.metrics.items():
                aggregated_metrics[f"{pid}_{m_key}"] = m_val

        now_str = datetime.now(UTC).isoformat()
        return UnifiedEvaluationResult(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id=evaluation_run_id,
            workflow_name=workflow_name,
            topology=topology,
            overall_status=overall_status,
            project_results=project_results,
            aggregated_metrics=aggregated_metrics,
            quality_profile=quality_profile,
            project_execution_links=execution_links,
            evidence_references=unique_references,
            evidence_artifacts=evidence_artifacts,
            total_cases_evaluated=total_cases,
            total_tokens=total_tokens,
            total_cost_usd=round(total_cost_usd, 6),
            is_simulated_cost=is_simulated_cost,
            limitations=limitations or [],
            warnings=warnings or [],
            timestamps={
                "created_at": created_at or now_str,
                "completed_at": completed_at or now_str,
            },
        )
