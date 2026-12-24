"""EvalForge Orchestrator FastAPI Application Entrypoint."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging import logger
from app.db.session import close_db, init_db

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Lifespan context manager for application startup and shutdown."""
    logger.info("Initializing %s on port %d...", settings.PROJECT_NAME, settings.APP_PORT)
    await init_db()
    logger.info("Database initialized successfully.")
    yield
    logger.info("Shutting down %s...", settings.PROJECT_NAME)
    await close_db()


app = FastAPI(
    title="EvalForge Orchestrator",
    version=settings.CONTRACT_VERSION,
    description="Unified Integration Architecture & Durable Workflow Engine for EvalForge Evaluation Systems",
    lifespan=lifespan,
)

_cors_origins = settings.cors_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials="*" not in _cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_PREFIX)


@app.get("/health", tags=["system"])
async def root_health() -> dict[str, str]:
    """Root liveness probe."""
    return {"status": "ok", "service": settings.PROJECT_NAME, "version": settings.CONTRACT_VERSION}

