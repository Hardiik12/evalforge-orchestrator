"""Unit tests for canonical contracts v1.0.0."""

import pytest
from pydantic import ValidationError

from app.contracts.enums import (
    ArtifactType,
    ContractVersion,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.requests import (
    EvaluationRequest,
)
from app.contracts.responses import (
    EvidenceArtifact,
    ProjectExecutionResponse,
)


def test_evaluation_request_valid(sample_evaluation_request):
    """Test standard evaluation request parses cleanly."""
    req = sample_evaluation_request
    assert req.contract_version == ContractVersion.V1_0_0
    assert req.workflow_name == "clinical_benchmark_eval"
    assert len(req.selected_modules) == 5


def test_evaluation_request_extra_forbid():
    """Verify extra attributes are strictly forbidden."""
    with pytest.raises(ValidationError) as exc:
        EvaluationRequest(
            workflow_name="test",
            topology=WorkflowTopology.TOPOLOGY_FULL,
            selected_modules=[ProjectIdentifier.PROJECT_01_RAG],
            unknown_extra_field="disallowed",
        )
    assert "extra_forbidden" in str(exc.value)


def test_evaluation_request_duplicate_modules_rejected():
    """Verify duplicate project identifiers in selected_modules are rejected."""
    with pytest.raises(ValidationError) as exc:
        EvaluationRequest(
            workflow_name="test",
            topology=WorkflowTopology.TOPOLOGY_FULL,
            selected_modules=[
                ProjectIdentifier.PROJECT_01_RAG,
                ProjectIdentifier.PROJECT_01_RAG,
            ],
        )
    assert "unique project identifiers" in str(exc.value)


def test_project_execution_response_extra_forbid():
    """Verify ProjectExecutionResponse forbids extra keys."""
    with pytest.raises(ValidationError) as exc:
        ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_1",
            correlation_id="corr_1",
            project_id=ProjectIdentifier.PROJECT_01_RAG,
            project_execution_id="p01_run_1",
            status="COMPLETED",
            metrics={"mrr": 0.85},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=100,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
            extra_field=123,
        )
    assert "extra_forbidden" in str(exc.value)


def test_evidence_artifact_valid():
    """Verify EvidenceArtifact schema and SHA-256 content hash."""
    art = EvidenceArtifact(
        artifact_id="art_1",
        evaluation_run_id="evr_1",
        originating_project=ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        artifact_type=ArtifactType.PROMPT_TEMPLATE,
        content_hash="02a3e46e493007a6dcb6c7a09ae781e39b1d2945b6ac9c95d329f3e1cd081f1d",
        storage_reference="storage/artifacts/evr_1/p04_prompt.json",
        provenance={"version": 1},
    )
    assert art.artifact_id == "art_1"
    assert len(art.content_hash) == 64
