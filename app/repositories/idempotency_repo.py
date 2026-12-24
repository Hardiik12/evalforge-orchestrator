"""Repository for IdempotencyRecord persistence operations."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.orchestration import IdempotencyRecord


class IdempotencyRepository:
    """Async repository for IdempotencyRecord database entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        record_id: str,
        idempotency_key: str,
        request_fingerprint: str,
        evaluation_run_id: str,
    ) -> IdempotencyRecord:
        """Persist a new IdempotencyRecord in the current transaction."""
        record = IdempotencyRecord(
            id=record_id,
            idempotency_key=idempotency_key,
            request_fingerprint=request_fingerprint,
            evaluation_run_id=evaluation_run_id,
            created_at=datetime.now(UTC),
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def get_by_key(
        self,
        idempotency_key: str,
        load_run: bool = False,
    ) -> IdempotencyRecord | None:
        """Fetch idempotency record by key."""
        query = select(IdempotencyRecord).where(
            IdempotencyRecord.idempotency_key == idempotency_key
        )
        if load_run:
            query = query.options(selectinload(IdempotencyRecord.evaluation_run))
        result = await self.session.execute(query)
        return result.scalars().first()

