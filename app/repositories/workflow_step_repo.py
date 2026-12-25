"""Repository for WorkflowStep persistence operations."""

from datetime import datetime
from typing import Any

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
        result_status: str | None = None,
        result_metrics: dict[str, Any] | None = None,
        evidence_references: list[str] | None = None,
        errors: list[str] | None = None,
        warnings: list[str] | None = None,
        execution_time_ms: int | None = None,
        actual_cost_usd: float | None = None,
        is_simulated_cost: bool | None = None,
    ) -> WorkflowStep | None:
        """Update step progress, output references, error codes, and persisted result metrics."""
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
        if result_status is not None:
            step.result_status = result_status
        if result_metrics is not None:
            step.result_metrics = result_metrics
        if evidence_references is not None:
            step.evidence_references = evidence_references
        if errors is not None:
            step.errors = errors
        if warnings is not None:
            step.warnings = warnings
        if execution_time_ms is not None:
            step.execution_time_ms = execution_time_ms
        if actual_cost_usd is not None:
            step.actual_cost_usd = actual_cost_usd
        if is_simulated_cost is not None:
            step.is_simulated_cost = is_simulated_cost

        await self.session.flush()
        return step
