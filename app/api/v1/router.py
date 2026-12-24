"""API v1 master router."""

from fastapi import APIRouter

from app.api.v1.endpoints import evaluations, health

api_router = APIRouter()
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(evaluations.router, prefix="/evaluations", tags=["Evaluations"])
