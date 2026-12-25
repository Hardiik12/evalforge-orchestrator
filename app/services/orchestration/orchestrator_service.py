"""High-level Orchestration Service coordinating evaluation lifecycles."""

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.p05_client import P05SafetyRedTeamClient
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
    ServiceExecutionLink,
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
from app.services.orchestration.dag import topological_sort_steps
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
        cancelled_in_flight = False
        timed_out_in_flight = False
        run_timeout_s = float(run.configuration.get("timeout_seconds", 300.0) or 300.0)
        deadline = time.monotonic() + run_timeout_s

        async def _fresh_run_status() -> str:
            res = await self.session.execute(
                select(EvaluationRun.status).where(EvaluationRun.id == run_id)
            )
            return res.scalar_one_or_none() or run.status

        # Execute steps in topological DAG order with cancellation and global timeout checks
        steps = topological_sort_steps(list(run.workflow_steps), topology=run.workflow_type)
        for idx, step in enumerate(steps):
            # Re-read DB status bypassing ORM identity cache to prevent in-flight cancel races
            if await _fresh_run_status() == ExecutionStatus.CANCELLED.value:
                logger.info("Run %s cancelled during execution. Aborting remaining steps.", run_id)
                cancelled_in_flight = True
                break

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out_in_flight = True
                await self._mark_remaining_steps_timed_out(steps[idx:], run_id)
                break

            step_payload = run.configuration
            try:
                step_res = await asyncio.wait_for(
                    self.dispatcher.dispatch_step(
                        step=step,
                        payload=step_payload,
                        upstream_results=project_results,
                    ),
                    timeout=remaining,
                )
            except TimeoutError:
                logger.warning(
                    "Run %s exceeded global timeout %.2fs during step %s (%s).",
                    run_id, run_timeout_s, step.step_name, step.project_id,
                )
                timed_out_in_flight = True
                timeout_msg = (
                    f"Workflow exceeded global timeout of {run_timeout_s:.1f}s during "
                    f"{step.project_id}; downstream outcome may be ambiguous."
                )
                await self.session.execute(
                    update(ServiceExecutionLink)
                    .where(
                        and_(
                            ServiceExecutionLink.evaluation_run_id == run_id,
                            ServiceExecutionLink.project_id == step.project_id,
                            ServiceExecutionLink.status == "RUNNING",
                        )
                    )
                    .values(status="OUTCOME_UNKNOWN", completed_at=datetime.now(UTC))
                )
                await self.step_repo.update_step(
                    step.id,
                    status=StepStatus.OUTCOME_UNKNOWN.value,
                    error_code="WORKFLOW_TIMEOUT",
                    completed_at=datetime.now(UTC),
                    result_status="OUTCOME_UNKNOWN",
                    result_metrics={},
                    evidence_references=[],
                    errors=[timeout_msg],
                    warnings=["Downstream execution may still be running; blind retry suppressed."],
                    execution_time_ms=0,
                    actual_cost_usd=0.0,
                    is_simulated_cost=True,
                )
                dsp = await self.dispatch_repo.get_by_key(f"dsp_{run_id}_{step.project_id}")
                if dsp:
                    await self.dispatch_repo.update_status(
                        dsp.id,
                        dispatch_status=DispatchOutcomeStatus.OUTCOME_UNKNOWN.value,
                        last_error_code="WORKFLOW_TIMEOUT",
                    )
                await self.event_repo.record_event(
                    evaluation_run_id=run_id,
                    event_type=EvaluationEventType.DISPATCH_OUTCOME_UNKNOWN.value,
                    payload={"step_id": step.id, "project_id": step.project_id, "reason": "WORKFLOW_TIMEOUT"},
                )
                project_results[step.project_id] = ProjectExecutionResponse(
                    contract_version="1.0.0",
                    evaluation_run_id=run_id,
                    correlation_id=f"timeout_{step.id}",
                    project_id=ProjectIdentifier(step.project_id),
                    project_execution_id=f"timeout_{step.id}",
                    status="OUTCOME_UNKNOWN",
                    metrics={},
                    artifacts=[],
                    evidence_references=[],
                    errors=[timeout_msg],
                    warnings=["Downstream execution may still be running; blind retry suppressed."],
                    execution_time_ms=0,
                    actual_cost_usd=0.0,
                    is_simulated_cost=True,
                )
                await self._mark_remaining_steps_timed_out(steps[idx + 1:], run_id)
                break

            project_results[step.project_id] = step_res

            # Persist any produced evidence artifacts with deterministic SHA-256 content hashes
            if step_res.artifacts:
                for art in step_res.artifacts:
                    art_type = art.get("artifact_type", "EVALUATION_OUTPUT")
                    art_id = f"art_{uuid.uuid4().hex[:16]}"
                    canonical_art = json.dumps(art, sort_keys=True, default=str)
                    art_model = EvidenceArtifactModel(
                        id=art_id,
                        evaluation_run_id=run_id,
                        originating_project=step.project_id,
                        artifact_type=art_type,
                        content_hash=compute_payload_hash(canonical_art),
                        schema_version="1.0.0",
                        storage_reference=f"mem://{run_id}/{step.project_id}/{art_type.lower()}",
                        provenance={
                            "step_id": step.id,
                            "project_execution_id": step_res.project_execution_id,
                        },
                        created_at=datetime.now(UTC),
                    )
                    await self.artifact_repo.create(art_model)

            if step_res.status in ("FAILED", "OUTCOME_UNKNOWN", "COMPLETED_WITH_FAILURES"):
                has_failures = True

            # Check again immediately after step finishes in case cancel arrived mid-step
            if await _fresh_run_status() == ExecutionStatus.CANCELLED.value:
                logger.info("Run %s was cancelled while step %s ran. Preserving CANCELLED state.", run_id, step.id)
                cancelled_in_flight = True
                break

        completed_at = datetime.now(UTC)

        # Build artifacts list for return payload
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
        p03_result = project_results.get(ProjectIdentifier.PROJECT_03_JUDGE)
        if p03_result and p03_result.is_simulated_cost:
            run_limitations.append(
                "Project 03 executed in simulated mode; live LLM judge evaluation was not performed."
            )
        p05_result = project_results.get(ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM)
        if p05_result and p05_result.is_simulated_cost:
            run_limitations.append(
                "Project 05 executed in simulated mode; live safety verification was not performed."
            )

        if cancelled_in_flight:
            run_limitations.append("Workflow run was cancelled during execution; remaining steps were aborted.")
            return self.aggregator.assemble_unified_result(
                evaluation_run_id=run.id,
                workflow_name=run.configuration.get("workflow_name", "evaluation_workflow"),
                topology=WorkflowTopology(run.workflow_type),
                overall_status=ExecutionStatus.CANCELLED,
                project_results=project_results,
                evidence_artifacts=evidence_artifacts,
                total_cases=1,
                total_tokens=sum(
                    int(res.metrics.get("tokens", res.metrics.get("total_tokens", 0)) or 0)
                    for res in project_results.values()
                ),
                total_cost_usd=sum(res.actual_cost_usd for res in project_results.values()),
                is_simulated_cost=all(res.is_simulated_cost for res in project_results.values()) if project_results else True,
                limitations=run_limitations,
                created_at=run.created_at.isoformat(),
                completed_at=completed_at.isoformat(),
            )

        if timed_out_in_flight:
            run_limitations.append(f"Workflow exceeded configured timeout_seconds ({run_timeout_s:.1f}s).")
            validate_run_transition(ExecutionStatus.RUNNING, ExecutionStatus.TIMED_OUT)
            await self.run_repo.update_status(
                run_id,
                ExecutionStatus.TIMED_OUT.value,
                completed_at=completed_at,
                failure_reason=f"Global workflow timeout after {run_timeout_s:.1f}s",
            )
            await self.event_repo.record_event(
                evaluation_run_id=run_id,
                event_type=EvaluationEventType.RUN_TIMED_OUT.value,
                payload={"timeout_seconds": run_timeout_s},
            )
            await self.session.commit()
            return self.aggregator.assemble_unified_result(
                evaluation_run_id=run.id,
                workflow_name=run.configuration.get("workflow_name", "evaluation_workflow"),
                topology=WorkflowTopology(run.workflow_type),
                overall_status=ExecutionStatus.TIMED_OUT,
                project_results=project_results,
                evidence_artifacts=evidence_artifacts,
                total_cases=1,
                total_tokens=sum(
                    int(res.metrics.get("tokens", res.metrics.get("total_tokens", 0)) or 0)
                    for res in project_results.values()
                ),
                total_cost_usd=sum(res.actual_cost_usd for res in project_results.values()),
                is_simulated_cost=all(res.is_simulated_cost for res in project_results.values()) if project_results else True,
                limitations=run_limitations,
                created_at=run.created_at.isoformat(),
                completed_at=completed_at.isoformat(),
            )

        # Transition to AGGREGATING only when not cancelled or timed out
        validate_run_transition(ExecutionStatus.RUNNING, ExecutionStatus.AGGREGATING)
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

        validate_run_transition(ExecutionStatus.AGGREGATING, terminal_status)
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

    async def _mark_remaining_steps_timed_out(self, remaining_steps: list[WorkflowStep], run_id: str) -> None:
        now = datetime.now(UTC)
        for rem in remaining_steps:
            if rem.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
                await self.step_repo.update_step(
                    rem.id,
                    status=StepStatus.SKIPPED.value,
                    error_code="WORKFLOW_TIMEOUT",
                    completed_at=now,
                    result_status="SKIPPED",
                    result_metrics={},
                    evidence_references=[],
                    errors=["Skipped because workflow global timeout expired."],
                    warnings=[],
                    execution_time_ms=0,
                    actual_cost_usd=0.0,
                    is_simulated_cost=True,
                )
                dsp = await self.dispatch_repo.get_by_key(f"dsp_{run_id}_{rem.project_id}")
                if dsp:
                    await self.dispatch_repo.update_status(
                        dsp.id,
                        dispatch_status=DispatchOutcomeStatus.CANCELLED.value,
                        last_error_code="WORKFLOW_TIMEOUT",
                    )

    async def cancel_run(self, run_id: str) -> EvaluationRun:
        """Cancel an evaluation run with best-effort downstream cancellation propagation."""
        run = await self.run_repo.get_by_id(run_id, load_relations=True)
        if not run:
            raise ValueError(f"Evaluation run {run_id} not found")

        validate_run_transition(run.status, ExecutionStatus.CANCELLED)
        now = datetime.now(UTC)

        # Mark all pending/running steps and dispatch records as CANCELLED
        for step in run.workflow_steps:
            if step.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
                await self.step_repo.update_step(
                    step.id,
                    status=StepStatus.CANCELLED.value,
                    completed_at=now,
                    result_status="SKIPPED",
                    errors=["Cancelled by user or client request"],
                )
            dsp = await self.dispatch_repo.get_by_key(f"dsp_{run_id}_{step.project_id}")
            if dsp and dsp.dispatch_status in ("NOT_DISPATCHED", "PENDING", "CLAIMED", "DISPATCHED"):
                await self.dispatch_repo.update_status(
                    dsp.id,
                    dispatch_status=DispatchOutcomeStatus.CANCELLED.value,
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

        # Best-effort downstream cancellation propagation for services exposing cancel endpoints
        propagation_results: list[dict[str, str]] = []
        for link in run.service_links:
            if link.status in (
                "COMPLETED",
                "COMPLETED_WITH_FAILURES",
                "FAILED",
                "CANCELLED",
                "SKIPPED",
                "OUTCOME_UNKNOWN",
            ):
                continue
            outcome = await self._propagate_downstream_cancel(
                project_id=link.project_id,
                execution_id=link.project_execution_id,
                evaluation_run_id=run_id,
            )
            propagation_results.append(outcome)

        if propagation_results:
            await self.event_repo.record_event(
                evaluation_run_id=run_id,
                event_type=EvaluationEventType.RUN_CANCELLED.value,
                payload={"downstream_cancellation": propagation_results},
            )
            await self.session.commit()

        logger.info("Run %s successfully cancelled", run_id)
        return run

    @staticmethod
    def _extract_cancel_outcome(
        project_id: str,
        execution_id: str,
        resp: object,
    ) -> dict[str, str]:
        raw_status = None
        if isinstance(resp, dict):
            raw_status = resp.get("status")
        else:
            raw_status = getattr(resp, "status", None)
        norm = str(raw_status).strip().upper() if raw_status is not None else ""
        if norm == "CANCELLED":
            return {
                "project_id": project_id,
                "execution_id": execution_id,
                "status": "CANCELLED",
                "downstream_status": norm,
            }
        result = {
            "project_id": project_id,
            "execution_id": execution_id,
            "status": "CANCEL_REQUESTED",
        }
        if norm:
            result["downstream_status"] = norm
        return result

    async def _propagate_downstream_cancel(
        self,
        project_id: str,
        execution_id: str,
        evaluation_run_id: str,
    ) -> dict[str, str]:
        if project_id in (
            ProjectIdentifier.PROJECT_03_JUDGE.value,
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value,
            ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value,
        ) and execution_id.startswith("inflight_"):
            return {
                "project_id": project_id,
                "execution_id": execution_id,
                "status": "NOT_CONFIRMABLE_IN_FLIGHT",
            }
        try:
            if project_id == ProjectIdentifier.PROJECT_03_JUDGE.value:
                resp = await self.dispatcher.p03.cancel_run(execution_id, evaluation_run_id=evaluation_run_id)
                return self._extract_cancel_outcome(project_id, execution_id, resp)
            if project_id == ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value:
                resp = await self.dispatcher.p04.cancel_execution(execution_id, evaluation_run_id=evaluation_run_id)
                return self._extract_cancel_outcome(project_id, execution_id, resp)
            if project_id == ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value:
                if isinstance(self.dispatcher.p05, P05SafetyRedTeamClient):
                    resp = await self.dispatcher.p05.cancel_safety_run(execution_id, evaluation_run_id=evaluation_run_id)
                    return self._extract_cancel_outcome(project_id, execution_id, resp)
                return {"project_id": project_id, "execution_id": execution_id, "status": "NOT_APPLICABLE_SIMULATED"}
            return {"project_id": project_id, "execution_id": execution_id, "status": "NOT_SUPPORTED"}
        except Exception as exc:
            logger.warning(
                "Downstream cancel propagation failed for %s/%s: %s",
                project_id, execution_id, type(exc).__name__,
            )
            return {
                "project_id": project_id,
                "execution_id": execution_id,
                "status": "FAILED",
                "error_type": type(exc).__name__,
            }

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
