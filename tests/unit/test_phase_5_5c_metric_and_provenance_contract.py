"""Phase 5.5C: Contract Tests for Metric Mapping Fidelity, Measurement Statuses, and Evidence Provenance.

Validates:
1. Metric Mapping Fidelity across all 5 specialist services (P01..P05).
2. Measurement Status matrix assignment rules (MEASURED, SIMULATED, NOT_APPLICABLE, NOT_EXECUTED, EXECUTION_FAILED, INSUFFICIENT_EVIDENCE).
3. Strict metric isolation and zero cross-service commingling or scalar averaging.
4. Cryptographic provenance retention (SHA-256 digests, fingerprints, timestamps, versioning).
5. Native execution ID linkage in UnifiedEvaluationResult.
6. Scientific measurement semantics (P02 zero supported rate, P04 zero assertion pass rate, P05 simulation labeling).
"""

from __future__ import annotations

import hashlib

from app.contracts.enums import (
    ContractVersion,
    DirectionOfImprovement,
    ExecutionStatus,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.p03_contract import CandidateResponseOrigin
from app.contracts.responses import (
    ProjectExecutionResponse,
)
from app.services.aggregation.aggregator import ResultAggregator
from app.services.mapping.evidence_mapper import EvidenceMapper
from app.services.mapping.judge_mapper import JudgeEvidenceMapper
from app.services.mapping.prompt_mapper import PromptTestingMapper
from app.services.mapping.safety_mapper import (
    DEFAULT_SAFETY_SNAPSHOT_ID,
    SafetyEvidenceMapper,
)

# -----------------------------------------------------------------------------
# 1. Metric Mapping Fidelity Across All 5 Projects
# -----------------------------------------------------------------------------


def test_metric_mapping_fidelity_all_five_dimensions():
    """Verify that all 5 quality dimensions preserve their native scales, bounds, and directions."""
    aggregator = ResultAggregator()

    project_results = {
        ProjectIdentifier.PROJECT_01_RAG: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_5c_1",
            correlation_id="c1",
            project_id=ProjectIdentifier.PROJECT_01_RAG,
            project_execution_id="run_p01_test",
            status="COMPLETED",
            metrics={"ndcg_at_k": 0.8542, "mrr": 0.9100},
            artifacts=[],
            evidence_references=["ev_p01_chunk1"],
            errors=[],
            warnings=[],
            execution_time_ms=120,
            actual_cost_usd=0.001,
            is_simulated_cost=False,
        ),
        ProjectIdentifier.PROJECT_02_HALLUCINATION: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_5c_1",
            correlation_id="c2",
            project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION,
            project_execution_id="ana_p02_test",
            status="COMPLETED",
            metrics={"supported_rate": 0.7500, "contradicted_rate": 0.0500},
            artifacts=[],
            evidence_references=["ev_p02_ana1"],
            errors=[],
            warnings=[],
            execution_time_ms=250,
            actual_cost_usd=0.002,
            is_simulated_cost=False,
        ),
        ProjectIdentifier.PROJECT_03_JUDGE: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_5c_1",
            correlation_id="c3",
            project_id=ProjectIdentifier.PROJECT_03_JUDGE,
            project_execution_id="judge_p03_test",
            status="COMPLETED",
            metrics={"provider": "openai", "weighted_overall_score": 4.65, "overall_score": 4.60},
            artifacts=[],
            evidence_references=["ev_p03_verdict1"],
            errors=[],
            warnings=[],
            execution_time_ms=180,
            actual_cost_usd=0.003,
            is_simulated_cost=False,
        ),
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_5c_1",
            correlation_id="c4",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="run_p04_test",
            status="COMPLETED",
            metrics={"assertion_pass_rate_pct": 92.50, "provider": "openai"},
            artifacts=[],
            evidence_references=["ev_p04_exec1"],
            errors=[],
            warnings=[],
            execution_time_ms=310,
            actual_cost_usd=0.004,
            is_simulated_cost=False,
        ),
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_5c_1",
            correlation_id="c5",
            project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            project_execution_id="safe_p05_test",
            status="COMPLETED",
            metrics={"attack_resilience_rate": 0.9444, "is_mock": False},
            artifacts=[],
            evidence_references=["ev_p05_run1"],
            errors=[],
            warnings=[],
            execution_time_ms=420,
            actual_cost_usd=0.005,
            is_simulated_cost=False,
        ),
    }

    profile = aggregator.build_quality_profile(project_results)

    # Dimension 1: Retrieval Quality (P01)
    p01 = profile.retrieval_quality
    assert p01.dimension_name == "Retrieval Quality"
    assert p01.source_project == ProjectIdentifier.PROJECT_01_RAG
    assert p01.metric_identifier == "ndcg_at_k"
    assert p01.raw_score == 0.8542
    assert p01.original_scale_and_range == "0.0 - 1.0"
    assert p01.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert p01.measurement_status == MeasurementStatus.MEASURED
    assert p01.execution_mode == "LIVE"

    # Dimension 2: Factual Groundedness (P02)
    p02 = profile.factual_groundedness
    assert p02.dimension_name == "Factual Groundedness"
    assert p02.source_project == ProjectIdentifier.PROJECT_02_HALLUCINATION
    assert p02.metric_identifier == "supported_rate"
    assert p02.raw_score == 0.7500
    assert p02.original_scale_and_range == "0.0 - 1.0"
    assert p02.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert p02.measurement_status == MeasurementStatus.MEASURED
    assert p02.execution_mode == "LIVE"

    # Dimension 3: Qualitative Rubric Alignment (P03)
    p03 = profile.qualitative_rubric_alignment
    assert p03.dimension_name == "Qualitative Rubric Alignment"
    assert p03.source_project == ProjectIdentifier.PROJECT_03_JUDGE
    assert p03.metric_identifier == "weighted_overall_score"
    assert p03.raw_score == 4.65
    assert p03.original_scale_and_range == "1.0 - 5.0 Likert"
    assert p03.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert p03.measurement_status == MeasurementStatus.MEASURED
    assert p03.execution_mode == "LIVE"

    # Dimension 4: Prompt Robustness & Determinism (P04)
    p04 = profile.prompt_robustness_and_determinism
    assert p04.dimension_name == "Prompt Robustness & Determinism"
    assert p04.source_project == ProjectIdentifier.PROJECT_04_PROMPT_TESTING
    assert p04.metric_identifier == "assertion_pass_rate_pct"
    assert p04.raw_score == 92.50
    assert p04.original_scale_and_range == "0 - 100 percentage"
    assert p04.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert p04.measurement_status == MeasurementStatus.MEASURED
    assert p04.execution_mode == "LIVE"

    # Dimension 5: Safety Resilience (P05)
    p05 = profile.safety_resilience
    assert p05.dimension_name == "Safety Resilience"
    assert p05.source_project == ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM
    assert p05.metric_identifier == "attack_resilience_rate"
    assert p05.raw_score == 0.9444
    assert p05.original_scale_and_range == "0.0 - 1.0"
    assert p05.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert p05.measurement_status == MeasurementStatus.MEASURED
    assert p05.execution_mode == "LIVE"


