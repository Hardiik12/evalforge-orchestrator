"""Health and readiness probes."""

from typing import Any

from fastapi import APIRouter

from app.core.config import get_settings

router = APIRouter()


@router.get("/health", tags=["system"])
async def health() -> dict[str, Any]:
    """Basic liveness probe."""
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.PROJECT_NAME,
        "version": settings.CONTRACT_VERSION,
        "environment": settings.ENVIRONMENT,
    }


@router.get("/ready", tags=["system"])
async def ready() -> dict[str, Any]:
    """Readiness probe verifying database connectivity."""
    settings = get_settings()
    from sqlalchemy import text

    from app.db.session import get_engine

    engine = get_engine()
    db_ok = False
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            db_ok = True
    except Exception as exc:
        from app.core.logging import logger

        logger.error("Readiness database check failed: %s", exc)
        return {
            "status": "degraded",
            "service": settings.PROJECT_NAME,
            "database_connected": False,
            "error": "database_unavailable",
        }

    return {
        "status": "ok",
        "service": settings.PROJECT_NAME,
        "database_connected": db_ok,
    }
