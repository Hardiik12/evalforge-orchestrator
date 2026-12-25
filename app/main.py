"""EvalForge Orchestrator FastAPI Application Entrypoint."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging import logger
from app.db.session import close_db, get_sessionmaker, init_db
from app.services.dispatch.worker import DispatchWorker

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Lifespan context manager for application startup and shutdown."""
    logger.info("Initializing %s on port %d...", settings.PROJECT_NAME, settings.APP_PORT)
    await init_db()
    logger.info("Database initialized successfully.")
    worker: DispatchWorker | None = None
    worker_task: asyncio.Task[None] | None = None
    if settings.ENABLE_DISPATCH_WORKER:
        worker = DispatchWorker(
            session_factory=get_sessionmaker(),
            lease_duration_seconds=settings.DISPATCH_WORKER_LEASE_SECONDS,
            poll_interval_seconds=settings.DISPATCH_WORKER_POLL_INTERVAL_SECONDS,
        )
        worker_task = asyncio.create_task(worker.run_forever())
    yield
    if worker is not None and worker_task is not None:
        worker.stop()
        try:
            await asyncio.wait_for(worker_task, timeout=5.0)
        except TimeoutError:
            worker_task.cancel()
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

