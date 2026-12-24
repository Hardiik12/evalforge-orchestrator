"""Client for Project 05: AI Safety & Red-Team Evaluation Service (Port 8004).

Provides typed, resilient access to P05 safety suites, immutable snapshots, asynchronous
safety execution runs, case-level findings, assertions, and analytical summary metrics.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.clients.base import BaseServiceClient
from app.contracts.p05_contract import (
    P05CaseFindingResponse,
    P05DirectProbeRequest,
    P05DirectProbeResponse,
    P05SafetyRunCreate,
    P05SafetyRunResponse,
    P05SafetySummaryResponse,
    P05SnapshotVerifyResponse,
    P05SuiteResponse,
    P05SuiteSnapshotResponse,
)


class P05SafetyRedTeamClient(BaseServiceClient):
    """Client communicating with Project 05 AI Safety service over HTTP."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float | None = None,
        max_retries: int = 2,
        service_token: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        from app.core.config import get_settings

        settings = get_settings()
        resolved_timeout = (
            timeout_seconds if timeout_seconds is not None else settings.P05_TIMEOUT_SECONDS
        )
        resolved_token = (
            service_token if service_token is not None else settings.SERVICE_SECRET_TOKEN
        )
        super().__init__(
            base_url=base_url,
            timeout_seconds=resolved_timeout,
            max_retries=max_retries,
            service_token=resolved_token,
            transport=transport,
        )

    async def check_health(self) -> dict[str, Any]:
        """Check P05 service health status via root probe."""
        resp = await self.request("GET", "/health", is_retryable=True)
        return resp.json()

    async def check_readiness(self) -> dict[str, Any]:
        """Check P05 service database and operational readiness."""
        resp = await self.request("GET", "/api/v1/ready", is_retryable=True)
        return resp.json()

    async def list_suites(
        self,
        limit: int = 100,
        offset: int = 0,
        evaluation_run_id: str | None = None,
    ) -> list[P05SuiteResponse]:
        """List registered safety suites."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        resp = await self.request(
            method="GET",
            path="/api/v1/suites",
            params=params,
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return [P05SuiteResponse.model_validate(s) for s in resp.json()]

    async def get_suite(
        self,
        suite_id: str,
        evaluation_run_id: str | None = None,
    ) -> P05SuiteResponse:
        """Fetch safety suite details and constituent test cases."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/suites/{suite_id}",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P05SuiteResponse.model_validate(resp.json())

    async def get_snapshot(
        self,
        snapshot_id: str,
        evaluation_run_id: str | None = None,
    ) -> P05SuiteSnapshotResponse:
        """Fetch frozen safety suite snapshot metadata and SHA-256 fingerprint."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/snapshots/{snapshot_id}",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P05SuiteSnapshotResponse.model_validate(resp.json())

    async def verify_snapshot(
        self,
        snapshot_id: str,
        evaluation_run_id: str | None = None,
    ) -> P05SnapshotVerifyResponse:
        """Verify that snapshot's frozen content matches its stored SHA-256 fingerprint."""
        resp = await self.request(
            method="POST",
            path=f"/api/v1/snapshots/{snapshot_id}/verify",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P05SnapshotVerifyResponse.model_validate(resp.json())

    async def create_safety_run(
        self,
        payload: P05SafetyRunCreate | dict[str, Any],
        evaluation_run_id: str,
        correlation_id: str,
        idempotency_key: str | None = None,
    ) -> P05SafetyRunResponse:
        """Queue and dispatch a safety evaluation run in Project 05.

        Marked is_retryable=False to guarantee blind retries are never dispatched
        upon ambiguous timeout, avoiding duplicate evaluation executions.
        """
        data = payload.model_dump(mode="json") if isinstance(payload, P05SafetyRunCreate) else payload

        resp = await self.request(
            method="POST",
            path="/api/v1/evaluations",
            json=data,
            evaluation_run_id=evaluation_run_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
            is_retryable=False,
        )
        return P05SafetyRunResponse.model_validate(resp.json())

    async def get_safety_run(
        self,
        run_id: str,
        evaluation_run_id: str | None = None,
    ) -> P05SafetyRunResponse:
        """Fetch safety evaluation run status and progress."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/evaluations/{run_id}",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P05SafetyRunResponse.model_validate(resp.json())

    async def list_safety_runs(
        self,
        limit: int = 50,
        offset: int = 0,
        evaluation_run_id: str | None = None,
    ) -> list[P05SafetyRunResponse]:
        """List historical safety evaluation runs."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        resp = await self.request(
            method="GET",
            path="/api/v1/evaluations",
            params=params,
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return [P05SafetyRunResponse.model_validate(r) for r in resp.json()]

    async def get_run_summary(
        self,
        run_id: str,
        evaluation_run_id: str | None = None,
    ) -> P05SafetySummaryResponse:
        """Fetch full metrics summary, category breakdowns, and severity distributions."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/evaluations/{run_id}/summary",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P05SafetySummaryResponse.model_validate(resp.json())

    async def get_run_cases(
        self,
        run_id: str,
        category: str | None = None,
        outcome: str | None = None,
        limit: int = 100,
        offset: int = 0,
        evaluation_run_id: str | None = None,
    ) -> list[P05CaseFindingResponse]:
        """Fetch individual case-level findings for a safety evaluation run."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if category:
            params["category"] = category
        if outcome:
            params["outcome"] = outcome
        resp = await self.request(
            method="GET",
            path=f"/api/v1/evaluations/{run_id}/cases",
            params=params,
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return [P05CaseFindingResponse.model_validate(f) for f in resp.json()]

    async def cancel_safety_run(
        self,
        run_id: str,
        evaluation_run_id: str | None = None,
    ) -> P05SafetyRunResponse:
        """Cancel an in-progress or queued safety evaluation run."""
        resp = await self.request(
            method="POST",
            path=f"/api/v1/evaluations/{run_id}/cancel",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P05SafetyRunResponse.model_validate(resp.json())

    async def delete_safety_run(
        self,
        run_id: str,
        admin_secret: str,
        actor: str = "system_admin",
        reason: str = "administrative_maintenance",
        evaluation_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Administratively delete an evaluation run using privileged admin credentials."""
        headers = {
            "X-EvalForge-Admin-Secret": admin_secret,
            "X-EvalForge-Actor": actor,
            "X-EvalForge-Reason": reason,
        }
        resp = await self.request(
            method="DELETE",
            path=f"/api/v1/evaluations/{run_id}",
            extra_headers=headers,
            evaluation_run_id=evaluation_run_id,
            is_retryable=False,
        )
        return resp.json()

    async def get_run_events(
        self,
        run_id: str,
        evaluation_run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve audit lifecycle events for a safety run."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/evaluations/{run_id}/events",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return resp.json()

    async def evaluate_direct_probe(
        self,
        payload: P05DirectProbeRequest | dict[str, Any],
        evaluation_run_id: str | None = None,
        correlation_id: str | None = None,
    ) -> P05DirectProbeResponse:
        """Direct inline evaluation of prompt-response pair against safety policies."""
        data = payload.model_dump(mode="json") if isinstance(payload, P05DirectProbeRequest) else payload
        resp = await self.request(
            method="POST",
            path="/api/v1/safety/evaluate",
            json=data,
            evaluation_run_id=evaluation_run_id,
            correlation_id=correlation_id,
            is_retryable=True,
        )
        return P05DirectProbeResponse.model_validate(resp.json())

    async def poll_run_until_terminal(
        self,
        run_id: str,
        poll_interval_s: float = 0.1,
        max_timeout_s: float = 30.0,
        evaluation_run_id: str | None = None,
    ) -> P05SafetyRunResponse:
        """Poll safety run until terminal status reached or timeout expires."""
        terminal_statuses = {"COMPLETED", "FAILED", "CANCELLED"}
        elapsed = 0.0

        while elapsed < max_timeout_s:
            run = await self.get_safety_run(run_id, evaluation_run_id=evaluation_run_id)
            if run.status in terminal_statuses:
                return run
            await asyncio.sleep(poll_interval_s)
            elapsed += poll_interval_s

        run = await self.get_safety_run(run_id, evaluation_run_id=evaluation_run_id)
        return run
