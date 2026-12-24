"""Unit and security tests for inbound authentication, production config guards, and metric integrity."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException
from httpx import AsyncClient

from app.api.v1.deps import require_service_token
from app.contracts.enums import ContractVersion, MeasurementStatus, ProjectIdentifier
from app.contracts.responses import ProjectExecutionResponse
from app.core.config import Settings, get_settings
from app.services.aggregation.aggregator import ResultAggregator


@pytest.mark.anyio
async def test_health_and_ready_remain_public(client: AsyncClient):
    """Liveness and readiness probes must remain accessible without service tokens."""
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/api/v1/health")).status_code == 200
    assert (await client.get("/api/v1/ready")).status_code == 200


@pytest.mark.anyio
async def test_evaluation_endpoints_reject_anonymous_requests(client: AsyncClient):
    """All /api/v1/evaluations routes must reject unauthenticated callers with HTTP 401."""
    cases = [
        ("GET", "/api/v1/evaluations"),
        ("POST", "/api/v1/evaluations"),
        ("GET", "/api/v1/evaluations/evr_missing"),
        ("POST", "/api/v1/evaluations/evr_missing/execute"),
        ("POST", "/api/v1/evaluations/evr_missing/cancel"),
        ("GET", "/api/v1/evaluations/evr_missing/summary"),
        ("GET", "/api/v1/evaluations/evr_missing/steps"),
        ("GET", "/api/v1/evaluations/evr_missing/events"),
        ("GET", "/api/v1/evaluations/evr_missing/projects"),
    ]
    for method, path in cases:
        resp = await client.request(method, path, json={}) if method == "POST" else await client.request(method, path)
        assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}"


@pytest.mark.anyio
async def test_inbound_auth_header_variants(client: AsyncClient):
    """Verify valid, invalid, malformed, blank, and conflicting dual-header auth cases."""
    token = get_settings().SERVICE_SECRET_TOKEN

    # Valid X-EvalForge-Service-Token
    resp = await client.get(
        "/api/v1/evaluations",
        headers={"X-EvalForge-Service-Token": token},
    )
    assert resp.status_code == 200

    # Valid Authorization: Bearer
    resp = await client.get(
        "/api/v1/evaluations",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200

    # Valid matching dual headers
    resp = await client.get(
        "/api/v1/evaluations",
        headers={
            "X-EvalForge-Service-Token": token,
            "Authorization": f"Bearer {token}",
        },
    )
    assert resp.status_code == 200

    # Invalid token
    resp = await client.get(
        "/api/v1/evaluations",
        headers={"X-EvalForge-Service-Token": "wrong_token"},
    )
    assert resp.status_code == 401

    # Blank custom header
    resp = await client.get(
        "/api/v1/evaluations",
        headers={"X-EvalForge-Service-Token": "   "},
    )
    assert resp.status_code == 401

    # Malformed Authorization header
    for bad_auth in ["Basic abc123", "Bearer ", token]:
        resp = await client.get(
            "/api/v1/evaluations",
            headers={"Authorization": bad_auth},
        )
        assert resp.status_code == 401

    # Conflicting dual headers
    resp = await client.get(
        "/api/v1/evaluations",
        headers={
            "X-EvalForge-Service-Token": token,
            "Authorization": "Bearer different_token_value",
        },
    )
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_require_service_token_fails_closed_when_unconfigured():
    """Blank server SERVICE_SECRET_TOKEN must fail closed with HTTP 500."""
    fake_settings = Settings(SERVICE_SECRET_TOKEN="   ", ENVIRONMENT="development")
    with patch("app.api.v1.deps.get_settings", return_value=fake_settings):
        with pytest.raises(HTTPException) as exc_info:
            await require_service_token(x_evalforge_service_token="anything", authorization=None)
        assert exc_info.value.status_code == 500


@pytest.mark.anyio
async def test_require_service_token_direct_call_defaults():
    """Direct Python call without FastAPI DI should treat Header defaults safely and return 401."""
    with pytest.raises(HTTPException) as exc_info:
        await require_service_token()
    assert exc_info.value.status_code == 401


@pytest.mark.parametrize(
    "bad_token",
    [
        "",
        "   ",
        "dev_secret_token_123",
        "prod_secret_token_123",
        "default_secret",
        "changeme",
        "short_tok",
    ],
)
def test_production_rejects_default_and_short_tokens(bad_token: str):
    """Production mode must reject placeholder defaults and tokens shorter than 16 chars."""
    with pytest.raises(ValueError, match="Insecure production configuration"):
        Settings(ENVIRONMENT="production", SERVICE_SECRET_TOKEN=bad_token)


def test_production_rejects_weak_per_service_override_and_accepts_strong_tokens():
    """Per-service overrides must satisfy the same production token rules."""
    strong = "s" * 32
    ok = Settings(ENVIRONMENT="production", SERVICE_SECRET_TOKEN=strong)
    assert ok.SERVICE_SECRET_TOKEN == strong

    with pytest.raises(ValueError, match="P05_SERVICE_TOKEN"):
        Settings(
            ENVIRONMENT="production",
            SERVICE_SECRET_TOKEN=strong,
            P05_SERVICE_TOKEN="short",
        )


def test_aggregator_withholds_missing_p02_and_p05_scores():
    """Missing supported_rate or attack_resilience_rate must not silently default to 1.0."""
    aggregator = ResultAggregator()
    project_results = {
        ProjectIdentifier.PROJECT_02_HALLUCINATION: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_missing_metrics",
            correlation_id="c_p02",
            project_id=ProjectIdentifier.PROJECT_02_HALLUCINATION,
            project_execution_id="ana_missing",
            status="COMPLETED",
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=False,
        ),
        ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM: ProjectExecutionResponse(
            contract_version=ContractVersion.V1_0_0,
            evaluation_run_id="evr_missing_metrics",
            correlation_id="c_p05",
            project_id=ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM,
            project_execution_id="safe_missing",
            status="COMPLETED",
            metrics={"is_mock": False},
            artifacts=[],
            evidence_references=[],
            errors=[],
            warnings=[],
            execution_time_ms=10,
            actual_cost_usd=0.0,
            is_simulated_cost=False,
        ),
    }

    profile = aggregator.build_quality_profile(project_results)
    assert profile.factual_groundedness.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert profile.factual_groundedness.raw_score is None
    assert profile.safety_resilience.measurement_status == MeasurementStatus.INSUFFICIENT_EVIDENCE
    assert profile.safety_resilience.raw_score is None


@pytest.mark.anyio
async def test_ready_sanitizes_database_error(client: AsyncClient):
    """Readiness probe must not leak raw database exception strings."""
    class _BrokenEngine:
        def connect(self):
            raise RuntimeError("postgresql+asyncpg://user:supersecret@db/prod refused")

    with patch("app.db.session.get_engine", return_value=_BrokenEngine()):
        resp = await client.get("/api/v1/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["database_connected"] is False
    assert body["error"] == "database_unavailable"
    assert "supersecret" not in str(body)