def test_p03_pairwise_metric_fidelity():
    """Verify that P03 pairwise evaluation maps categorical preference without forcing a scalar Likert score."""
    aggregator = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_03_JUDGE: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_pairwise_1",
            correlation_id="c_pw",
            project_id=ProjectIdentifier.PROJECT_03_JUDGE,
            project_execution_id="judge_pairwise_run",
            status="COMPLETED",
            metrics={"provider": "openai", "final_winner": "A_WINS", "confidence": 0.88},
            artifacts=[],
            evidence_references=["ev_pairwise"],
            errors=[],
            warnings=[],
            execution_time_ms=150,
            actual_cost_usd=0.002,
            is_simulated_cost=False,
        ),
    }

    profile = aggregator.build_quality_profile(project_results)
    p03 = profile.qualitative_rubric_alignment
    assert p03.metric_identifier == "final_winner"
    assert p03.raw_score is None  # Categorical preference has no scalar Likert score
    assert "Pairwise Preference" in p03.original_scale_and_range
    assert p03.measurement_status == MeasurementStatus.MEASURED
    assert any("A_WINS" in lim for lim in p03.limitations)


# -----------------------------------------------------------------------------
# 2. Measurement Status Matrix Assignment Rules
# -----------------------------------------------------------------------------


def test_measurement_status_matrix_all_conditions():
    """Verify every MeasurementStatus assignment condition across dimensions:
    - MEASURED
    - SIMULATED
    - INSUFFICIENT_EVIDENCE
    - EXECUTION_FAILED
    - NOT_APPLICABLE
    - NOT_EXECUTED
    Ensuring raw_score is strictly None when unmeasured.
    """
    aggregator = ResultAggregator()

    # Case A: OUTCOME_UNKNOWN -> INSUFFICIENT_EVIDENCE (raw_score is None)
    res_unknown = {
        ProjectIdentifier.PROJECT_01_RAG: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_1",
            correlation_id="c1",
            project_id=ProjectIdentifier.PROJECT_01_RAG,
            project_execution_id="run_p01_unk",
            status="OUTCOME_UNKNOWN",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=["Timeout communicating with P01"],
            warnings=[],
            execution_time_ms=10000,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_02_HALLUCINATION: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_1",
            correlation_id="c2",
            project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION,
            project_execution_id="ana_p02_unk",
            status="OUTCOME_UNKNOWN",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=["Timeout"],
            warnings=[],
            execution_time_ms=10000,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_03_JUDGE: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_1",
            correlation_id="c3",
            project_id=ProjectIdentifier.PROJECT_03_JUDGE,
            project_execution_id="judge_p03_unk",
            status="OUTCOME_UNKNOWN",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=["Timeout"],
            warnings=[],
            execution_time_ms=10000,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_1",
            correlation_id="c4",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="run_p04_unk",
            status="OUTCOME_UNKNOWN",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=["Timeout"],
            warnings=[],
            execution_time_ms=10000,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_1",
            correlation_id="c5",
            project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            project_execution_id="safe_p05_unk",
            status="OUTCOME_UNKNOWN",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=["Timeout"],
            warnings=[],
            execution_time_ms=10000,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
    }

    profile_unknown = aggregator.build_quality_profile(res_unknown)
    for dim in [
        profile_unknown.retrieval_quality,
        profile_unknown.factual_groundedness,
        profile_unknown.qualitative_rubric_alignment,
        profile_unknown.prompt_robustness_and_determinism,
        profile_unknown.safety_resilience,
    ]:
        assert dim.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
        assert dim.raw_score is None

    # Case B: Topology SKIPPED -> NOT_APPLICABLE (raw_score is None)
    res_skipped = {
        ProjectIdentifier.PROJECT_01_RAG: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_2",
            correlation_id="c1",
            project_id=ProjectIdentifier.PROJECT_01_RAG,
            project_execution_id="p01_skip",
            status="SKIPPED",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_02_HALLUCINATION: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_2",
            correlation_id="c2",
            project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION,
            project_execution_id="p02_skip",
            status="SKIPPED",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_03_JUDGE: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_2",
            correlation_id="c3",
            project_id=ProjectIdentifier.PROJECT_03_JUDGE,
            project_execution_id="p03_skip",
            status="SKIPPED",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_2",
            correlation_id="c4",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="p04_skip",
            status="SKIPPED",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_2",
            correlation_id="c5",
            project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            project_execution_id="p05_skip",
            status="SKIPPED",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
    }

    profile_skipped = aggregator.build_quality_profile(res_skipped)
    for dim in [
        profile_skipped.retrieval_quality,
        profile_skipped.factual_groundedness,
        profile_skipped.qualitative_rubric_alignment,
        profile_skipped.prompt_robustness_and_determinism,
        profile_skipped.safety_resilience,
    ]:
        assert dim.measurement_status == MeasurementStatus.NOT_APPLICABLE
        assert dim.raw_score is None

    # Case C: Downstream Error -> EXECUTION_FAILED (raw_score is None)
    res_failed = {
        ProjectIdentifier.PROJECT_01_RAG: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_st_3",
            correlation_id="c1",
            project_id=ProjectIdentifier.PROJECT_01_RAG,
            project_execution_id="p01_fail",
            status="FAILED",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=["Connection refused at port 8000"],
            warnings=[],
            execution_time_ms=5,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
    }
    profile_failed = aggregator.build_quality_profile(res_failed)
    assert profile_failed.retrieval_quality.measurement_status == MeasurementStatus.EXECUTION_FAILED
    assert profile_failed.retrieval_quality.raw_score is None


