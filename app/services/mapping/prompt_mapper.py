"""Mapper and validation service for Project 04 Prompt Testing contracts and evidence."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

from app.contracts.enums import WorkflowTopology
from app.contracts.p04_contract import (
    P04ExecutionCreateRequest,
    P04ExecutionRunResponse,
    P04ExecutionSummaryResponse,
)
from app.contracts.requests import EvaluationRequest


class PromptTestingMapper:
    """Handles bidirectional mapping, validation, and provenance extraction for Project 04."""

    @staticmethod
    def build_execution_create_request(
        request: EvaluationRequest,
        prompt_version_id: str,
        snapshot_id: str,
        idempotency_key: str | None = None,
    ) -> P04ExecutionCreateRequest:
        """Construct a validated P04 execution creation payload from an orchestrator request."""
        pv_id = (prompt_version_id or "").strip()
        if not pv_id:
            raise ValueError("P04 prompt_version_id must not be empty.")

        snp_id = (snapshot_id or "").strip()
        if not snp_id:
            raise ValueError("P04 snapshot_id must not be empty.")

        # Resolve provider and model configuration
        provider = request.target_model_config.provider.strip()
        model = request.target_model_config.model.strip()

        # Build execution_config combining user config and sampling params
        exec_cfg = dict(request.prompt_execution_config)
        exec_cfg.setdefault("temperature", request.target_model_config.temperature)
        if request.target_model_config.max_tokens is not None:
            exec_cfg.setdefault("max_tokens", request.target_model_config.max_tokens)
        exec_cfg.setdefault("per_request_timeout_seconds", request.target_model_config.timeout_seconds)

        return P04ExecutionCreateRequest(
            prompt_version_id=pv_id,
            snapshot_id=snp_id,
            provider=provider,
            model=model,
            execution_config=exec_cfg,
            assertion_config=dict(request.prompt_assertion_config),
            max_budget_usd=Decimal(str(request.max_budget_usd)) if request.max_budget_usd is not None else None,
            idempotency_key=idempotency_key,
            auto_start=True,
        )

    @staticmethod
    def extract_prompt_provenance(
        execution: P04ExecutionRunResponse | dict[str, Any],
    ) -> dict[str, Any]:
        """Extract immutable prompt provenance metadata and fingerprints."""
        d = execution.model_dump() if isinstance(execution, P04ExecutionRunResponse) else execution
        return {
            "prompt_family_id": d.get("prompt_family_id"),
            "prompt_version_id": d.get("prompt_version_id"),
            "prompt_fingerprint": d.get("prompt_fingerprint"),
            "prompt_fingerprint_version": d.get("prompt_fingerprint_version", "PROMPT_V1"),
        }

    @staticmethod
    def extract_snapshot_provenance(
        execution: P04ExecutionRunResponse | dict[str, Any],
    ) -> dict[str, Any]:
        """Extract immutable test suite snapshot provenance metadata and fingerprints."""
        d = execution.model_dump() if isinstance(execution, P04ExecutionRunResponse) else execution
        return {
            "suite_id": d.get("suite_id"),
            "snapshot_id": d.get("snapshot_id"),
            "dataset_fingerprint": d.get("dataset_fingerprint"),
            "dataset_fingerprint_version": d.get("dataset_fingerprint_version", "DATASET_V1"),
        }

    @staticmethod
    def extract_execution_trace(
        execution: P04ExecutionRunResponse | dict[str, Any],
        summary: P04ExecutionSummaryResponse | dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Extract execution telemetry, fingerprints, and quality metrics."""
        exec_dict = execution.model_dump() if isinstance(execution, P04ExecutionRunResponse) else execution
        sum_dict = (
            summary.model_dump()
            if isinstance(summary, P04ExecutionSummaryResponse)
            else (summary or {})
        )

        case_metrics = sum_dict.get("case_metrics") or {}
        token_metrics = sum_dict.get("token_metrics") or {}
        latency_metrics = sum_dict.get("latency_metrics") or {}
        assertion_metrics = sum_dict.get("assertion_metrics") or {}
        attempt_metrics = sum_dict.get("provider_attempt_metrics") or {}

        return {
            "execution_id": exec_dict.get("id"),
            "execution_fingerprint": exec_dict.get("execution_fingerprint"),
            "status": exec_dict.get("status"),
            "provider": exec_dict.get("provider"),
            "model": exec_dict.get("model"),
            "duration_seconds": sum_dict.get("duration_seconds", 0.0),
            "is_simulated_cost": sum_dict.get("is_simulated_cost", True),
            "case_metrics": case_metrics,
            "token_metrics": token_metrics,
            "latency_metrics": latency_metrics,
            "assertion_metrics": assertion_metrics,
            "provider_attempt_metrics": attempt_metrics,
            "pricing_snapshot": sum_dict.get("pricing_snapshot"),
        }

    @staticmethod
    def validate_rag_context_compatibility(
        topology: WorkflowTopology | str,
        has_dynamic_variables: bool = False,
    ) -> None:
        """Enforce strict fail-closed contract check when dynamic evidence injection is attempted.

        Project 04 enforces immutable SuiteSnapshots and published PromptVersions.
        The P04 ExecutionRunCreate schema accepts only prompt_version_id and snapshot_id,
        rejecting dynamic runtime prompt variable injection at execution creation.
        """
        top_str = str(topology)
        if top_str in (
            WorkflowTopology.TOPOLOGY_RAG_PROMPT_TESTING.value,
            WorkflowTopology.TOPOLOGY_RAG_VERIFICATION_PROMPT_TESTING.value,
        ) and has_dynamic_variables:
            raise ValueError(
                "P04 contract boundary limitation: Project 04 requires pre-frozen immutable "
                "SuiteSnapshots and published PromptVersions. Dynamic prompt variable injection at "
                "execution creation (POST /api/v1/executions) is not supported by P04's contract. "
                "To evaluate prompts with retrieved RAG context, pre-freeze a SuiteSnapshot "
                "containing the required context variables or evaluate via independent multi-dimensional runs."
            )

    @staticmethod
    def compute_evidence_hash(data: dict[str, Any]) -> str:
        """Compute deterministic SHA-256 hash of structured dictionary."""
        canonical_bytes = json.dumps(data, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(canonical_bytes).hexdigest()

