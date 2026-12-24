"""Client for Project 02: Hallucination Detector (Port 8001).

Implements strict validation against Shared Evidence Contract v1.0.0.
P02 is a stateless NLI inference service; request_id provides correlation.
Heuristic scores and thresholds are preserved without conversion to calibrated probabilities.
"""

from __future__ import annotations

import time
from typing import Any

from app.clients.base import BaseServiceClient, ServiceResponseError
from app.contracts.shared_evidence import (
    SharedEvidenceRequest,
    SharedVerificationResponse,
)
from app.core.logging import logger


class P02HallucinationClient(BaseServiceClient):
    """Client communicating with Project 02 NLI verification service."""

    async def check_health(self) -> dict[str, Any]:
        """Check P02 service health endpoint."""
        resp = await self.request("GET", "/health", is_retryable=True)
        return resp.json()

    async def check_ready(self, warmup: bool = False) -> dict[str, Any]:
        """Check P02 readiness probe."""
        resp = await self.request(
            "GET",
            f"/ready?warmup={'true' if warmup else 'false'}",
            is_retryable=True,
        )
        return resp.json()

    async def verify_evidence(
        self,
        payload: SharedEvidenceRequest | dict[str, Any],
        evaluation_run_id: str,
        correlation_id: str,
    ) -> SharedVerificationResponse:
        """Submit claims and retrieved evidence chunks for NLI entailment verification.

        P02 verification is stateless and idempotent; safe recomputation is supported.
        Strictly validates the response against SharedVerificationResponse.
        """
        # Validate request model
        req_obj = (
            payload
            if isinstance(payload, SharedEvidenceRequest)
            else SharedEvidenceRequest.model_validate(payload)
        )
        req_dict = req_obj.model_dump(mode="json", exclude_none=True)

        start_time = time.monotonic()
        resp = await self.request(
            method="POST",
            path="/api/v1/verifications",
            json=req_dict,
            evaluation_run_id=evaluation_run_id,
            correlation_id=correlation_id,
            is_retryable=True,  # Stateless recomputation is safe
        )
        elapsed = time.monotonic() - start_time
        data = resp.json()

        try:
            validated = SharedVerificationResponse.model_validate(data)
            logger.info(
                "P02 verification completed in %.2fs. Analysis ID: %s, Verifier: %s, "
                "Supported: %d, Contradicted: %d, Insufficient: %d, Conflicts: %d",
                elapsed,
                validated.analysis_id,
                validated.verifier,
                validated.summary.supported,
                validated.summary.contradicted,
                validated.summary.insufficient,
                validated.summary.conflict_count,
            )
            return validated
        except Exception as exc:
            raise ServiceResponseError(
                f"P02 verification response schema invalid: {exc}",
                status_code=resp.status_code,
                details={"raw_response": data},
            ) from exc
