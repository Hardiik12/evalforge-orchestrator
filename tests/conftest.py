"""Pytest fixtures for EvalForge Orchestrator test suite."""

from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.v1.deps import get_orchestrator_service
from app.contracts.enums import ProjectIdentifier, WorkflowTopology
from app.contracts.requests import EvaluationRequest, ModelProviderConfig
from app.db.session import get_db_session
from app.main import app
from app.models.base import Base
from app.services.orchestration.orchestrator_service import OrchestrationService

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture
def anyio_backend():
    """Ensure AnyIO uses asyncio backend for async tests."""
    return "asyncio"


@pytest.fixture
async def async_engine():
    """Create in-memory SQLite async engine for tests with shared static pool."""
    engine = create_async_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def async_session(async_engine) -> AsyncGenerator[AsyncSession, None]:
    """Provide isolated async session for database operations."""
    session_factory = async_sessionmaker(async_engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session


@pytest.fixture
async def client(async_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Test HTTP client with dependency overrides."""
    async def override_get_db():
        yield async_session

    async def override_get_orchestrator():
        yield OrchestrationService(session=async_session)

    app.dependency_overrides[get_db_session] = override_get_db
    app.dependency_overrides[get_orchestrator_service] = override_get_orchestrator

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
def sample_evaluation_request() -> EvaluationRequest:
    """Provide valid standard EvaluationRequest."""
    return EvaluationRequest(
        workflow_name="clinical_benchmark_eval",
        topology=WorkflowTopology.TOPOLOGY_FULL,
        selected_modules=[
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
            ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            ProjectIdentifier.PROJECT_03_JUDGE,
        ],
        prompt_family_id="pmt_clinical_v1",
        prompt_version="ver_1",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
        judge_model_config=ModelProviderConfig(provider="mock", model="deterministic-v1"),
        timeout_seconds=120.0,
        max_budget_usd=5.0,
        metadata={"environment": "test"},
    )
