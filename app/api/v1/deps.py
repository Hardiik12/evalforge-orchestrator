"""Dependency injection providers and inbound authentication for API v1 routes."""

from collections.abc import AsyncGenerator

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import verify_service_token
from app.db.session import get_db_session
from app.services.orchestration.orchestrator_service import OrchestrationService


async def require_service_token(
    x_evalforge_service_token: str | None = Header(
        default=None,
        alias="X-EvalForge-Service-Token",
    ),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> None:
    """Enforce constant-time inbound service token authentication.

    Accepts either `X-EvalForge-Service-Token: <token>` or `Authorization: Bearer <token>`.
    Rejects missing, malformed, or conflicting dual headers with HTTP 401.
    Fails closed with HTTP 500 if `SERVICE_SECRET_TOKEN` is blank.
    """
    settings = get_settings()
    expected_token = (settings.SERVICE_SECRET_TOKEN or "").strip()
    if not expected_token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Service authentication token is not configured",
        )

    header_token: str | None = None
    if isinstance(x_evalforge_service_token, str):
        stripped_header = x_evalforge_service_token.strip()
        if not stripped_header:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Empty X-EvalForge-Service-Token header",
            )
        header_token = stripped_header

    bearer_token: str | None = None
    if isinstance(authorization, str):
        parts = authorization.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Authorization header format; expected Bearer token",
            )
        bearer_token = parts[1].strip()

    if header_token is not None and bearer_token is not None:
        if not verify_service_token(header_token, bearer_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Conflicting authentication credentials provided",
            )
        provided_token = header_token
    else:
        provided_token = header_token if header_token is not None else bearer_token

    if not provided_token or not verify_service_token(provided_token, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing service authentication token",
        )


async def get_orchestrator_service(
    session: AsyncSession = Depends(get_db_session),
) -> AsyncGenerator[OrchestrationService, None]:
    """Dependency provider yielding OrchestrationService."""
    yield OrchestrationService(session=session)
