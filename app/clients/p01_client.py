"""Client for Project 01: RAG Evaluation System (Port 8000).

Provides structured request submission, strict response validation, provenance preservation,
and non-retryable POST timeout handling to guard against downstream duplicate execution.
"""

from __future__ import annotations

import time
from typing import Any

from app.clients.base import BaseServiceClient, ServiceResponseError, ServiceTimeoutError
from app.contracts.p01_contract import P01EvaluationRequest, P01EvaluationRunOut
from app.core.logging import logger


class P01RAGClient(BaseServiceClient):
    """Client communicating with Project 01 RAG evaluation service."""

    async def check_health(self) -> dict[str, Any]:
        """Check P01 service health endpoint."""
        resp = await self.request("GET", "/health", is_retryable=True)
        return resp.json()

    async def execute_evaluation(
        self,
        payload: P01EvaluationRequest | dict[str, Any],
        evaluation_run_id: str,
        correlation_id: str,
    ) -> P01EvaluationRunOut:
        """Submit retrieval evaluation run to Project 01.

        Enforces strict schema validation. Creation POST is non-idempotent;
        network read timeouts trigger OUTCOME_UNKNOWN without blind retries.
        """
        # Validate request model
        req_obj = (
            payload
            if isinstance(payload, P01EvaluationRequest)
            else P01EvaluationRequest.model_validate(payload)
        )
        req_dict = req_obj.model_dump(mode="json", exclude_none=True)

        start_time = time.monotonic()
        try:
            resp = await self.request(
                method="POST",
                path="/api/v1/evaluations",
                json=req_dict,
                evaluation_run_id=evaluation_run_id,
                correlation_id=correlation_id,
                is_retryable=False,  # P01 creation is non-idempotent
            )
        except ServiceTimeoutError as exc:
            # Creation POST timed out in flight: ambiguous downstream outcome
            elapsed = time.monotonic() - start_time
            logger.error(
                "P01 evaluation creation timed out after %.2fs for run %s (corr: %s). "
                "Downstream execution ID unknown; suppressing blind retry.",
                elapsed, evaluation_run_id, correlation_id,
            )
            exc.details = {
                "ambiguous_outcome": True,
                "project_id": "project_01_rag",
                "request_payload": req_dict,
                "correlation_id": correlation_id,
                "elapsed_seconds": elapsed,
            }
            raise

        elapsed = time.monotonic() - start_time
        data = resp.json()

        try:
            validated = P01EvaluationRunOut.model_validate(data)
            logger.info(
                "P01 evaluation completed in %.2fs. Run ID: %s, Status: %s, Cases: %d",
                elapsed, validated.run_id, validated.status, len(validated.case_results),
            )
            return validated
        except Exception as exc:
            raise ServiceResponseError(
                f"P01 response validation error: {exc}",
                status_code=resp.status_code,
                details={"raw_response": data},
            ) from exc

    async def get_evaluation(
        self,
        run_id: str,
        evaluation_run_id: str | None = None,
        correlation_id: str | None = None,
    ) -> P01EvaluationRunOut:
        """Fetch completed evaluation run details from Project 01 by its execution run_id."""
        resp = await self.request(
            method="GET",
            path=f"/api/v1/evaluations/{run_id}",
            evaluation_run_id=evaluation_run_id,
            correlation_id=correlation_id,
            is_retryable=True,
        )
        data = resp.json()
        try:
            return P01EvaluationRunOut.model_validate(data)
        except Exception as exc:
            raise ServiceResponseError(
                f"P01 get_evaluation response schema invalid: {exc}",
                status_code=resp.status_code,
                details={"raw_response": data},
            ) from exc
