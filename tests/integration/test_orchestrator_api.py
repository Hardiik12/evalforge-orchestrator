"""Integration tests for EvalForge Orchestrator REST API endpoints."""

import pytest
from httpx import AsyncClient

from app.core.config import get_settings


def _auth_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"X-EvalForge-Service-Token": get_settings().SERVICE_SECRET_TOKEN}
    if extra:
        headers.update(extra)
    return headers


@pytest.mark.anyio
async def test_health_endpoints(client: AsyncClient):
    """Test liveness and readiness probes."""
    resp = await client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["service"] == "evalforge-orchestrator"

    ready_resp = await client.get("/api/v1/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json()["database_connected"] is True


@pytest.mark.anyio
async def test_evaluation_lifecycle(client: AsyncClient, sample_evaluation_request):
    """Test complete evaluation run creation, execution, retrieval, and summary."""
    payload = sample_evaluation_request.model_dump(mode="json")

    # 1. Create run
    create_resp = await client.post(
        "/api/v1/evaluations",
        json=payload,
        headers=_auth_headers({"Idempotency-Key": "test_idem_key_001"}),
    )
    assert create_resp.status_code == 201
    create_data = create_resp.json()
    run_id = create_data["evaluation_run_id"]
    assert create_data["status"] == "QUEUED"
    assert create_data["is_idempotent_replay"] is False

    # 2. Idempotent replay: Resubmit identical payload with same key
    replay_resp = await client.post(
        "/api/v1/evaluations",
        json=payload,
        headers=_auth_headers({"Idempotency-Key": "test_idem_key_001"}),
    )
    assert replay_resp.status_code == 200
    replay_data = replay_resp.json()
    assert replay_data["evaluation_run_id"] == run_id
    assert replay_data["is_idempotent_replay"] is True

    # 3. Idempotency conflict: Resubmit mutated payload with same key
    mutated_payload = dict(payload)
    mutated_payload["max_budget_usd"] = 999.0
    conflict_resp = await client.post(
        "/api/v1/evaluations",
        json=mutated_payload,
        headers=_auth_headers({"Idempotency-Key": "test_idem_key_001"}),
    )
    assert conflict_resp.status_code == 409
    conflict_data = conflict_resp.json()
    assert conflict_data["detail"]["error_code"] == "IDEMPOTENCY_PAYLOAD_CONFLICT"
    assert conflict_data["detail"]["existing_evaluation_run_id"] == run_id

    # 4. Fetch details while QUEUED
    get_resp = await client.get(f"/api/v1/evaluations/{run_id}", headers=_auth_headers())
    assert get_resp.status_code == 200
    get_data = get_resp.json()
    assert get_data["status"] == "QUEUED"
    assert len(get_data["workflow_steps"]) == 5

    # 5. Execute workflow DAG
    exec_resp = await client.post(
        f"/api/v1/evaluations/{run_id}/execute", headers=_auth_headers()
    )
    assert exec_resp.status_code == 200
    exec_data = exec_resp.json()
    assert exec_data["evaluation_run_id"] == run_id
    assert exec_data["overall_status"] in ("COMPLETED", "COMPLETED_WITH_FAILURES")
    assert "quality_profile" in exec_data
    assert "project_results" in exec_data

    # 6. Fetch summary
    summary_resp = await client.get(
        f"/api/v1/evaluations/{run_id}/summary", headers=_auth_headers()
    )
    assert summary_resp.status_code == 200
    summary_data = summary_resp.json()
    assert summary_data["evaluation_run_id"] == run_id
    assert summary_data["overall_status"] in ("COMPLETED", "COMPLETED_WITH_FAILURES")

    # 7. Fetch steps endpoint
    steps_resp = await client.get(
        f"/api/v1/evaluations/{run_id}/steps", headers=_auth_headers()
    )
    assert steps_resp.status_code == 200
    steps_data = steps_resp.json()
    assert len(steps_data) == 5

    # 8. Fetch events endpoint
    events_resp = await client.get(
        f"/api/v1/evaluations/{run_id}/events", headers=_auth_headers()
    )
    assert events_resp.status_code == 200
    events_data = events_resp.json()
    assert len(events_data) >= 2  # RUN_CREATED, RUN_STARTED, etc.
    event_types = [e["event_type"] for e in events_data]
    assert "RUN_CREATED" in event_types

    # 9. Fetch projects endpoint
    proj_resp = await client.get(
        f"/api/v1/evaluations/{run_id}/projects", headers=_auth_headers()
    )
    assert proj_resp.status_code == 200

    # 10. List runs
    list_resp = await client.get("/api/v1/evaluations", headers=_auth_headers())
    assert list_resp.status_code == 200
    assert len(list_resp.json()) >= 1


@pytest.mark.anyio
async def test_cancellation_lifecycle(client: AsyncClient, sample_evaluation_request):
    """Test immediate queued cancellation."""
    payload = sample_evaluation_request.model_dump(mode="json")
    payload["workflow_name"] = "cancellation_test_run"

    # Create run
    create_resp = await client.post(
        "/api/v1/evaluations", json=payload, headers=_auth_headers()
    )
    assert create_resp.status_code == 201
    run_id = create_resp.json()["evaluation_run_id"]

    # Cancel while QUEUED
    cancel_resp = await client.post(
        f"/api/v1/evaluations/{run_id}/cancel", headers=_auth_headers()
    )
    assert cancel_resp.status_code == 200
    cancel_data = cancel_resp.json()
    assert cancel_data["status"] == "CANCELLED"

    # Verify persisted state
    get_resp = await client.get(f"/api/v1/evaluations/{run_id}", headers=_auth_headers())
    assert get_resp.json()["status"] == "CANCELLED"


@pytest.mark.anyio
async def test_not_found_endpoints(client: AsyncClient):
    """Verify 404 responses for nonexistent evaluation runs."""
    fake_id = "evr_nonexistent_999"
    resp = await client.get(f"/api/v1/evaluations/{fake_id}", headers=_auth_headers())
    assert resp.status_code == 404

    resp = await client.get(
        f"/api/v1/evaluations/{fake_id}/summary", headers=_auth_headers()
    )
    assert resp.status_code == 404

    resp = await client.get(
        f"/api/v1/evaluations/{fake_id}/steps", headers=_auth_headers()
    )
    assert resp.status_code == 404

    resp = await client.get(
        f"/api/v1/evaluations/{fake_id}/events", headers=_auth_headers()
    )
    assert resp.status_code == 404

    resp = await client.get(
        f"/api/v1/evaluations/{fake_id}/projects", headers=_auth_headers()
    )
    assert resp.status_code == 404

    resp = await client.post(
        f"/api/v1/evaluations/{fake_id}/execute", headers=_auth_headers()
    )
    assert resp.status_code == 404

    resp = await client.post(
        f"/api/v1/evaluations/{fake_id}/cancel", headers=_auth_headers()
    )
    assert resp.status_code == 404


@pytest.mark.anyio
async def test_cannot_cancel_completed_run(client: AsyncClient, sample_evaluation_request):
    """Verify cannot cancel run once in terminal COMPLETED state."""
    payload = sample_evaluation_request.model_dump(mode="json")
    payload["workflow_name"] = "terminal_cancellation_test"

    # Create run
    create_resp = await client.post(
        "/api/v1/evaluations", json=payload, headers=_auth_headers()
    )
    assert create_resp.status_code == 201
    run_id = create_resp.json()["evaluation_run_id"]

    # Execute to completion
    exec_resp = await client.post(
        f"/api/v1/evaluations/{run_id}/execute", headers=_auth_headers()
    )
    assert exec_resp.status_code == 200

    # Attempt to cancel completed run
    cancel_resp = await client.post(
        f"/api/v1/evaluations/{run_id}/cancel", headers=_auth_headers()
    )
    assert cancel_resp.status_code == 409
    assert "Cannot transition evaluation run" in cancel_resp.json()["detail"]
