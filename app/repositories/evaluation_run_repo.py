"""Repository for EvaluationRun persistence operations."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.orchestration import EvaluationRun


class EvaluationRunRepository:
    """Async repository for EvaluationRun entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, run: EvaluationRun) -> EvaluationRun:
        """Persist a new EvaluationRun record."""
        self.session.add(run)
        await self.session.flush()
        return run

    async def get_by_id(self, run_id: str, load_relations: bool = False) -> EvaluationRun | None:
        """Fetch an EvaluationRun by its canonical ID."""
        query = select(EvaluationRun).where(EvaluationRun.id == run_id)
        if load_relations:
            query = query.options(
                selectinload(EvaluationRun.service_links),
                selectinload(EvaluationRun.workflow_steps),
                selectinload(EvaluationRun.artifacts),
            )
        result = await self.session.execute(query)
        return result.scalars().first()

    async def get_by_fingerprint(self, fingerprint: str) -> EvaluationRun | None:
        """Fetch an EvaluationRun by its canonical request fingerprint."""
        query = (
            select(EvaluationRun)
            .where(EvaluationRun.request_fingerprint == fingerprint)
            .order_by(EvaluationRun.created_at.desc())
        )
        result = await self.session.execute(query)
        return result.scalars().first()

    async def update_status(
        self,
        run_id: str,
        status: str,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
        failure_reason: str | None = None,
    ) -> EvaluationRun | None:
        """Update run execution status and lifecycle timestamps."""
        run = await self.get_by_id(run_id)
        if not run:
            return None

        run.status = status
        if started_at is not None:
            run.started_at = started_at
        if completed_at is not None:
            run.completed_at = completed_at
        if failure_reason is not None:
            run.failure_reason = failure_reason

        await self.session.flush()
        return run

    async def list_runs(self, limit: int = 50, offset: int = 0) -> list[EvaluationRun]:
        """List historical evaluation runs ordered by creation date descending."""
        query = (
            select(EvaluationRun)
            .order_by(EvaluationRun.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())
