"""Repository for EvidenceArtifactModel persistence operations."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.orchestration import EvidenceArtifactModel


class ArtifactRepository:
    """Async repository for EvidenceArtifactModel entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, artifact: EvidenceArtifactModel) -> EvidenceArtifactModel:
        """Persist a new EvidenceArtifactModel record."""
        self.session.add(artifact)
        await self.session.flush()
        return artifact

    async def get_by_id(self, artifact_id: str) -> EvidenceArtifactModel | None:
        """Fetch artifact by primary key."""
        result = await self.session.execute(
            select(EvidenceArtifactModel).where(EvidenceArtifactModel.id == artifact_id)
        )
        return result.scalars().first()

    async def list_by_evaluation_run_id(
        self, evaluation_run_id: str
    ) -> list[EvidenceArtifactModel]:
        """Fetch all artifacts for a given evaluation run."""
        result = await self.session.execute(
            select(EvidenceArtifactModel)
            .where(EvidenceArtifactModel.evaluation_run_id == evaluation_run_id)
            .order_by(EvidenceArtifactModel.created_at)
        )
        return list(result.scalars().all())

