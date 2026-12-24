"""Evaluation workflow endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from app.api.v1.deps import get_orchestrator_service
from app.contracts.requests import EvaluationRequest
from app.contracts.responses import UnifiedEvaluationResult
from app.services.orchestration.orchestrator_service import (
    IdempotencyConflictError,
    OrchestrationService,
)
from app.services.orchestration.state_machine import InvalidStateTransitionError

router = APIRouter()


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create or retrieve evaluation workflow run",
)
async def create_evaluation_run(
    request: EvaluationRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> dict[str, Any]:
    """Create a new evaluation run or return existing idempotent run."""
    try:
        run, is_created = await service.create_evaluation_run(
            request=request,
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error_code": "IDEMPOTENCY_PAYLOAD_CONFLICT",
                "message": str(exc),
                "idempotency_key": exc.key,
                "existing_evaluation_run_id": exc.existing_run_id,
            },
        ) from exc

    if not is_created:
        response.status_code = status.HTTP_200_OK

    return {
        "evaluation_run_id": run.id,
        "workflow_name": run.configuration.get("workflow_name"),
        "topology": run.workflow_type,
        "status": run.status,
        "contract_version": run.contract_version,
        "created_at": run.created_at.isoformat(),
        "is_idempotent_replay": not is_created,
    }


@router.post(
    "/{evaluation_run_id}/execute",
    response_model=UnifiedEvaluationResult,
    summary="Execute evaluation run workflow DAG",
)
async def execute_evaluation_run(
    evaluation_run_id: str,
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> UnifiedEvaluationResult:
    """Execute all steps in the evaluation run DAG."""
    try:
        return await service.execute_workflow(evaluation_run_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/{evaluation_run_id}",
    summary="Get evaluation run status and details",
)
async def get_evaluation_run(
    evaluation_run_id: str,
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> dict[str, Any]:
    """Fetch evaluation run details, status, timestamps, and service links."""
    run = await service.get_run_details(evaluation_run_id)
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {evaluation_run_id} not found")

    return {
        "evaluation_run_id": run.id,
        "workflow_name": run.configuration.get("workflow_name"),
        "topology": run.workflow_type,
        "status": run.status,
        "contract_version": run.contract_version,
        "request_fingerprint": run.request_fingerprint,
        "failure_reason": run.failure_reason,
        "created_at": run.created_at.isoformat(),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "service_links": [
            {
                "id": link.id,
                "project_id": link.project_id,
                "project_execution_id": link.project_execution_id,
                "status": link.status,
                "correlation_id": link.correlation_id,
                "started_at": link.started_at.isoformat(),
                "completed_at": link.completed_at.isoformat() if link.completed_at else None,
            }
            for link in run.service_links
        ],
        "workflow_steps": [
            {
                "id": step.id,
                "project_id": step.project_id,
                "step_name": step.step_name,
                "status": step.status,
                "attempt_count": step.attempt_count,
                "output_reference": step.output_reference,
                "error_code": step.error_code,
            }
            for step in run.workflow_steps
        ],
    }


@router.get(
    "/{evaluation_run_id}/summary",
    response_model=UnifiedEvaluationResult,
    summary="Get aggregated quality profile and summary result",
)
async def get_evaluation_summary(
    evaluation_run_id: str,
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> UnifiedEvaluationResult:
    """Fetch completed quality profile and aggregated result."""
    run = await service.get_run_details(evaluation_run_id)
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {evaluation_run_id} not found")

    # Build response from execution links and steps
    from app.contracts.enums import ExecutionStatus, ProjectIdentifier, WorkflowTopology
    from app.contracts.responses import EvidenceArtifact, ProjectExecutionResponse

    project_results: dict[str, ProjectExecutionResponse] = {}
    for link in run.service_links:
        project_results[link.project_id] = ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id=run.id,
            correlation_id=link.correlation_id,
            project_id=ProjectIdentifier(link.project_id),
            project_execution_id=link.project_execution_id,
            status="COMPLETED" if link.status == "COMPLETED" else "FAILED",
            metrics={},
            artifacts=[],
            evidence_references=[link.project_execution_id],
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )

    evidence_artifacts = [
        EvidenceArtifact(
            artifact_id=f"art_{a.id}",
            evaluation_run_id=run.id,
            originating_project=ProjectIdentifier(a.originating_project),
            artifact_type=a.artifact_type,
            content_hash=a.content_hash,
            schema_version=a.schema_version,
            storage_reference=a.storage_reference,
            provenance=a.provenance,
            created_at=a.created_at.isoformat(),
        )
        for a in run.artifacts
    ]

    return service.aggregator.assemble_unified_result(
        evaluation_run_id=run.id,
        workflow_name=run.configuration.get("workflow_name", "evaluation_workflow"),
        topology=WorkflowTopology(run.workflow_type),
        overall_status=ExecutionStatus(run.status),
        project_results=project_results,
        evidence_artifacts=evidence_artifacts,
        created_at=run.created_at.isoformat(),
        completed_at=run.completed_at.isoformat() if run.completed_at else None,
    )


@router.get(
    "/{evaluation_run_id}/steps",
    summary="Get workflow steps for evaluation run",
)
async def get_evaluation_steps(
    evaluation_run_id: str,
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> list[dict[str, Any]]:
    """Fetch all workflow steps for an evaluation run."""
    run = await service.get_run_details(evaluation_run_id)
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {evaluation_run_id} not found")
    steps = await service.get_run_steps(evaluation_run_id)
    return [
        {
            "id": s.id,
            "project_id": s.project_id,
            "step_name": s.step_name,
            "status": s.status,
            "attempt_count": s.attempt_count,
            "input_reference": s.input_reference,
            "output_reference": s.output_reference,
            "error_code": s.error_code,
            "created_at": s.created_at.isoformat(),
            "completed_at": s.completed_at.isoformat() if s.completed_at else None,
        }
        for s in steps
    ]


@router.get(
    "/{evaluation_run_id}/events",
    summary="Get chronological audit event log for evaluation run",
)
async def get_evaluation_events(
    evaluation_run_id: str,
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> list[dict[str, Any]]:
    """Fetch all audit events for an evaluation run."""
    run = await service.get_run_details(evaluation_run_id)
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {evaluation_run_id} not found")
    events = await service.get_run_events(evaluation_run_id)
    return [
        {
            "id": e.id,
            "evaluation_run_id": e.evaluation_run_id,
            "event_type": e.event_type,
            "payload": e.payload,
            "created_at": e.created_at.isoformat(),
        }
        for e in events
    ]


@router.get(
    "/{evaluation_run_id}/projects",
    summary="Get project execution links for evaluation run",
)
async def get_evaluation_projects(
    evaluation_run_id: str,
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> list[dict[str, Any]]:
    """Fetch downstream project links and correlation IDs."""
    run = await service.get_run_details(evaluation_run_id)
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {evaluation_run_id} not found")
    return [
        {
            "id": link.id,
            "project_id": link.project_id,
            "project_execution_id": link.project_execution_id,
            "status": link.status,
            "correlation_id": link.correlation_id,
            "started_at": link.started_at.isoformat(),
            "completed_at": link.completed_at.isoformat() if link.completed_at else None,
        }
        for link in run.service_links
    ]


@router.post(
    "/{evaluation_run_id}/cancel",
    summary="Cancel evaluation run",
)
async def cancel_evaluation_run(
    evaluation_run_id: str,
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> dict[str, Any]:
    """Request run cancellation."""
    try:
        run = await service.cancel_run(evaluation_run_id)
        return {
            "evaluation_run_id": run.id,
            "status": run.status,
            "message": "Evaluation run cancelled successfully",
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        }
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get(
    "",
    summary="List historical evaluation runs",
)
async def list_evaluation_runs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: OrchestrationService = Depends(get_orchestrator_service),
) -> list[dict[str, Any]]:
    """List historical evaluation runs."""
    runs = await service.list_runs(limit=limit, offset=offset)
    return [
        {
            "evaluation_run_id": r.id,
            "workflow_name": r.configuration.get("workflow_name"),
            "topology": r.workflow_type,
            "status": r.status,
            "contract_version": r.contract_version,
            "created_at": r.created_at.isoformat(),
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        }
        for r in runs
    ]