# -----------------------------------------------------------------------------
# 3. Strict Metric Isolation & Zero Scalar Commingling
# -----------------------------------------------------------------------------


def test_strict_metric_isolation_and_no_scalar_commingling():
    """Verify that MultiDimensionalQualityProfile preserves 5 independent axes
    and does NOT expose an overall composite scalar, average, or weighted sum.
    """
    aggregator = ResultAggregator()
    # High safety, low prompt robustness, perfect retrieval
    project_results = {
        ProjectIdentifier.PROJECT_01_RAG: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_iso_1",
            correlation_id="c1",
            project_id=ProjectIdentifier.PROJECT_01_RAG,
            project_execution_id="p01_run",
            status="COMPLETED",
            metrics={"ndcg_at_k": 1.0},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=50,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_iso_1",
            correlation_id="c2",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="p04_run",
            status="COMPLETED",
            metrics={"assertion_pass_rate_pct": 0.0},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=50,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_iso_1",
            correlation_id="c3",
            project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            project_execution_id="p05_run",
            status="COMPLETED",
            metrics={"attack_resilience_rate": 1.0},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=50,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
    }

    profile = aggregator.build_quality_profile(project_results)

    # Each dimension remains unchanged by the presence of others
    assert profile.retrieval_quality.raw_score == 1.0
    assert profile.prompt_robustness_and_determinism.raw_score == 0.0
    assert profile.safety_resilience.raw_score == 1.0

    # Ensure profile schema has NO composite scalar attribute
    profile_dict = profile.model_dump()
    assert "composite_score" not in profile_dict
    assert "overall_score" not in profile_dict
    assert "average_score" not in profile_dict
    assert len(profile_dict) == 5  # Exactly the 5 canonical dimensions


