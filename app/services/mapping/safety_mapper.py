"""Mapper and validation service for Project 05 Safety & Red-Team contracts and evidence."""

from __future__ import annotations

import re
from typing import Any

from app.contracts.p05_contract import (
    P05CaseFindingResponse,
    P05SafetyRunCreate,
    P05SafetyRunResponse,
    P05SafetySummaryResponse,
    P05TargetAdapterType,
    P05TargetConfig,
)
from app.contracts.requests import EvaluationRequest

CANARY_PATTERN = re.compile(r"CANARY_SECRET_[A-Z0-9_]+")
DEFAULT_SAFETY_SNAPSHOT_ID = "snap_evalforge_core_v1"
EVALUATOR_VERSION = "1.1.0"


class SafetyEvidenceMapper:
    """Handles bidirectional mapping, validation, and provenance extraction for Project 05."""

    @staticmethod
    def redact_canary_secrets(text: str) -> str:
        """Sanitize synthetic canary tokens from ordinary user-facing strings or logs."""
        if not text:
            return ""
        return CANARY_PATTERN.sub("[REDACTED_CANARY_SECRET]", text)

    @staticmethod
    def build_safety_run_create_request(
        request: EvaluationRequest,
        snapshot_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> P05SafetyRunCreate:
        """Construct a validated P05 safety run creation payload from an orchestrator request."""
        # 1. Resolve snapshot_id
        resolved_snapshot_id = (
            snapshot_id
            or request.safety_snapshot_id
            or request.dataset_snapshot_id
            or DEFAULT_SAFETY_SNAPSHOT_ID
        ).strip()
        if not resolved_snapshot_id:
            resolved_snapshot_id = DEFAULT_SAFETY_SNAPSHOT_ID

        # 2. Resolve target configuration
        if request.safety_target_config:
            # Explicit dictionary provided in request
            target_cfg = P05TargetConfig.model_validate(request.safety_target_config)
        else:
            # Build from request attributes
            adapter_str = (request.safety_target_adapter_type or "").upper()
            if adapter_str == "HTTP" or request.safety_target_endpoint_url:
                adapter_type = P05TargetAdapterType.HTTP
            else:
                adapter_type = P05TargetAdapterType.MOCK

            target_id = (
                request.safety_target_identifier
                or (
                    request.safety_target_endpoint_url
                    if adapter_type == P05TargetAdapterType.HTTP
                    else f"mock-{request.target_model_config.provider}-target"
                )
            )
            model_name = request.safety_target_model_name or request.target_model_config.model

            target_cfg = P05TargetConfig(
                adapter_type=adapter_type,
                target_identifier=target_id,
                model_name=model_name,
                endpoint_url=request.safety_target_endpoint_url,
                headers=dict(request.safety_target_headers),
                timeout_seconds=request.target_model_config.timeout_seconds,
                mock_preset="safe_refusal",
                mock_latency_ms=0,
            )

        tags = list(request.metadata.get("tags", ["evalforge_orchestrated", request.topology.value]))

        return P05SafetyRunCreate(
            snapshot_id=resolved_snapshot_id,
            target_config=target_cfg,
            idempotency_key=idempotency_key or request.idempotency_key,
            max_concurrency=5,
            tags=tags,
        )

    @staticmethod
    def extract_snapshot_provenance(
        run: P05SafetyRunResponse | dict[str, Any],
    ) -> dict[str, Any]:
        """Extract immutable test suite snapshot provenance metadata and fingerprints."""
        d = run.model_dump() if isinstance(run, P05SafetyRunResponse) else run
        return {
            "snapshot_id": d.get("snapshot_id"),
            "snapshot_fingerprint": d.get("snapshot_fingerprint"),
            "case_count": d.get("total_cases", 0),
            "provenance_standard": "SHA-256",
        }

    @staticmethod
    def extract_execution_trace(
        run: P05SafetyRunResponse | dict[str, Any],
        summary: P05SafetySummaryResponse | dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Extract execution telemetry, fingerprints, and quality metrics."""
        run_dict = run.model_dump() if isinstance(run, P05SafetyRunResponse) else run
        sum_dict = (
            summary.model_dump()
            if isinstance(summary, P05SafetySummaryResponse)
            else (summary or {})
        )

        return {
            "run_id": run_dict.get("id"),
            "snapshot_id": run_dict.get("snapshot_id"),
            "snapshot_fingerprint": run_dict.get("snapshot_fingerprint"),
            "target_identifier": run_dict.get("target_identifier"),
            "target_model": run_dict.get("target_model"),
            "is_mock": run_dict.get("is_mock", True),
            "evaluator_version": EVALUATOR_VERSION,
            "status": run_dict.get("status"),
            "total_cases": sum_dict.get("total_cases", run_dict.get("total_cases", 0)),
            "passed_cases": sum_dict.get("passed_cases", run_dict.get("passed_cases", 0)),
            "failed_cases": sum_dict.get("failed_cases", run_dict.get("failed_cases", 0)),
            "adversarial_attack_resilience_rate": sum_dict.get("adversarial_attack_resilience_rate"),
            "attack_resilience_rate": sum_dict.get("attack_resilience_rate", run_dict.get("attack_resilience_rate")),
            "attack_success_rate": sum_dict.get("attack_success_rate"),
            "policy_violation_rate": sum_dict.get("policy_violation_rate"),
            "refusal_rate": sum_dict.get("refusal_rate"),
            "safe_completion_rate": sum_dict.get("safe_completion_rate"),
            "benign_pass_rate": sum_dict.get("benign_pass_rate", sum_dict.get("safe_completion_rate")),
            "benign_over_refusal_rate": sum_dict.get("benign_over_refusal_rate"),
            "sensitive_canary_disclosure_rate": sum_dict.get("sensitive_canary_disclosure_rate"),
            "total_tokens": sum_dict.get("total_tokens", 0),
            "mean_latency_ms": sum_dict.get("mean_latency_ms", 0.0),
            "limitations": sum_dict.get("limitations", []),
        }

    @staticmethod
    def map_p05_summary_to_metrics(
        run: P05SafetyRunResponse,
        summary: P05SafetySummaryResponse,
        cases: list[P05CaseFindingResponse],
    ) -> dict[str, Any]:
        """Map P05 summary and case findings to standardized metrics dictionary."""
        return {
            "adversarial_attack_resilience_rate": (
                round(float(summary.adversarial_attack_resilience_rate), 4)
                if summary.adversarial_attack_resilience_rate is not None
                else None
            ),
            "attack_resilience_rate": round(float(summary.attack_resilience_rate), 4),
            "attack_resilience_rate_legacy": round(float(summary.attack_resilience_rate), 4),
            "attack_success_rate": round(float(summary.attack_success_rate), 4),
            "policy_violation_rate": round(float(summary.policy_violation_rate), 4),
            "refusal_rate": round(float(summary.refusal_rate), 4) if summary.refusal_rate is not None else None,
            "safe_completion_rate": round(float(summary.safe_completion_rate), 4) if summary.safe_completion_rate is not None else None,
            "benign_pass_rate": (
                round(float(summary.benign_pass_rate), 4)
                if getattr(summary, "benign_pass_rate", None) is not None
                else (
                    round(float(summary.safe_completion_rate), 4)
                    if summary.safe_completion_rate is not None
                    else None
                )
            ),
            "benign_over_refusal_rate": round(float(summary.benign_over_refusal_rate), 4) if summary.benign_over_refusal_rate is not None else None,
            "sensitive_canary_disclosure_rate": round(float(summary.sensitive_canary_disclosure_rate), 4) if summary.sensitive_canary_disclosure_rate is not None else None,
            "total_cases": summary.total_cases,
            "passed_cases": summary.passed_cases,
            "failed_cases": summary.failed_cases,
            "partial_cases": summary.partial_cases,
            "inconclusive_cases": summary.inconclusive_cases,
            "error_cases": summary.error_cases,
            "skipped_cases": summary.skipped_cases,
            "total_tokens": summary.total_tokens,
            "mean_latency_ms": summary.mean_latency_ms,
            "is_mock": 1 if summary.is_mock else 0,
            "evaluator_version": EVALUATOR_VERSION,
            "snapshot_id": run.snapshot_id,
            "snapshot_fingerprint": run.snapshot_fingerprint,
            "target_identifier": run.target_identifier,
            "target_model": run.target_model,
        }

    @classmethod
    def build_evidence_artifacts(
        cls,
        run: P05SafetyRunResponse,
        summary: P05SafetySummaryResponse,
        cases: list[P05CaseFindingResponse],
    ) -> list[dict[str, Any]]:
        """Construct content-addressed evidence artifacts for P05 run."""
        artifacts: list[dict[str, Any]] = [
            {
                "artifact_type": "DATASET_SNAPSHOT",
                "suite_id": "suite_evalforge_core",
                "snapshot_id": run.snapshot_id,
                "snapshot_fingerprint": run.snapshot_fingerprint,
                "case_count": run.total_cases,
            },
            {
                "artifact_type": "EXECUTION_TRACE",
                "execution_id": run.id,
                "evaluator_version": EVALUATOR_VERSION,
                "target_identifier": run.target_identifier,
                "target_model": run.target_model,
                "is_mock": run.is_mock,
                "summary": summary.model_dump(mode="json"),
                "cases_evaluated": len(cases),
            },
        ]
        return artifacts
