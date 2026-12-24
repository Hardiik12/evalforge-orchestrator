"""Dependency injection providers for API v1 routes."""

from collections.abc import AsyncGenerator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.services.orchestration.orchestrator_service import OrchestrationService


async def get_orchestrator_service(
    session: AsyncSession = Depends(get_db_session),
) -> AsyncGenerator[OrchestrationService, None]:
    """Dependency provider yielding OrchestrationService."""
    yield OrchestrationService(session=session)