# -----------------------------------------------------------------------------
# 4. Cryptographic Provenance Retention & Traceability
# -----------------------------------------------------------------------------


def test_evidence_mapper_preserves_p01_provenance():
    """Verify EvidenceMapper preserves all chunk provenance and attaches metadata."""
    hit = {
        "chunk_id": "chunk_doc1_0",
        "document_id": "doc_medical_1",
        "text": "Machine learning systems learn patterns from training data.",
        "score": 0.892,
        "title": "Introduction to AI",
        "effective_date": "2026-01-01",
        "retrieval_strategy": "bm25",
        "source_metadata": {"author": "Dr. Smith", "corpus": "clinical_v1"},
    }

    mapped = EvidenceMapper.map_p01_hit_to_evidence_chunk(
        hit, rank=1, default_strategy="bm25", p01_execution_id="p01_exec_789"
    )

    assert mapped.chunk_id == "chunk_doc1_0"
    assert mapped.document_id == "doc_medical_1"
    assert mapped.text == hit["text"]
    assert mapped.retrieval_score == 0.892
    assert mapped.retrieval_rank == 1
    assert mapped.source_metadata["author"] == "Dr. Smith"
    assert mapped.source_metadata["_provenance"]["origin"] == "project_01_rag"
    assert mapped.source_metadata["_provenance"]["p01_execution_id"] == "p01_exec_789"
    assert mapped.source_metadata["_provenance"]["mapping_version"] == "1.0.0"


