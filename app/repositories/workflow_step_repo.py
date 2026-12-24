"""Repository for WorkflowStep persistence operations."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.orchestration import WorkflowStep


class WorkflowStepRepository:
    """Async repository for WorkflowStep entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, step: WorkflowStep) -> WorkflowStep:
        """Persist a new WorkflowStep record."""
        self.session.add(step)
        await self.session.flush()
        return step

    async def get_by_id(self, step_id: str) -> WorkflowStep | None:
        """Fetch step by primary key."""
        result = await self.session.execute(
            select(WorkflowStep).where(WorkflowStep.id == step_id)
        )
        return result.scalars().first()

    async def list_by_evaluation_run_id(
        self, evaluation_run_id: str
    ) -> list[WorkflowStep]:
        """Fetch all steps for a given evaluation run."""
        result = await self.session.execute(
            select(WorkflowStep)
            .where(WorkflowStep.evaluation_run_id == evaluation_run_id)
            .order_by(WorkflowStep.created_at)
        )
        return list(result.scalars().all())

    async def list_for_run(self, evaluation_run_id: str) -> list[WorkflowStep]:
        """Alias for list_by_evaluation_run_id."""
        return await self.list_by_evaluation_run_id(evaluation_run_id)

    async def update_step(
        self,
        step_id: str,
        status: str,
        output_reference: str | None = None,
        error_code: str | None = None,
        attempt_count: int | None = None,
        completed_at: datetime | None = None,
    ) -> WorkflowStep | None:
        """Update step progress, output references, and error codes."""
        step = await self.get_by_id(step_id)
        if not step:
            return None

        step.status = status
        if output_reference is not None:
            step.output_reference = output_reference
        if error_code is not None:
            step.error_code = error_code
        if attempt_count is not None:
            step.attempt_count = attempt_count
        if completed_at is not None:
            step.completed_at = completed_at

        await self.session.flush()
        return step
