"""Repository for DispatchRecord durable queue and leasing operations."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.orchestration import DispatchRecord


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

    async def claim_next_dispatch(
        self,
        worker_id: str,
        lease_duration_seconds: int = 60,
        max_attempts: int = 3,
    ) -> DispatchRecord | None:
        """Atomically claim the next eligible dispatch record.

        Supports PostgreSQL 'SELECT FOR UPDATE SKIP LOCKED' for concurrent workers.
        Also reclaims expired/stale leases.
        """
        now = datetime.now(UTC)
        query = (
            select(DispatchRecord)
            .where(
                and_(
                    DispatchRecord.attempt_count < max_attempts,
                    or_(
                        and_(
                            DispatchRecord.dispatch_status == "PENDING",
                            DispatchRecord.next_attempt_at <= now,
                        ),
                        and_(
                            DispatchRecord.dispatch_status == "CLAIMED",
                            DispatchRecord.lease_expires_at.is_not(None),
                            DispatchRecord.lease_expires_at < now,
                        ),
                    ),
                )
            )
            .order_by(DispatchRecord.created_at.asc())
            .limit(1)
        )

        # Apply PostgreSQL SKIP LOCKED if running against a PostgreSQL engine
        bind = self.session.bind
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
        if dialect_name == "postgresql":
            query = query.with_for_update(skip_locked=True)

        result = await self.session.execute(query)
        record = result.scalars().first()

        if record:
            record.claimed_by = worker_id
            record.claimed_at = now
            record.lease_expires_at = now + timedelta(seconds=lease_duration_seconds)
            record.dispatch_status = "CLAIMED"
            record.attempt_count += 1
            record.updated_at = now
            await self.session.flush()

        return record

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
        if dispatch_status in ("SUCCEEDED", "FAILED", "OUTCOME_UNKNOWN"):
            # Clear lease on terminal/interrupted outcomes
            record.lease_expires_at = None

        await self.session.flush()
        return record

    async def recover_stale_leases(self) -> int:
        """Identify and recover stale leases, returning them to PENDING state."""
        now = datetime.now(UTC)
        query = select(DispatchRecord).where(
            and_(
                DispatchRecord.dispatch_status == "CLAIMED",
                DispatchRecord.lease_expires_at.is_not(None),
                DispatchRecord.lease_expires_at < now,
            )
        )
        result = await self.session.execute(query)
        stale_records = list(result.scalars().all())
        for rec in stale_records:
            rec.dispatch_status = "PENDING"
            rec.claimed_by = None
            rec.claimed_at = None
            rec.lease_expires_at = None
            rec.updated_at = now
        if stale_records:
            await self.session.flush()
        return len(stale_records)

