"""High-level Orchestration Service coordinating evaluation lifecycles."""

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import (
    DispatchOutcomeStatus,
    EvaluationEventType,
    ExecutionStatus,
    ProjectIdentifier,
    StepStatus,
    WorkflowTopology,
)
from app.contracts.requests import EvaluationRequest
from app.contracts.responses import (
    EvidenceArtifact,
    ProjectExecutionResponse,
    UnifiedEvaluationResult,
)
from app.core.logging import logger
from app.core.security import compute_payload_hash
from app.models.orchestration import (
    DispatchRecord,
    EvaluationRun,
    EvidenceArtifactModel,
    WorkflowStep,
)
from app.repositories.artifact_repo import ArtifactRepository
from app.repositories.dispatch_repo import DispatchRepository
from app.repositories.evaluation_run_repo import EvaluationRunRepository
from app.repositories.event_repo import EvaluationEventRepository
from app.repositories.idempotency_repo import IdempotencyRepository
from app.repositories.service_link_repo import ServiceExecutionLinkRepository
from app.repositories.workflow_step_repo import WorkflowStepRepository
from app.services.aggregation.aggregator import ResultAggregator
from app.services.dispatch.dispatcher import StepDispatcher
from app.services.orchestration.state_machine import (
    validate_run_transition,
)


class IdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused with a conflicting payload."""

    def __init__(self, key: str, existing_run_id: str) -> None:
        super().__init__(
            f"Idempotency key '{key}' was previously used with a different request payload."
        )
        self.key = key
        self.existing_run_id = existing_run_id


class OrchestrationService:
    """Core orchestration service coordinating multi-stage evaluation lifecycles."""

    def __init__(
        self,
        session: AsyncSession,
        dispatcher: StepDispatcher | None = None,
        aggregator: ResultAggregator | None = None,
    ) -> None:
        self.session = session
        self.run_repo = EvaluationRunRepository(session)
        self.link_repo = ServiceExecutionLinkRepository(session)
        self.step_repo = WorkflowStepRepository(session)
        self.artifact_repo = ArtifactRepository(session)
        self.idemp_repo = IdempotencyRepository(session)
        self.dispatch_repo = DispatchRepository(session)
        self.event_repo = EvaluationEventRepository(session)
        self.dispatcher = dispatcher or StepDispatcher(
            step_repo=self.step_repo,
            link_repo=self.link_repo,
            dispatch_repo=self.dispatch_repo,
            event_repo=self.event_repo,
        )
        self.aggregator = aggregator or ResultAggregator()

    def _canonical_fingerprint(self, request: EvaluationRequest) -> str:
        """Compute deterministic SHA-256 fingerprint of request payload."""
        data = request.model_dump(exclude={"evaluation_run_id", "idempotency_key"}, mode="json")
        canonical_str = json.dumps(data, sort_keys=True)
        return compute_payload_hash(canonical_str)

    async def create_evaluation_run(
        self,
        request: EvaluationRequest,
        idempotency_key: str | None = None,
    ) -> tuple[EvaluationRun, bool]:
        """Create a new evaluation run or return existing idempotent run.

        Atomically creates:
        1. EvaluationRun
        2. IdempotencyRecord (if key provided)
        3. WorkflowSteps
        4. DispatchRecords (durable queue items)
        5. EvaluationEvent (RUN_CREATED)

        Returns: (run, is_created)
        """
        fingerprint = self._canonical_fingerprint(request)
        client_key = idempotency_key or request.idempotency_key

        # 1. Check existing dedicated IdempotencyRecord
        if client_key:
            existing_idemp = await self.idemp_repo.get_by_key(client_key, load_run=True)
            if existing_idemp:
                if existing_idemp.request_fingerprint != fingerprint:
                    raise IdempotencyConflictError(client_key, existing_idemp.evaluation_run_id)
                logger.info(
                    "Idempotent hit on key '%s'. Returning existing run %s",
                    client_key, existing_idemp.evaluation_run_id,
                )
                return existing_idemp.evaluation_run, False

        # 2. Check existing run by fingerprint (if no key or key not yet registered)
        if not client_key:
            existing_run = await self.run_repo.get_by_fingerprint(fingerprint)
            if existing_run:
                logger.info(
                    "Idempotent hit for fingerprint %s. Returning existing run %s",
                    fingerprint, existing_run.id,
                )
                return existing_run, False

        # 3. Create run and child records atomically
        run_id = request.evaluation_run_id or f"evr_{uuid.uuid4().hex}"
        now = datetime.now(UTC)

        config_dict = request.model_dump(mode="json")
        if client_key:
            config_dict.setdefault("metadata", {})["idempotency_key"] = client_key

        run = EvaluationRun(
            id=run_id,
            workflow_type=request.topology.value,
            status=ExecutionStatus.QUEUED.value,
            request_fingerprint=fingerprint,
            contract_version=request.contract_version.value,
            configuration=config_dict,
            created_at=now,
        )

        try:
            await self.run_repo.create(run)

            # Insert dedicated IdempotencyRecord
            if client_key:
                await self.idemp_repo.create(
                    record_id=f"idm_{uuid.uuid4().hex[:16]}",
                    idempotency_key=client_key,
                    request_fingerprint=fingerprint,
                    evaluation_run_id=run_id,
                )

            # Insert WorkflowSteps and durable DispatchRecords in same transaction
            for mod in request.selected_modules:
                step_id = f"stp_{uuid.uuid4().hex[:16]}"
                step = WorkflowStep(
                    id=step_id,
                    evaluation_run_id=run_id,
                    project_id=mod.value,
                    step_name=f"execute_{mod.value}",
                    status=StepStatus.PENDING.value,
                    created_at=now,
                )
                await self.step_repo.create(step)

                # Persist durable dispatch record
                dispatch_key = f"dsp_{run_id}_{mod.value}"
                dispatch = DispatchRecord(
                    id=f"dsp_{uuid.uuid4().hex[:16]}",
                    evaluation_run_id=run_id,
                    workflow_step_id=step_id,
                    dispatch_key=dispatch_key,
                    payload_hash=fingerprint,
                    dispatch_status=DispatchOutcomeStatus.NOT_DISPATCHED.value,
                    attempt_count=0,
                    next_attempt_at=now,
                    created_at=now,
                    updated_at=now,
                )
                await self.dispatch_repo.create(dispatch)

            # Insert audit event
            await self.event_repo.record_event(
                evaluation_run_id=run_id,
                event_type=EvaluationEventType.RUN_CREATED.value,
                payload={"workflow_type": request.topology.value, "modules": [m.value for m in request.selected_modules]},
            )

            await self.session.commit()
            logger.info("Created evaluation run %s with %d steps and dispatch records", run_id, len(request.selected_modules))
            return run, True

        except IntegrityError as exc:
            # Handle concurrent race condition on idempotency key
            await self.session.rollback()
            if client_key:
                existing_idemp = await self.idemp_repo.get_by_key(client_key, load_run=True)
                if existing_idemp:
                    if existing_idemp.request_fingerprint != fingerprint:
                        raise IdempotencyConflictError(client_key, existing_idemp.evaluation_run_id) from exc
                    return existing_idemp.evaluation_run, False
            raise

    async def execute_workflow(self, run_id: str) -> UnifiedEvaluationResult:
        """Execute all steps in the DAG, record results, and aggregate quality profile."""
        run = await self.run_repo.get_by_id(run_id, load_relations=True)
        if not run:
            raise ValueError(f"Evaluation run {run_id} not found")

        validate_run_transition(run.status, ExecutionStatus.RUNNING)
        now = datetime.now(UTC)
        await self.run_repo.update_status(run_id, ExecutionStatus.RUNNING.value, started_at=now)
        await self.event_repo.record_event(
            evaluation_run_id=run_id,
            event_type="RUN_STARTED",
            payload={"status": ExecutionStatus.RUNNING.value},
        )
        await self.session.commit()

        project_results: dict[str, ProjectExecutionResponse] = {}
        has_failures = False

        # Execute steps in sequence / DAG order
        for step in run.workflow_steps:
            # Check if run was cancelled in flight
            current_run = await self.run_repo.get_by_id(run_id)
            if current_run and current_run.status == ExecutionStatus.CANCELLED.value:
                logger.info("Run %s cancelled during execution. Aborting remaining steps.", run_id)
                break

            step_payload = run.configuration
            step_res = await self.dispatcher.dispatch_step(
                step=step,
                payload=step_payload,
                upstream_results=project_results,
            )
            project_results[step.project_id] = step_res

            # Persist any produced evidence artifacts
            if step_res.artifacts:
                for art in step_res.artifacts:
                    art_type = art.get("artifact_type", "EVALUATION_OUTPUT")
                    art_id = f"art_{uuid.uuid4().hex[:16]}"
                    art_model = EvidenceArtifactModel(
                        id=art_id,
                        evaluation_run_id=run_id,
                        originating_project=step.project_id,
                        artifact_type=art_type,
                        content_hash=uuid.uuid4().hex,
                        schema_version="1.0.0",
                        storage_reference=f"mem://{run_id}/{step.project_id}/{art_type.lower()}",
                        provenance={
                            "step_id": step.id,
                            "project_execution_id": step_res.project_execution_id,
                        },
                        created_at=datetime.now(UTC),
                    )
                    await self.artifact_repo.create(art_model)

            if step_res.status in ("FAILED", "OUTCOME_UNKNOWN"):
                has_failures = True

        # Transition to AGGREGATING
        await self.run_repo.update_status(run_id, ExecutionStatus.AGGREGATING.value)
        await self.event_repo.record_event(
            evaluation_run_id=run_id,
            event_type=EvaluationEventType.RUN_AGGREGATING.value,
            payload={"project_statuses": {p: r.status for p, r in project_results.items()}},
        )
        await self.session.commit()

        # Build quality profile and canonical result
        terminal_status = (
            ExecutionStatus.COMPLETED_WITH_FAILURES if has_failures else ExecutionStatus.COMPLETED
        )
        completed_at = datetime.now(UTC)

        db_artifacts = await self.artifact_repo.list_by_evaluation_run_id(run_id)
        evidence_artifacts = [
            EvidenceArtifact(
                artifact_id=f"art_{a.id}",
                evaluation_run_id=run_id,
                originating_project=ProjectIdentifier(a.originating_project),
                artifact_type=a.artifact_type,
                content_hash=a.content_hash,
                schema_version=a.schema_version,
                storage_reference=a.storage_reference,
                provenance=a.provenance,
                created_at=a.created_at.isoformat(),
            )
            for a in db_artifacts
        ]

        run_limitations: list[str] = []
        p05_result = project_results.get(ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM)
        if p05_result and p05_result.is_simulated_cost:
            run_limitations.append(
                "Project 05 executed in simulated mode; live safety verification was not performed."
            )

        unified_result = self.aggregator.assemble_unified_result(
            evaluation_run_id=run.id,
            workflow_name=run.configuration.get("workflow_name", "evaluation_workflow"),
            topology=WorkflowTopology(run.workflow_type),
            overall_status=terminal_status,
            project_results=project_results,
            evidence_artifacts=evidence_artifacts,
            total_cases=1,
            total_tokens=sum(
                int(res.metrics.get("tokens", res.metrics.get("total_tokens", 0)) or 0)
                for res in project_results.values()
            ),
            total_cost_usd=sum(res.actual_cost_usd for res in project_results.values()),
            is_simulated_cost=all(res.is_simulated_cost for res in project_results.values()),
            limitations=run_limitations,
            created_at=run.created_at.isoformat(),
            completed_at=completed_at.isoformat(),
        )

        await self.run_repo.update_status(
            run_id,
            terminal_status.value,
            completed_at=completed_at,
        )
        await self.event_repo.record_event(
            evaluation_run_id=run_id,
            event_type=EvaluationEventType.RUN_COMPLETED.value,
            payload={"terminal_status": terminal_status.value, "total_cost_usd": unified_result.total_cost_usd},
        )
        await self.session.commit()
        logger.info("Run %s completed with status %s", run_id, terminal_status.value)
        return unified_result

    async def cancel_run(self, run_id: str) -> EvaluationRun:
        """Cancel an evaluation run with dual-state semantics."""
        run = await self.run_repo.get_by_id(run_id, load_relations=True)
        if not run:
            raise ValueError(f"Evaluation run {run_id} not found")

        validate_run_transition(run.status, ExecutionStatus.CANCELLED)
        now = datetime.now(UTC)

        # Mark all pending/running steps as CANCELLED
        for step in run.workflow_steps:
            if step.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
                await self.step_repo.update_step(
                    step.id,
                    status=StepStatus.CANCELLED.value,
                    completed_at=now,
                )

        await self.run_repo.update_status(
            run_id,
            status=ExecutionStatus.CANCELLED.value,
            completed_at=now,
            failure_reason="Cancelled by user or client request",
        )
        await self.event_repo.record_event(
            evaluation_run_id=run_id,
            event_type=EvaluationEventType.RUN_CANCELLED.value,
            payload={"reason": "Cancelled by user or client request"},
        )
        await self.session.commit()
        logger.info("Run %s successfully cancelled", run_id)
        return run

    async def get_run_details(self, run_id: str) -> EvaluationRun | None:
        """Fetch run with all links and steps."""
        return await self.run_repo.get_by_id(run_id, load_relations=True)

    async def get_run_steps(self, run_id: str) -> list[WorkflowStep]:
        """Fetch all steps for an evaluation run."""
        return await self.step_repo.list_for_run(run_id)

    async def get_run_events(self, run_id: str):
        """Fetch chronological audit event history for an evaluation run."""
        return await self.event_repo.list_for_run(run_id)

    async def get_run_dispatches(self, run_id: str) -> list[DispatchRecord]:
        """Fetch all dispatch records for an evaluation run."""
        return await self.dispatch_repo.list_for_run(run_id)

    async def list_runs(self, limit: int = 50, offset: int = 0) -> list[EvaluationRun]:
        """List historical runs."""
        return await self.run_repo.list_runs(limit=limit, offset=offset)
