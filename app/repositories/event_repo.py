"""Repository for EvaluationEvent immutable audit logs."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.orchestration import EvaluationEvent


class EvaluationEventRepository:
    """Async repository for EvaluationEvent audit entries."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_event(
        self,
        evaluation_run_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
        event_id: str | None = None,
    ) -> EvaluationEvent:
        """Atomically record an evaluation event within the active transaction."""
        event = EvaluationEvent(
            id=event_id or f"evt_{uuid.uuid4().hex[:16]}",
            evaluation_run_id=evaluation_run_id,
            event_type=event_type,
            payload=payload or {},
            created_at=datetime.now(UTC),
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def list_for_run(
        self,
        evaluation_run_id: str,
    ) -> list[EvaluationEvent]:
        """Fetch chronological event list for an evaluation run."""
        query = (
            select(EvaluationEvent)
            .where(EvaluationEvent.evaluation_run_id == evaluation_run_id)
            .order_by(EvaluationEvent.created_at.asc())
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())