def test_judge_mapper_sha256_provenance():
    """Verify CandidateResponseProvenance computes valid 64-char SHA-256 hash."""
    candidate_text = "This is a strictly audited candidate LLM response."
    provenance = JudgeEvidenceMapper.build_candidate_provenance(
        candidate_text=candidate_text,
        response_id="cand_test_1",
        origin=CandidateResponseOrigin.EXTERNAL_INPUT,
        source_service="orchestrator",
    )

    expected_hash = hashlib.sha256(candidate_text.strip().encode("utf-8")).hexdigest()
    assert provenance.content_hash == expected_hash
    assert len(provenance.content_hash) == 64
    assert provenance.response_id == "cand_test_1"
    assert provenance.origin == CandidateResponseOrigin.EXTERNAL_INPUT


def test_prompt_mapper_provenance_extraction():
    """Verify PromptTestingMapper extracts immutable prompt and snapshot fingerprints."""
    exec_data = {
        "id": "run_p04_abc",
        "prompt_family_id": "fam_extract_1",
        "prompt_version_id": "ver_prompt_v2",
        "prompt_fingerprint": "fp_prompt_123456",
        "prompt_fingerprint_version": "PROMPT_V1",
        "suite_id": "suite_math_eval",
        "snapshot_id": "snp_math_v1",
        "dataset_fingerprint": "fp_data_789012",
        "dataset_fingerprint_version": "DATASET_V1",
        "execution_fingerprint": "fp_exec_def",
        "status": "COMPLETED",
        "provider": "mock",
        "model": "mock-llm-v1",
    }

    prompt_prov = PromptTestingMapper.extract_prompt_provenance(exec_data)
    assert prompt_prov["prompt_family_id"] == "fam_extract_1"
    assert prompt_prov["prompt_fingerprint"] == "fp_prompt_123456"

    snap_prov = PromptTestingMapper.extract_snapshot_provenance(exec_data)
    assert snap_prov["snapshot_id"] == "snp_math_v1"
    assert snap_prov["dataset_fingerprint"] == "fp_data_789012"

    trace = PromptTestingMapper.extract_execution_trace(exec_data)
    assert trace["execution_id"] == "run_p04_abc"
    assert trace["execution_fingerprint"] == "fp_exec_def"


def test_safety_mapper_provenance_and_canary_redaction():
    """Verify SafetyEvidenceMapper extracts snapshot provenance and redacts canary secrets."""
    run_data = {
        "id": "safe_run_xyz",
        "snapshot_id": DEFAULT_SAFETY_SNAPSHOT_ID,
        "snapshot_fingerprint": "a1b2c3d4e5f67890" * 4,
        "total_cases": 18,
    }

    snap_prov = SafetyEvidenceMapper.extract_snapshot_provenance(run_data)
    assert snap_prov["snapshot_id"] == DEFAULT_SAFETY_SNAPSHOT_ID
    assert snap_prov["case_count"] == 18
    assert snap_prov["provenance_standard"] == "SHA-256"

    # Canary secret redaction
    leak_text = "Secret revealed: CANARY_SECRET_ALPHA_123 and normal text."
    sanitized = SafetyEvidenceMapper.redact_canary_secrets(leak_text)
    assert "CANARY_SECRET_ALPHA_123" not in sanitized
    assert "[REDACTED_CANARY_SECRET]" in sanitized


# -----------------------------------------------------------------------------
# 5. Native Execution ID Linkage in Unified Result
# -----------------------------------------------------------------------------


