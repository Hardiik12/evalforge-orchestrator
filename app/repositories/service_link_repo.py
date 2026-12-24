"""Repository for ServiceExecutionLink persistence operations."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.orchestration import ServiceExecutionLink


class ServiceExecutionLinkRepository:
    """Async repository for ServiceExecutionLink entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, link: ServiceExecutionLink) -> ServiceExecutionLink:
        """Persist a new ServiceExecutionLink record."""
        self.session.add(link)
        await self.session.flush()
        return link

    async def get_by_id(self, link_id: str) -> ServiceExecutionLink | None:
        """Fetch link by primary key."""
        result = await self.session.execute(
            select(ServiceExecutionLink).where(ServiceExecutionLink.id == link_id)
        )
        return result.scalars().first()

    async def get_by_project_and_execution_id(
        self, project_id: str, project_execution_id: str
    ) -> ServiceExecutionLink | None:
        """Fetch link by downstream project and project-local execution ID."""
        result = await self.session.execute(
            select(ServiceExecutionLink).where(
                ServiceExecutionLink.project_id == project_id,
                ServiceExecutionLink.project_execution_id == project_execution_id,
            )
        )
        return result.scalars().first()

    async def list_by_evaluation_run_id(
        self, evaluation_run_id: str
    ) -> list[ServiceExecutionLink]:
        """Fetch all execution links for a given unified evaluation run."""
        result = await self.session.execute(
            select(ServiceExecutionLink)
            .where(ServiceExecutionLink.evaluation_run_id == evaluation_run_id)
            .order_by(ServiceExecutionLink.started_at)
        )
        return list(result.scalars().all())

    async def update_status(
        self,
        link_id: str,
        status: str,
        completed_at: datetime | None = None,
    ) -> ServiceExecutionLink | None:
        """Update link status and completion time."""
        link = await self.get_by_id(link_id)
        if not link:
            return None
        link.status = status
        if completed_at is not None:
            link.completed_at = completed_at
        await self.session.flush()
        return link
