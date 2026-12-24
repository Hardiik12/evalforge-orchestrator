"""Client for Project 04: Prompt Testing Framework (Port 8003).

Provides typed access to P04 prompt versioning, suite snapshots, execution creation,
analytical summaries, case results, provider attempts, and assertion records.
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.clients.base import BaseServiceClient
from app.contracts.p04_contract import (
    P04ExecutionCreateRequest,
    P04ExecutionRunResponse,
    P04ExecutionSummaryResponse,
    P04PromptVersionResponse,
    P04SuiteSnapshotResponse,
)


class P04PromptTestingClient(BaseServiceClient):
    """Client communicating with Project 04 Prompt Testing service over HTTP."""

    async def check_health(self) -> dict[str, Any]:
        """Check P04 service health status."""
        resp = await self.request("GET", "/health", is_retryable=True)
        return resp.json()

    async def get_prompt_family(
        self,
        family_id: str,
        evaluation_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve details of a prompt family by ID or slug."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/prompts/{family_id}",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return resp.json()

    async def get_prompt_version(
        self,
        family_id: str,
        version: str,
        evaluation_run_id: str | None = None,
    ) -> P04PromptVersionResponse:
        """Fetch prompt version metadata by version number or version ID."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/prompts/{family_id}/versions/{version}",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P04PromptVersionResponse.model_validate(resp.json())

    async def list_prompt_versions(
        self,
        family_id: str,
        status: str | None = None,
        evaluation_run_id: str | None = None,
    ) -> list[P04PromptVersionResponse]:
        """List versions for a prompt family."""
        params: dict[str, Any] = {}
        if status:
            params["status"] = status
        resp = await self.request(
            method="GET",
            path=f"/api/v1/prompts/{family_id}/versions",
            params=params,
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return [P04PromptVersionResponse.model_validate(v) for v in resp.json()]

    async def get_snapshot(
        self,
        snapshot_id: str,
        evaluation_run_id: str | None = None,
    ) -> P04SuiteSnapshotResponse:
        """Fetch frozen test suite snapshot details and fingerprint."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/snapshots/{snapshot_id}",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P04SuiteSnapshotResponse.model_validate(resp.json())

    async def list_snapshots(
        self,
        suite_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
        evaluation_run_id: str | None = None,
    ) -> list[P04SuiteSnapshotResponse]:
        """List all suite snapshots matching optional suite ID."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if suite_id:
            params["suite_id"] = suite_id
        resp = await self.request(
            method="GET",
            path="/api/v1/snapshots",
            params=params,
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return [P04SuiteSnapshotResponse.model_validate(s) for s in resp.json()]

    async def verify_snapshot(
        self,
        snapshot_id: str,
        evaluation_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Verify the cryptographic SHA-256 fingerprint of a snapshot."""
        resp = await self.request(
            method="POST",
            path=f"/api/v1/snapshots/{snapshot_id}/verify",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return resp.json()

    async def create_execution(
        self,
        payload: P04ExecutionCreateRequest | dict[str, Any],
        evaluation_run_id: str,
        correlation_id: str,
        idempotency_key: str | None = None,
    ) -> P04ExecutionRunResponse:
        """Queue and dispatch an execution run in Project 04.

        Marked is_retryable=False to guarantee blind retries are never dispatched
        upon ambiguous timeout, preventing duplicate LLM provider charges.
        """
        data = payload.model_dump(mode="json") if isinstance(payload, P04ExecutionCreateRequest) else payload
        resp = await self.request(
            method="POST",
            path="/api/v1/executions",
            json=data,
            evaluation_run_id=evaluation_run_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
            is_retryable=False,
        )
        return P04ExecutionRunResponse.model_validate(resp.json())

    async def get_execution(
        self,
        execution_id: str,
        evaluation_run_id: str | None = None,
    ) -> P04ExecutionRunResponse:
        """Fetch execution run status and lifecycle state."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/executions/{execution_id}",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P04ExecutionRunResponse.model_validate(resp.json())

    async def get_summary(
        self,
        execution_id: str,
        evaluation_run_id: str | None = None,
    ) -> P04ExecutionSummaryResponse:
        """Fetch execution nested metrics summary (cases, tokens, latency, assertions, costs)."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/executions/{execution_id}/summary",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return P04ExecutionSummaryResponse.model_validate(resp.json())

    async def list_cases(
        self,
        execution_id: str,
        evaluation_run_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch individual case results for an execution run."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if status:
            params["status"] = status
        resp = await self.request(
            method="GET",
            path=f"/api/v1/executions/{execution_id}/cases",
            params=params,
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return resp.json()

    async def list_case_assertions(
        self,
        execution_id: str,
        case_result_id: str,
        evaluation_run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch evaluated assertions for a specific test case."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/executions/{execution_id}/cases/{case_result_id}/assertions",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return resp.json()

    async def list_case_attempts(
        self,
        execution_id: str,
        case_result_id: str,
        evaluation_run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch provider attempts and retry telemetry for a specific case."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/executions/{execution_id}/cases/{case_result_id}/attempts",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return resp.json()

    async def cancel_execution(
        self,
        execution_id: str,
        evaluation_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Request cooperative cancellation for a queued or in-flight execution."""
        resp = await self.request(
            method="POST",
            path=f"/api/v1/executions/{execution_id}/cancel",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return resp.json()

    async def poll_execution_until_terminal(
        self,
        execution_id: str,
        poll_interval_s: float = 0.1,
        max_timeout_s: float = 30.0,
        evaluation_run_id: str | None = None,
    ) -> P04ExecutionRunResponse:
        """Poll execution run until terminal status reached or timeout expires."""
        terminal_statuses = {"COMPLETED", "COMPLETED_WITH_FAILURES", "FAILED", "CANCELLED"}
        elapsed = 0.0

        while elapsed < max_timeout_s:
            run = await self.get_execution(execution_id, evaluation_run_id=evaluation_run_id)
            if run.status in terminal_statuses:
                return run
            await asyncio.sleep(poll_interval_s)
            elapsed += poll_interval_s

        # Final check
        run = await self.get_execution(execution_id, evaluation_run_id=evaluation_run_id)
        return run