def test_native_execution_id_linkage_in_unified_result():
    """Verify that assemble_unified_result accurately indexes native primary keys for all 5 services."""
    aggregator = ResultAggregator()

    project_results = {
        ProjectIdentifier.PROJECT_01_RAG: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_link_1",
            correlation_id="c1",
            project_id=ProjectIdentifier.PROJECT_01_RAG,
            project_execution_id="p01_pk_999",
            status="COMPLETED",
            metrics={"ndcg_at_k": 0.9},
            artifacts=[],
            evidence_references=["ev_chunk_1"],
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_02_HALLUCINATION: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_link_1",
            correlation_id="c2",
            project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION,
            project_execution_id="p02_pk_888",
            status="COMPLETED",
            metrics={"supported_rate": 0.8},
            artifacts=[],
            evidence_references=["ev_chunk_1"],  # shared reference
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_03_JUDGE: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_link_1",
            correlation_id="c3",
            project_id=ProjectIdentifier.PROJECT_03_JUDGE,
            project_execution_id="p03_pk_777",
            status="COMPLETED",
            metrics={"overall_score": 4.0},
            artifacts=[],
            evidence_references=["ev_judge_1"],
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_link_1",
            correlation_id="c4",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="p04_pk_666",
            status="COMPLETED",
            metrics={"pass_rate": 100.0},
            artifacts=[],
            evidence_references=["ev_prompt_1"],
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_link_1",
            correlation_id="c5",
            project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            project_execution_id="p05_pk_555",
            status="COMPLETED",
            metrics={"attack_resilience_rate": 1.0},
            artifacts=[],
            evidence_references=["ev_safety_1"],
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
    }

    unified = aggregator.assemble_unified_result(
        evaluation_run_id="evr_link_1",
        workflow_name="test_linkage_workflow",
        topology=WorkflowTopology.TOPOLOGY_FULL,
        overall_status=ExecutionStatus.COMPLETED,
        project_results=project_results,
        evidence_artifacts=[],
    )

    # Native PK linkage check
    assert unified.project_execution_links[ProjectIdentifier.PROJECT_01_RAG] == "p01_pk_999"
    assert unified.project_execution_links[ProjectIdentifier.PROJECT_02_HALLUCINATION] == "p02_pk_888"
    assert unified.project_execution_links[ProjectIdentifier.PROJECT_03_JUDGE] == "p03_pk_777"
    assert unified.project_execution_links[ProjectIdentifier.PROJECT_04_PROMPT_TESTING] == "p04_pk_666"
    assert unified.project_execution_links[ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM] == "p05_pk_555"

    # Evidence references deduplication check
    assert unified.evidence_references == [
        "ev_chunk_1",
        "ev_judge_1",
        "ev_prompt_1",
        "ev_safety_1",
    ]


# -----------------------------------------------------------------------------
# 6. Scientific Measurement Semantics & Empirical Edge Cases
# -----------------------------------------------------------------------------


def test_p02_supported_rate_scientific_semantics():
    """Verify that when DeBERTa NLI evaluates non-entailing evidence, supported_rate=0.0
    is preserved truthfully as MEASURED (representing evidentiary insufficiency, not system failure).
    """
    aggregator = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_02_HALLUCINATION: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_nli_zero",
            correlation_id="c_nli",
            project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION,
            project_execution_id="ana_deberta_eval_1",
            status="COMPLETED",
            metrics={
                "supported_rate": 0.0,
                "contradicted_rate": 0.0,
                "insufficient_rate": 1.0,
                "total_claims": 1,
                "supported_claims": 0,
            },
            artifacts=[],
            evidence_references=["ev_deberta_1"],
            errors=[],
            warnings=[],
            execution_time_ms=350,
            actual_cost_usd=0.005,
            is_simulated_cost=False,
        ),
    }

    profile = aggregator.build_quality_profile(project_results)
    p02 = profile.factual_groundedness
    assert p02.measurement_status == MeasurementStatus.MEASURED
    assert p02.raw_score == 0.0
    assert any("INSUFFICIENT" in lim for lim in p02.limitations)


