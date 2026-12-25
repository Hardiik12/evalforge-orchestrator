"""Repository for DispatchRecord durable queue, DAG-aware claiming, and safe lease recovery."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.contracts.enums import (
    DispatchOutcomeStatus,
    EvaluationEventType,
    ExecutionStatus,
    StepStatus,
)
from app.models.orchestration import DispatchRecord, EvaluationEvent, EvaluationRun, WorkflowStep
from app.repositories.event_repo import EvaluationEventRepository


@dataclass
class LeaseRecoveryReport:
    """Summary of stale-lease recovery actions taken across expired leases."""

    retried_pre_dispatch: int = 0
    failed_max_attempts: int = 0
    marked_outcome_unknown: int = 0
    affected_run_ids: set[str] = field(default_factory=set)

    @property
    def total_recovered(self) -> int:
        return (
            self.retried_pre_dispatch
            + self.failed_max_attempts
            + self.marked_outcome_unknown
        )


class DispatchRepository:
    """Async repository for durable step dispatch records and worker claims."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, record: DispatchRecord) -> DispatchRecord:
        """Persist a new DispatchRecord within the current transaction."""
        self.session.add(record)
        await self.session.flush()
        return record

    async def get_by_id(
        self,
        dispatch_id: str,
        load_relations: bool = False,
    ) -> DispatchRecord | None:
        """Fetch dispatch record by ID."""
        query = select(DispatchRecord).where(DispatchRecord.id == dispatch_id)
        if load_relations:
            query = query.options(
                selectinload(DispatchRecord.evaluation_run),
                selectinload(DispatchRecord.workflow_step),
            )
        result = await self.session.execute(query)
        return result.scalars().first()

    async def get_by_key(self, dispatch_key: str) -> DispatchRecord | None:
        """Fetch dispatch record by unique dispatch key."""
        query = select(DispatchRecord).where(DispatchRecord.dispatch_key == dispatch_key)
        result = await self.session.execute(query)
        return result.scalars().first()

    async def list_for_run(self, evaluation_run_id: str) -> list[DispatchRecord]:
        """Fetch all dispatch records associated with an evaluation run."""
        query = (
            select(DispatchRecord)
            .where(DispatchRecord.evaluation_run_id == evaluation_run_id)
            .order_by(DispatchRecord.created_at.asc())
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def _load_step_statuses_by_project(
        self,
        evaluation_run_id: str,
    ) -> dict[str, str]:
        result = await self.session.execute(
            select(WorkflowStep.project_id, WorkflowStep.status).where(
                WorkflowStep.evaluation_run_id == evaluation_run_id
            )
        )
        return {row[0]: row[1] for row in result.all()}

    async def claim_next_dispatch(
        self,
        worker_id: str,
        lease_duration_seconds: int = 60,
        max_attempts: int = 3,
    ) -> DispatchRecord | None:
        """Atomically claim the next DAG-ready eligible dispatch record.

        - Never reclaims expired CLAIMED/DISPATCHED leases directly; callers must run
          `recover_stale_leases` / `recover_stale_leases_detailed` so pre-dispatch vs
          post-dispatch crashes are handled safely.
        - Enforces workflow step predecessor completion regardless of `created_at`.
        - Uses `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL plus an atomic
          conditional UPDATE so concurrent workers on both PostgreSQL and SQLite
          cannot double-claim the same dispatch.
        """
        from app.services.orchestration.dag import are_predecessors_satisfied

        now = datetime.now(UTC)
        terminal_run_statuses = (
            ExecutionStatus.COMPLETED.value,
            ExecutionStatus.COMPLETED_WITH_FAILURES.value,
            ExecutionStatus.FAILED.value,
            ExecutionStatus.CANCELLED.value,
            ExecutionStatus.TIMED_OUT.value,
        )
        candidates_query = (
            select(
                DispatchRecord.id,
                DispatchRecord.evaluation_run_id,
                WorkflowStep.project_id,
                EvaluationRun.workflow_type,
            )
            .join(EvaluationRun, EvaluationRun.id == DispatchRecord.evaluation_run_id)
            .join(WorkflowStep, WorkflowStep.id == DispatchRecord.workflow_step_id)
            .where(
                and_(
                    EvaluationRun.status.notin_(terminal_run_statuses),
                    DispatchRecord.attempt_count < max_attempts,
                    DispatchRecord.dispatch_status.in_(("PENDING", "NOT_DISPATCHED")),
                    DispatchRecord.next_attempt_at <= now,
                )
            )
            .order_by(DispatchRecord.created_at.asc(), DispatchRecord.id.asc())
        )
        candidates = (await self.session.execute(candidates_query)).all()
        if not candidates:
            return None

        bind = self.session.bind
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
        step_statuses_cache: dict[str, dict[str, str]] = {}

        for dispatch_id, run_id, project_id, workflow_type in candidates:
            if run_id not in step_statuses_cache:
                step_statuses_cache[run_id] = await self._load_step_statuses_by_project(run_id)

            if not are_predecessors_satisfied(
                project_id=project_id,
                step_statuses_by_project=step_statuses_cache[run_id],
                topology=workflow_type,
            ):
                continue

            if dialect_name == "postgresql":
                lock_query = (
                    select(DispatchRecord)
                    .where(
                        and_(
                            DispatchRecord.id == dispatch_id,
                            DispatchRecord.dispatch_status.in_(("PENDING", "NOT_DISPATCHED")),
                            DispatchRecord.attempt_count < max_attempts,
                            DispatchRecord.next_attempt_at <= now,
                        )
                    )
                    .with_for_update(skip_locked=True, of=DispatchRecord)
                )
                record = (await self.session.execute(lock_query)).scalars().first()
                if not record:
                    continue

                # Re-verify predecessors after acquiring row lock
                fresh_statuses = await self._load_step_statuses_by_project(run_id)
                step_statuses_cache[run_id] = fresh_statuses
                if not are_predecessors_satisfied(
                    project_id=project_id,
                    step_statuses_by_project=fresh_statuses,
                    topology=workflow_type,
                ):
                    continue

                record.claimed_by = worker_id
                record.claimed_at = now
                record.lease_expires_at = now + timedelta(seconds=lease_duration_seconds)
                record.dispatch_status = "CLAIMED"
                record.attempt_count += 1
                record.updated_at = now
                await self.session.flush()
                return record

            # Atomic conditional update for SQLite / non-PostgreSQL engines
            upd = (
                update(DispatchRecord)
                .where(
                    and_(
                        DispatchRecord.id == dispatch_id,
                        DispatchRecord.dispatch_status.in_(("PENDING", "NOT_DISPATCHED")),
                        DispatchRecord.attempt_count < max_attempts,
                        DispatchRecord.next_attempt_at <= now,
                    )
                )
                .values(
                    claimed_by=worker_id,
                    claimed_at=now,
                    lease_expires_at=now + timedelta(seconds=lease_duration_seconds),
                    dispatch_status="CLAIMED",
                    attempt_count=DispatchRecord.attempt_count + 1,
                    updated_at=now,
                )
            )
            res = await self.session.execute(upd)
            if res.rowcount == 1:
                await self.session.flush()
                return await self.get_by_id(dispatch_id)

        return None

    async def update_status(
        self,
        dispatch_id: str,
        dispatch_status: str,
        last_error_code: str | None = None,
        next_attempt_at: datetime | None = None,
    ) -> DispatchRecord | None:
        """Update dispatch record terminal or interim status."""
        record = await self.get_by_id(dispatch_id)
        if not record:
            return None

        record.dispatch_status = dispatch_status
        record.updated_at = datetime.now(UTC)
        if last_error_code is not None:
            record.last_error_code = last_error_code
        if next_attempt_at is not None:
            record.next_attempt_at = next_attempt_at
        if dispatch_status in ("SUCCEEDED", "FAILED", "OUTCOME_UNKNOWN", "CANCELLED"):
            # Clear lease on terminal/interrupted outcomes
            record.lease_expires_at = None

        await self.session.flush()
        return record

    async def _has_dispatch_sent_event(
        self,
        evaluation_run_id: str,
        workflow_step_id: str,
        attempt_count: int,
    ) -> bool:
        """Check whether a DISPATCH_SENT event was persisted for this step attempt."""
        result = await self.session.execute(
            select(EvaluationEvent.payload).where(
                and_(
                    EvaluationEvent.evaluation_run_id == evaluation_run_id,
                    EvaluationEvent.event_type == EvaluationEventType.DISPATCH_SENT.value,
                )
            )
        )
        for (payload,) in result.all():
            if not isinstance(payload, dict):
                continue
            if payload.get("step_id") != workflow_step_id:
                continue
            evt_attempt = payload.get("attempt_count")
            # Conservative: if legacy event omitted attempt_count or matches current attempt,
            # assume downstream request may have been sent.
            if evt_attempt is None or int(evt_attempt) >= attempt_count:
                return True
        return False

    async def recover_stale_leases_detailed(
        self,
        max_attempts: int = 3,
    ) -> LeaseRecoveryReport:
        """Safely recover expired CLAIMED/DISPATCHED leases under concurrent workers.

        - Post-dispatch expiration (`dispatch_status == 'DISPATCHED'` or persisted
          `DISPATCH_SENT` event for the attempt): transitions to `OUTCOME_UNKNOWN` and
          never re-dispatches automatically.
        - Pre-dispatch expiration with `attempt_count >= max_attempts`: transitions to
          `FAILED` (`MAX_ATTEMPTS_EXCEEDED`).
        - Pre-dispatch expiration with `attempt_count < max_attempts`: transitions back
          to `PENDING` while preserving `attempt_count` and audit history.
        """
        now = datetime.now(UTC)
        report = LeaseRecoveryReport()
        bind = self.session.bind
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
        event_repo = EvaluationEventRepository(self.session)

        query = select(DispatchRecord).where(
            and_(
                DispatchRecord.dispatch_status.in_(("CLAIMED", "DISPATCHED")),
                DispatchRecord.lease_expires_at.is_not(None),
                DispatchRecord.lease_expires_at < now,
            )
        )
        if dialect_name == "postgresql":
            query = query.with_for_update(skip_locked=True, of=DispatchRecord)

        stale_records = list((await self.session.execute(query)).scalars().all())

        for rec in stale_records:
            old_status = rec.dispatch_status
            old_expiry = rec.lease_expires_at
            prev_worker = rec.claimed_by
            attempt_count = rec.attempt_count
            run_id = rec.evaluation_run_id
            step_id = rec.workflow_step_id

            was_dispatched = (
                old_status == DispatchOutcomeStatus.DISPATCHED.value
                or await self._has_dispatch_sent_event(run_id, step_id, attempt_count)
            )

            if was_dispatched:
                target_status = DispatchOutcomeStatus.OUTCOME_UNKNOWN.value
                error_code = "LEASE_EXPIRED_POST_DISPATCH"
                upd_values = {
                    "dispatch_status": target_status,
                    "claimed_by": None,
                    "claimed_at": None,
                    "lease_expires_at": None,
                    "last_error_code": error_code,
                    "updated_at": now,
                }
            elif attempt_count >= max_attempts:
                target_status = DispatchOutcomeStatus.FAILED.value
                error_code = "MAX_ATTEMPTS_EXCEEDED"
                upd_values = {
                    "dispatch_status": target_status,
                    "claimed_by": None,
                    "claimed_at": None,
                    "lease_expires_at": None,
                    "last_error_code": error_code,
                    "updated_at": now,
                }
            else:
                target_status = "PENDING"
                error_code = "LEASE_EXPIRED_PRE_DISPATCH"
                upd_values = {
                    "dispatch_status": target_status,
                    "claimed_by": None,
                    "claimed_at": None,
                    "lease_expires_at": None,
                    "last_error_code": error_code,
                    "updated_at": now,
                }

            upd_stmt = (
                update(DispatchRecord)
                .where(
                    and_(
                        DispatchRecord.id == rec.id,
                        DispatchRecord.dispatch_status == old_status,
                        DispatchRecord.lease_expires_at == old_expiry,
                    )
                )
                .values(**upd_values)
            )
            upd_res = await self.session.execute(upd_stmt)
            if upd_res.rowcount != 1:
                # Another concurrent worker already recovered this lease
                continue

            if was_dispatched:
                msg = (
                    f"Worker lease expired after dispatch attempt {attempt_count} "
                    f"(previous worker: {prev_worker}); downstream outcome is unknown "
                    "and automatic re-dispatch is suppressed."
                )
                step_upd = (
                    update(WorkflowStep)
                    .where(
                        and_(
                            WorkflowStep.id == step_id,
                            WorkflowStep.status.in_(
                                (StepStatus.PENDING.value, StepStatus.RUNNING.value)
                            ),
                        )
                    )
                    .values(
                        status=StepStatus.OUTCOME_UNKNOWN.value,
                        error_code=error_code,
                        completed_at=now,
                        result_status="OUTCOME_UNKNOWN",
                        result_metrics={},
                        evidence_references=[],
                        errors=[msg],
                        warnings=[
                            "Downstream execution may have completed; inspect downstream state before retrying."
                        ],
                        execution_time_ms=0,
                        actual_cost_usd=0.0,
                        is_simulated_cost=True,
                    )
                )
                await self.session.execute(step_upd)
                await event_repo.record_event(
                    evaluation_run_id=run_id,
                    event_type=EvaluationEventType.DISPATCH_OUTCOME_UNKNOWN.value,
                    payload={
                        "dispatch_id": rec.id,
                        "step_id": step_id,
                        "previous_worker": prev_worker,
                        "attempt_count": attempt_count,
                        "reason": error_code,
                    },
                )
                report.marked_outcome_unknown += 1
                report.affected_run_ids.add(run_id)
            elif attempt_count >= max_attempts:
                msg = (
                    f"Dispatch exceeded maximum attempts ({attempt_count}/{max_attempts}) "
                    "before sending downstream request."
                )
                step_upd = (
                    update(WorkflowStep)
                    .where(
                        and_(
                            WorkflowStep.id == step_id,
                            WorkflowStep.status.in_(
                                (StepStatus.PENDING.value, StepStatus.RUNNING.value)
                            ),
                        )
                    )
                    .values(
                        status=StepStatus.FAILED.value,
                        error_code=error_code,
                        completed_at=now,
                        result_status="FAILED",
                        result_metrics={},
                        evidence_references=[],
                        errors=[msg],
                        warnings=[],
                        execution_time_ms=0,
                        actual_cost_usd=0.0,
                        is_simulated_cost=True,
                    )
                )
                await self.session.execute(step_upd)
                await event_repo.record_event(
                    evaluation_run_id=run_id,
                    event_type=EvaluationEventType.DISPATCH_FAILED.value,
                    payload={
                        "dispatch_id": rec.id,
                        "step_id": step_id,
                        "previous_worker": prev_worker,
                        "attempt_count": attempt_count,
                        "reason": error_code,
                    },
                )
                report.failed_max_attempts += 1
                report.affected_run_ids.add(run_id)
            else:
                await event_repo.record_event(
                    evaluation_run_id=run_id,
                    event_type=EvaluationEventType.DISPATCH_RETRY_SCHEDULED.value,
                    payload={
                        "dispatch_id": rec.id,
                        "step_id": step_id,
                        "previous_worker": prev_worker,
                        "attempt_count": attempt_count,
                        "reason": error_code,
                    },
                )
                report.retried_pre_dispatch += 1

        if report.total_recovered:
            await self.session.flush()
        return report

    async def recover_stale_leases(self, max_attempts: int = 3) -> int:
        """Recover expired leases safely and return the total count transitioned."""
        report = await self.recover_stale_leases_detailed(max_attempts=max_attempts)
        return report.total_recovered
