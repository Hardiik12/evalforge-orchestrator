"""Durable asynchronous dispatch worker consuming DispatchRecord rows."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.enums import (
    DispatchOutcomeStatus,
    EvaluationEventType,
    ExecutionStatus,
    ProjectIdentifier,
    StepStatus,
)
from app.contracts.responses import ProjectExecutionResponse
from app.core.logging import logger
from app.core.security import compute_payload_hash
from app.models.orchestration import (
    EvaluationRun,
    EvidenceArtifactModel,
    ServiceExecutionLink,
    WorkflowStep,
)
from app.repositories.artifact_repo import ArtifactRepository
from app.repositories.dispatch_repo import DispatchRepository
from app.repositories.evaluation_run_repo import EvaluationRunRepository
from app.repositories.event_repo import EvaluationEventRepository
from app.repositories.service_link_repo import ServiceExecutionLinkRepository
from app.repositories.workflow_step_repo import WorkflowStepRepository
from app.services.dispatch.dispatcher import StepDispatcher
from app.services.orchestration.state_machine import is_terminal_status, validate_run_transition


class DispatchWorker:
    """Claims durable dispatch records, enforces leases/timeouts, and finalizes runs.

    Designed to run either out-of-process (`python -m app.worker`) or via an explicit
    background task when `ENABLE_DISPATCH_WORKER=true`.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        worker_id: str | None = None,
        lease_duration_seconds: int = 60,
        poll_interval_seconds: float = 1.0,
        max_attempts: int = 3,
        dispatcher_factory: Callable[[AsyncSession], StepDispatcher] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.worker_id = worker_id or f"worker_{uuid.uuid4().hex[:8]}"
        self.lease_duration_seconds = lease_duration_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self.max_attempts = max_attempts
        self.dispatcher_factory = dispatcher_factory
        self._stop_event = asyncio.Event()

    def stop(self) -> None:
        """Signal the polling loop to terminate gracefully."""
        self._stop_event.set()

    def _build_dispatcher(self, session: AsyncSession) -> StepDispatcher:
        if self.dispatcher_factory is not None:
            return self.dispatcher_factory(session)
        return StepDispatcher(
            step_repo=WorkflowStepRepository(session),
            link_repo=ServiceExecutionLinkRepository(session),
            dispatch_repo=DispatchRepository(session),
            event_repo=EvaluationEventRepository(session),
        )

    async def _fresh_run_status(self, session: AsyncSession, run_id: str) -> str | None:
        return (
            await session.execute(select(EvaluationRun.status).where(EvaluationRun.id == run_id))
        ).scalar_one_or_none()

    @staticmethod
    def _remaining_timeout_seconds(run: EvaluationRun) -> float:
        timeout_s = float(run.configuration.get("timeout_seconds", 300.0) or 300.0)
        if run.started_at is None:
            return timeout_s
        started = run.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        elapsed = (datetime.now(UTC) - started).total_seconds()
        return timeout_s - elapsed

    async def _mark_run_timed_out(
        self,
        session: AsyncSession,
        run_id: str,
        active_step: WorkflowStep | None,
        active_dispatch_id: str | None,
        timeout_s: float,
    ) -> None:
        now = datetime.now(UTC)
        step_repo = WorkflowStepRepository(session)
        dispatch_repo = DispatchRepository(session)
        event_repo = EvaluationEventRepository(session)
        run_repo = EvaluationRunRepository(session)

        if active_step is not None:
            await session.execute(
                update(ServiceExecutionLink)
                .where(
                    and_(
                        ServiceExecutionLink.evaluation_run_id == run_id,
                        ServiceExecutionLink.project_id == active_step.project_id,
                        ServiceExecutionLink.status == "RUNNING",
                    )
                )
                .values(status="OUTCOME_UNKNOWN", completed_at=now)
            )
            await step_repo.update_step(
                active_step.id,
                status=StepStatus.OUTCOME_UNKNOWN.value,
                error_code="WORKFLOW_TIMEOUT",
                completed_at=now,
                result_status="OUTCOME_UNKNOWN",
                result_metrics={},
                evidence_references=[],
                errors=[f"Dispatch worker exceeded global timeout ({timeout_s:.1f}s)"],
                warnings=["Downstream execution may still be running; blind retry suppressed."],
                execution_time_ms=0,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
            )
            if active_dispatch_id is not None:
                await dispatch_repo.update_status(
                    active_dispatch_id,
                    dispatch_status=DispatchOutcomeStatus.OUTCOME_UNKNOWN.value,
                    last_error_code="WORKFLOW_TIMEOUT",
                )
            await event_repo.record_event(
                evaluation_run_id=run_id,
                event_type=EvaluationEventType.DISPATCH_OUTCOME_UNKNOWN.value,
                payload={
                    "dispatch_id": active_dispatch_id,
                    "step_id": active_step.id,
                    "reason": "WORKFLOW_TIMEOUT",
                },
            )

        steps = await step_repo.list_for_run(run_id)
        for rem in steps:
            if active_step is not None and rem.id == active_step.id:
                continue
            if rem.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
                await step_repo.update_step(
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
                dsp = await dispatch_repo.get_by_key(f"dsp_{run_id}_{rem.project_id}")
                if dsp and dsp.dispatch_status in (
                    "NOT_DISPATCHED",
                    "PENDING",
                    "CLAIMED",
                    "DISPATCHED",
                ):
                    await dispatch_repo.update_status(
                        dsp.id,
                        dispatch_status=DispatchOutcomeStatus.CANCELLED.value,
                        last_error_code="WORKFLOW_TIMEOUT",
                    )

        fresh_status = await self._fresh_run_status(session, run_id)
        if fresh_status and not is_terminal_status(fresh_status):
            if fresh_status == ExecutionStatus.QUEUED.value:
                validate_run_transition(fresh_status, ExecutionStatus.RUNNING)
                await run_repo.update_status(run_id, ExecutionStatus.RUNNING.value, started_at=now)
                fresh_status = ExecutionStatus.RUNNING.value
            validate_run_transition(fresh_status, ExecutionStatus.TIMED_OUT)
            await run_repo.update_status(
                run_id,
                ExecutionStatus.TIMED_OUT.value,
                completed_at=now,
                failure_reason=f"Global workflow timeout after {timeout_s:.1f}s",
            )
            await event_repo.record_event(
                evaluation_run_id=run_id,
                event_type=EvaluationEventType.RUN_TIMED_OUT.value,
                payload={"timeout_seconds": timeout_s, "finalized_by": self.worker_id},
            )
        await session.commit()

    async def process_one(self) -> str | None:
        """Claim and execute a single DAG-ready DispatchRecord.

        Returns the claimed `dispatch_id`, or `None` if no work is eligible.
        """
        async with self.session_factory() as session:
            dispatch_repo = DispatchRepository(session)
            claimed = await dispatch_repo.claim_next_dispatch(
                worker_id=self.worker_id,
                lease_duration_seconds=self.lease_duration_seconds,
                max_attempts=self.max_attempts,
            )
            if not claimed:
                return None

            dispatch_id = claimed.id
            run_id = claimed.evaluation_run_id
            step_id = claimed.workflow_step_id

            event_repo = EvaluationEventRepository(session)
            await event_repo.record_event(
                evaluation_run_id=run_id,
                event_type=EvaluationEventType.DISPATCH_CLAIMED.value,
                payload={
                    "dispatch_id": dispatch_id,
                    "step_id": step_id,
                    "worker_id": self.worker_id,
                    "attempt_count": claimed.attempt_count,
                },
            )
            await session.commit()

        async with self.session_factory() as session:
            run_repo = EvaluationRunRepository(session)
            step_repo = WorkflowStepRepository(session)
            dispatch_repo = DispatchRepository(session)
            artifact_repo = ArtifactRepository(session)

            run = await run_repo.get_by_id(run_id, load_relations=True)
            step = await step_repo.get_by_id(step_id)
            if not run or not step:
                await dispatch_repo.update_status(
                    dispatch_id,
                    dispatch_status=DispatchOutcomeStatus.FAILED.value,
                    last_error_code="ORPHAN_DISPATCH",
                )
                await session.commit()
                return dispatch_id

            if is_terminal_status(run.status):
                await dispatch_repo.update_status(
                    dispatch_id,
                    dispatch_status=DispatchOutcomeStatus.CANCELLED.value,
                    last_error_code="RUN_ALREADY_TERMINAL",
                )
                await session.commit()
                return dispatch_id

            if run.status == ExecutionStatus.QUEUED.value:
                validate_run_transition(run.status, ExecutionStatus.RUNNING)
                started_now = datetime.now(UTC)
                upd = await session.execute(
                    update(EvaluationRun)
                    .where(
                        and_(
                            EvaluationRun.id == run_id,
                            EvaluationRun.status == ExecutionStatus.QUEUED.value,
                        )
                    )
                    .values(status=ExecutionStatus.RUNNING.value, started_at=started_now)
                )
                if upd.rowcount == 1:
                    run.status = ExecutionStatus.RUNNING.value
                    run.started_at = started_now
                else:
                    refreshed_status = await self._fresh_run_status(session, run_id)
                    if refreshed_status and is_terminal_status(refreshed_status):
                        await dispatch_repo.update_status(
                            dispatch_id,
                            dispatch_status=DispatchOutcomeStatus.CANCELLED.value,
                            last_error_code="RUN_ALREADY_TERMINAL",
                        )
                        await session.commit()
                        return dispatch_id
                    run = await run_repo.get_by_id(run_id, load_relations=True)
                    if not run:
                        return dispatch_id
                await session.commit()

            timeout_s = float(run.configuration.get("timeout_seconds", 300.0) or 300.0)
            remaining_s = self._remaining_timeout_seconds(run)
            if remaining_s <= 0:
                await self._mark_run_timed_out(
                    session=session,
                    run_id=run_id,
                    active_step=None,
                    active_dispatch_id=None,
                    timeout_s=timeout_s,
                )
                return dispatch_id

            upstream_results: dict[str, ProjectExecutionResponse] = {}
            for sib in run.workflow_steps:
                if sib.id == step.id or sib.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
                    continue
                if sib.result_status:
                    upstream_results[sib.project_id] = ProjectExecutionResponse(
                        contract_version="1.0.0",
                        evaluation_run_id=run_id,
                        correlation_id=f"step_{sib.id}",
                        project_id=ProjectIdentifier(sib.project_id),
                        project_execution_id=sib.output_reference or f"step_{sib.id}",
                        status=sib.result_status,
                        metrics=sib.result_metrics or {},
                        artifacts=[],
                        evidence_references=sib.evidence_references or [],
                        errors=sib.errors or [],
                        warnings=sib.warnings or [],
                        execution_time_ms=sib.execution_time_ms or 0,
                        actual_cost_usd=sib.actual_cost_usd or 0.0,
                        is_simulated_cost=bool(sib.is_simulated_cost) if sib.is_simulated_cost is not None else True,
                    )

            dispatcher = self._build_dispatcher(session)
            timed_out = False
            try:
                step_res = await asyncio.wait_for(
                    dispatcher.dispatch_step(
                        step=step,
                        payload=run.configuration,
                        upstream_results=upstream_results,
                    ),
                    timeout=remaining_s,
                )
                # Re-check fresh run status before persisting artifacts (cancel may have committed mid-step)
                fresh_after = await self._fresh_run_status(session, run_id)
                if fresh_after and not is_terminal_status(fresh_after):
                    for art in step_res.artifacts:
                        art_type = art.get("artifact_type", "EVALUATION_OUTPUT")
                        canonical_art = json.dumps(art, sort_keys=True, default=str)
                        await artifact_repo.create(
                            EvidenceArtifactModel(
                                id=f"art_{uuid.uuid4().hex[:16]}",
                                evaluation_run_id=run_id,
                                originating_project=step.project_id,
                                artifact_type=art_type,
                                content_hash=compute_payload_hash(canonical_art),
                                schema_version="1.0.0",
                                storage_reference=f"mem://{run_id}/{step.project_id}/{art_type.lower()}",
                                provenance={
                                    "step_id": step.id,
                                    "project_execution_id": step_res.project_execution_id,
                                    "worker_id": self.worker_id,
                                },
                                created_at=datetime.now(UTC),
                            )
                        )
                else:
                    logger.info(
                        "Skipping artifact persistence for run %s step %s because run is already %s.",
                        run_id,
                        step.id,
                        fresh_after,
                    )
            except TimeoutError:
                timed_out = True
                await self._mark_run_timed_out(
                    session=session,
                    run_id=run_id,
                    active_step=step,
                    active_dispatch_id=dispatch_id,
                    timeout_s=timeout_s,
                )

            if not timed_out:
                await session.commit()
                await self._finalize_run_if_complete(session, run_id)
            return dispatch_id

    async def _finalize_run_if_complete(self, session: AsyncSession, run_id: str) -> None:
        fresh_status = await self._fresh_run_status(session, run_id)
        if not fresh_status or is_terminal_status(fresh_status):
            return

        step_rows = (
            await session.execute(
                select(
                    WorkflowStep.project_id,
                    WorkflowStep.status,
                    WorkflowStep.result_status,
                ).where(WorkflowStep.evaluation_run_id == run_id)
            )
        ).all()
        if not step_rows:
            return
        active_statuses = {StepStatus.PENDING.value, StepStatus.RUNNING.value}
        if any(status in active_statuses for _, status, _ in step_rows):
            return

        has_failures = any(
            status in (
                StepStatus.FAILED.value,
                StepStatus.OUTCOME_UNKNOWN.value,
                StepStatus.COMPLETED_WITH_FAILURES.value,
            )
            or result_status == "COMPLETED_WITH_FAILURES"
            for _, status, result_status in step_rows
        )
        terminal = (
            ExecutionStatus.COMPLETED_WITH_FAILURES
            if has_failures
            else ExecutionStatus.COMPLETED
        )
        validate_run_transition(fresh_status, ExecutionStatus.AGGREGATING)
        agg_upd = await session.execute(
            update(EvaluationRun)
            .where(
                and_(
                    EvaluationRun.id == run_id,
                    EvaluationRun.status == fresh_status,
                )
            )
            .values(status=ExecutionStatus.AGGREGATING.value)
        )
        if agg_upd.rowcount != 1:
            return

        event_repo = EvaluationEventRepository(session)
        run_repo = EvaluationRunRepository(session)
        await event_repo.record_event(
            evaluation_run_id=run_id,
            event_type=EvaluationEventType.RUN_AGGREGATING.value,
            payload={
                "project_statuses": {
                    project_id: (result_status or status)
                    for project_id, status, result_status in step_rows
                },
                "finalized_by": self.worker_id,
            },
        )
        await session.commit()

        validate_run_transition(ExecutionStatus.AGGREGATING, terminal)
        now = datetime.now(UTC)
        await run_repo.update_status(run_id, terminal.value, completed_at=now)
        await event_repo.record_event(
            evaluation_run_id=run_id,
            event_type=EvaluationEventType.RUN_COMPLETED.value,
            payload={"terminal_status": terminal.value, "finalized_by": self.worker_id},
        )
        await session.commit()

    async def recover_expired_leases(self) -> int:
        """Safely recover expired CLAIMED/DISPATCHED leases and finalize completed runs."""
        async with self.session_factory() as session:
            report = await DispatchRepository(session).recover_stale_leases_detailed(
                max_attempts=self.max_attempts
            )
            await session.commit()
            for run_id in report.affected_run_ids:
                await self._finalize_run_if_complete(session, run_id)
            if report.total_recovered:
                logger.info(
                    "Worker %s recovered %d expired lease(s) "
                    "(retried=%d, failed_max_attempts=%d, outcome_unknown=%d).",
                    self.worker_id,
                    report.total_recovered,
                    report.retried_pre_dispatch,
                    report.failed_max_attempts,
                    report.marked_outcome_unknown,
                )
            return report.total_recovered

    async def run_until_idle(self, max_iterations: int = 100) -> int:
        """Process all currently eligible dispatches until none remain."""
        processed = 0
        for _ in range(max_iterations):
            did = await self.process_one()
            if did is None:
                break
            processed += 1
        return processed

    async def run_forever(self) -> None:
        """Continuously recover expired leases and process eligible dispatches until stopped."""
        logger.info("Starting DispatchWorker %s (poll=%.2fs)", self.worker_id, self.poll_interval_seconds)
        while not self._stop_event.is_set():
            try:
                await self.recover_expired_leases()
                did = await self.process_one()
                if did is not None:
                    continue
            except Exception as exc:
                logger.exception("DispatchWorker %s loop error: %s", self.worker_id, type(exc).__name__)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval_seconds)
            except TimeoutError:
                pass
        logger.info("DispatchWorker %s stopped.", self.worker_id)