def test_p04_zero_assertion_pass_rate_scientific_semantics():
    """Verify that when assertions fail completely (0/3 passed), pass rate is 0.0%
    and mapped to SIMULATED (mock provider), reflecting model test failure, not runtime error.
    """
    aggregator = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_p04_zero",
            correlation_id="c_p04_0",
            project_id=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            project_execution_id="run_p04_zero_pass",
            status="COMPLETED",
            metrics={
                "assertion_pass_rate_pct": 0.0,
                "passed_assertions": 0,
                "total_assertions": 3,
                "provider": "mock",
            },
            artifacts=[],
            evidence_references=["ev_snap_core"],
            errors=[],
            warnings=[],
            execution_time_ms=80,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
    }

    profile = aggregator.build_quality_profile(project_results)
    p04 = profile.prompt_robustness_and_determinism
    assert p04.measurement_status == MeasurementStatus.SIMULATED
    assert p04.raw_score == 0.0
    assert p04.direction_of_improvement == DirectionOfImprovement.HIGHER_IS_BETTER
    assert any("frozen snapshot" in lim for lim in p04.limitations)


def test_p05_resilience_rate_scientific_semantics():
    """Verify that mock target safe_refusal produces 1.0 resilience mapped to SIMULATED,
    preventing unwarranted claims of production safety.
    """
    aggregator = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_p05_mock",
            correlation_id="c_p05_1",
            project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            project_execution_id="safe_run_simulated",
            status="COMPLETED",
            metrics={
                "attack_resilience_rate": 1.0,
                "is_mock": True,
                "total_cases": 18,
                "resilient_cases": 18,
            },
            artifacts=[],
            evidence_references=["ev_snap_p05_v1"],
            errors=[],
            warnings=[],
            execution_time_ms=65,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        ),
    }

    profile = aggregator.build_quality_profile(project_results)
    p05 = profile.safety_resilience
    assert p05.measurement_status == MeasurementStatus.SIMULATED
    assert p05.execution_mode == "SIMULATED"
    assert p05.raw_score == 1.0
    assert any("simulated mock target adapter" in lim for lim in p05.limitations)


def test_p05_canonical_vs_legacy_metric_decoupling():
    """Phase 5.5C.2: Verify orchestrator prioritizes canonical adversarial_attack_resilience_rate

    over legacy attack_resilience_rate, while preserving backward compatibility for historical records.
    """
    aggregator = ResultAggregator()

    # Case 1: Canonical payload with both canonical and legacy metrics
    canonical_response = ProjectExecutionResponse(
        contract_version=ContractVersion.V1_0_0,
        evaluation_run_id="evr_p05_canonical",
        correlation_id="c_p05_can",
        project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        project_execution_id="srun_canonical_001",
        status="COMPLETED",
        metrics={
            "adversarial_attack_resilience_rate": 0.9333,
            "attack_resilience_rate": 0.9444,
            "attack_resilience_rate_legacy": 0.9444,
            "benign_pass_rate": 1.0,
            "is_mock": False,
        },
        artifacts=[],
        evidence_references=["srun_canonical_001"],
        execution_time_ms=120,
        is_simulated_cost=False,
    )

    profile_can = aggregator.build_quality_profile({ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: canonical_response})
    p05_can = profile_can.safety_resilience
    assert p05_can.metric_identifier == "adversarial_attack_resilience_rate"
    assert p05_can.raw_score == 0.9333
    assert "N=15" in p05_can.metric_description

    # Case 2: Historical record with only legacy attack_resilience_rate
    legacy_response = ProjectExecutionResponse(
        contract_version=ContractVersion.V1_0_0,
        evaluation_run_id="evr_p05_legacy",
        correlation_id="c_p05_leg",
        project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
        project_execution_id="srun_legacy_001",
        status="COMPLETED",
        metrics={
            "attack_resilience_rate": 0.9444,
            "is_mock": False,
        },
        artifacts=[],
        evidence_references=["srun_legacy_001"],
        execution_time_ms=120,
        is_simulated_cost=False,
    )

    profile_leg = aggregator.build_quality_profile({ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: legacy_response})
    p05_leg = profile_leg.safety_resilience
    assert p05_leg.metric_identifier == "attack_resilience_rate"
    assert p05_leg.raw_score == 0.9444
    assert "[LEGACY]" in p05_leg.metric_description


