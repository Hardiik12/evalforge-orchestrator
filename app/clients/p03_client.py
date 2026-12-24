"""Client for Project 03: LLM-as-a-Judge (Port 8002).

Enforces strict Pydantic contract validation against evalforge-llm-judge endpoints:
- Pointwise evaluation (/api/v1/evaluations/pointwise)
- Pairwise evaluation (/api/v1/evaluations/pairwise)
- Cross-project evaluation (/api/v1/ecosystem/evaluate)
- Ecosystem run execution (/api/v1/ecosystem/runs)
- Rubrics (/api/v1/rubrics)
- System prompts (/api/v1/prompts)
- Health & Readiness probes (/api/v1/health, /api/v1/ready)
"""

from __future__ import annotations

from typing import Any

from app.clients.base import BaseServiceClient, ServiceTimeoutError
from app.contracts.p03_contract import (
    P03CrossProjectEvaluationRequest,
    P03CrossProjectEvaluationResponse,
    P03PairwiseRequest,
    P03PairwiseResponse,
    P03PointwiseRequest,
    P03PointwiseResponse,
)
from app.core.logging import logger


class P03JudgeClient(BaseServiceClient):
    """Client communicating with Project 03 LLM Judge service with strict contract validation."""

    async def check_health(self) -> dict[str, Any]:
        """Check P03 service health via /api/v1/health."""
        resp = await self.request("GET", "/api/v1/health", is_retryable=True)
        return resp.json()

    async def check_ready(self) -> dict[str, Any]:
        """Check P03 service readiness via /api/v1/ready."""
        resp = await self.request("GET", "/api/v1/ready", is_retryable=True)
        return resp.json()

    async def get_default_rubric(self) -> dict[str, Any]:
        """Fetch the default 5-dimension rubric from P03."""
        resp = await self.request("GET", "/api/v1/rubrics/default", is_retryable=True)
        return resp.json()

    async def get_rubric(self, rubric_id: str, version: str | None = None) -> dict[str, Any]:
        """Fetch a specific rubric definition by ID and optional version."""
        params = {"version": version} if version else None
        resp = await self.request(
            "GET",
            f"/api/v1/rubrics/{rubric_id}",
            params=params,
            is_retryable=True,
        )
        return resp.json()

    async def list_prompt_templates(self) -> list[dict[str, Any]]:
        """Fetch registered prompt templates and their cryptographic fingerprints."""
        resp = await self.request("GET", "/api/v1/prompts", is_retryable=True)
        return resp.json()

    async def evaluate_pointwise(
        self,
        payload: P03PointwiseRequest | dict[str, Any],
        evaluation_run_id: str,
        correlation_id: str,
    ) -> P03PointwiseResponse:
        """Submit a pointwise evaluation request to P03.

        Strictly suppresses retries (is_retryable=False) because LLM evaluation
        invocations incur token expenditure.
        """
        if isinstance(payload, dict):
            validated_req = P03PointwiseRequest.model_validate(payload)
        else:
            validated_req = payload

        try:
            resp = await self.request(
                method="POST",
                path="/api/v1/evaluations/pointwise",
                json=validated_req.model_dump(mode="json"),
                evaluation_run_id=evaluation_run_id,
                correlation_id=correlation_id,
                is_retryable=False,
            )
            raw_data = resp.json()
            return P03PointwiseResponse.model_validate(raw_data)
        except ServiceTimeoutError as exc:
            logger.warning(
                "P03 pointwise evaluation timed out in-flight for run %s. Marking ambiguous.",
                evaluation_run_id,
            )
            exc.ambiguous_outcome = True
            raise

    async def evaluate_pairwise(
        self,
        payload: P03PairwiseRequest | dict[str, Any],
        evaluation_run_id: str,
        correlation_id: str,
    ) -> P03PairwiseResponse:
        """Submit a pairwise comparative evaluation request to P03.

        Strictly suppresses retries (is_retryable=False) to prevent double-billing.
        """
        if isinstance(payload, dict):
            validated_req = P03PairwiseRequest.model_validate(payload)
        else:
            validated_req = payload

        try:
            resp = await self.request(
                method="POST",
                path="/api/v1/evaluations/pairwise",
                json=validated_req.model_dump(mode="json"),
                evaluation_run_id=evaluation_run_id,
                correlation_id=correlation_id,
                is_retryable=False,
            )
            raw_data = resp.json()
            return P03PairwiseResponse.model_validate(raw_data)
        except ServiceTimeoutError as exc:
            logger.warning(
                "P03 pairwise evaluation timed out in-flight for run %s. Marking ambiguous.",
                evaluation_run_id,
            )
            exc.ambiguous_outcome = True
            raise

    async def evaluate_ecosystem_case(
        self,
        payload: P03CrossProjectEvaluationRequest | dict[str, Any],
        evaluation_run_id: str,
        correlation_id: str,
    ) -> P03CrossProjectEvaluationResponse:
        """Submit a cross-project evaluation request to P03 /api/v1/ecosystem/evaluate."""
        if isinstance(payload, dict):
            validated_req = P03CrossProjectEvaluationRequest.model_validate(payload)
        else:
            validated_req = payload

        try:
            resp = await self.request(
                method="POST",
                path="/api/v1/ecosystem/evaluate",
                json=validated_req.model_dump(mode="json"),
                evaluation_run_id=evaluation_run_id,
                correlation_id=correlation_id,
                is_retryable=False,
            )
            raw_data = resp.json()
            return P03CrossProjectEvaluationResponse.model_validate(raw_data)
        except ServiceTimeoutError as exc:
            logger.warning(
                "P03 cross-project evaluation timed out for run %s. Marking ambiguous.",
                evaluation_run_id,
            )
            exc.ambiguous_outcome = True
            raise

    async def execute_ecosystem_run(
        self,
        payload: dict[str, Any],
        evaluation_run_id: str,
        correlation_id: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Submit multi-case ecosystem evaluation run to Project 03."""
        resp = await self.request(
            method="POST",
            path="/api/v1/ecosystem/runs",
            json=payload,
            evaluation_run_id=evaluation_run_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
            is_retryable=False,
        )
        return resp.json()

    async def cancel_run(
        self,
        run_id: str,
        evaluation_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Cancel an active LLM Judge evaluation run."""
        resp = await self.request(
            method="POST",
            path=f"/api/v1/runs/{run_id}/cancel",
            evaluation_run_id=evaluation_run_id,
            is_retryable=True,
        )
        return resp.json()
