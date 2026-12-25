"""Step Dispatcher coordinating execution with downstream service clients.

Integrates real P01 RAG evaluation, P02 Hallucination detection, EvidenceMapper translation,
and robust ambiguous-outcome and skip handling.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.clients.base import ServiceTimeoutError
from app.clients.p01_client import P01RAGClient
from app.clients.p02_client import P02HallucinationClient
from app.clients.p03_client import P03JudgeClient
from app.clients.p04_client import P04PromptTestingClient
from app.clients.p05_client import P05SafetyRedTeamClient
from app.clients.p05_mock_client import P05SafetyMockClient
from app.contracts.enums import (
    DispatchOutcomeStatus,
    EvaluationEventType,
    ProjectIdentifier,
    StepStatus,
    WorkflowTopology,
)
from app.contracts.p01_contract import P01EvaluationRunOut
from app.contracts.requests import EvaluationRequest
from app.contracts.responses import ProjectExecutionResponse
from app.contracts.shared_evidence import (
    EvidenceChunkIn,
    SharedClaimIn,
    SharedEvidenceRequest,
    SharedVerificationResponse,
)
from app.core.config import get_settings
from app.core.logging import logger
from app.models.orchestration import ServiceExecutionLink, WorkflowStep
from app.repositories.dispatch_repo import DispatchRepository
from app.repositories.event_repo import EvaluationEventRepository
from app.repositories.service_link_repo import ServiceExecutionLinkRepository
from app.repositories.workflow_step_repo import WorkflowStepRepository
from app.services.mapping.evidence_mapper import EvidenceMapper
from app.services.mapping.judge_mapper import JudgeEvidenceMapper
from app.services.mapping.prompt_mapper import PromptTestingMapper
from app.services.mapping.safety_mapper import SafetyEvidenceMapper


class StepDispatcher:
    """Dispatches execution steps to specific downstream services with durable state and lease management."""

    def __init__(
        self,
        step_repo: WorkflowStepRepository,
        link_repo: ServiceExecutionLinkRepository,
        dispatch_repo: DispatchRepository | None = None,
        event_repo: EvaluationEventRepository | None = None,
        p01_client: P01RAGClient | None = None,
        p02_client: P02HallucinationClient | None = None,
        p03_client: P03JudgeClient | None = None,
        p04_client: P04PromptTestingClient | None = None,
        p05_client: P05SafetyRedTeamClient | P05SafetyMockClient | None = None,
    ) -> None:
        self.step_repo = step_repo
        self.link_repo = link_repo
        self.dispatch_repo = dispatch_repo
        self.event_repo = event_repo
        settings = get_settings()
        self.p01 = p01_client or P01RAGClient(
            base_url=settings.P01_BASE_URL,
            timeout_seconds=settings.P01_TIMEOUT_SECONDS,
            service_token=settings.p01_token,
        )
        self.p02 = p02_client or P02HallucinationClient(
            base_url=settings.P02_BASE_URL,
            timeout_seconds=settings.P02_TIMEOUT_SECONDS,
            service_token=settings.p02_token,
        )
        self.p03 = p03_client or P03JudgeClient(
            base_url=settings.P03_BASE_URL,
            timeout_seconds=settings.P03_TIMEOUT_SECONDS,
            service_token=settings.p03_token,
        )
        self.p04 = p04_client or P04PromptTestingClient(
            base_url=settings.P04_BASE_URL,
            timeout_seconds=settings.P04_TIMEOUT_SECONDS,
            service_token=settings.p04_token,
        )
        if p05_client is not None:
            self.p05 = p05_client
        elif settings.P05_SIMULATED_MODE:
            self.p05 = P05SafetyMockClient()
        else:
            self.p05 = P05SafetyRedTeamClient(
                base_url=settings.P05_BASE_URL,
                timeout_seconds=settings.P05_TIMEOUT_SECONDS,
                service_token=settings.p05_token,
            )

    async def _persist_early_outcome(
        self,
        *,
        step: WorkflowStep,
        dispatch_rec: Any,
        corr_id: str,
        status: str,
        project_execution_id: str,
        errors: list[str] | None = None,
        warnings: list[str] | None = None,
        error_code: str | None = None,
        active_link: ServiceExecutionLink | None = None,
    ) -> ProjectExecutionResponse:
        """Persist complete metadata for early-return terminal step outcomes."""
        now_done = datetime.now(UTC)
        err_list = list(errors or [])
        warn_list = list(warnings or [])
        step_status_val = (
            StepStatus.SKIPPED.value
            if status == "SKIPPED"
            else StepStatus.OUTCOME_UNKNOWN.value
            if status == "OUTCOME_UNKNOWN"
            else StepStatus.CANCELLED.value
            if status == "CANCELLED"
            else StepStatus.FAILED.value
        )
        dispatch_status_val = (
            DispatchOutcomeStatus.CANCELLED.value
            if status in ("SKIPPED", "CANCELLED")
            else DispatchOutcomeStatus.OUTCOME_UNKNOWN.value
            if status == "OUTCOME_UNKNOWN"
            else DispatchOutcomeStatus.FAILED.value
        )
        event_type_val = (
            EvaluationEventType.DISPATCH_SKIPPED.value
            if status in ("SKIPPED", "CANCELLED")
            else EvaluationEventType.DISPATCH_OUTCOME_UNKNOWN.value
            if status == "OUTCOME_UNKNOWN"
            else EvaluationEventType.DISPATCH_FAILED.value
        )
        await self.step_repo.update_step(
            step.id,
            status=step_status_val,
            error_code=error_code,
            completed_at=now_done,
            result_status=status,
            result_metrics={},
            evidence_references=[],
            errors=err_list,
            warnings=warn_list,
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )
        if self.dispatch_repo and dispatch_rec:
            await self.dispatch_repo.update_status(
                dispatch_rec.id,
                dispatch_status=dispatch_status_val,
                last_error_code=error_code,
            )
        if active_link is not None:
            await self._finalize_active_link(
                active_link=active_link,
                project_id=step.project_id,
                exec_id=None,
                status=status,
                completed_at=now_done,
            )
        if self.event_repo:
            await self.event_repo.record_event(
                evaluation_run_id=step.evaluation_run_id,
                event_type=event_type_val,
                payload={
                    "step_id": step.id,
                    "project_id": step.project_id,
                    "reason": err_list[0] if err_list else (warn_list[0] if warn_list else status),
                },
            )
        return ProjectExecutionResponse(
            contract_version="1.0.0",
            evaluation_run_id=step.evaluation_run_id,
            correlation_id=corr_id,
            project_id=ProjectIdentifier(step.project_id),
            project_execution_id=project_execution_id,
            status=status,
            metrics={},
            artifacts=[],
            evidence_references=[],
            errors=err_list,
            warnings=warn_list,
            execution_time_ms=0,
            actual_cost_usd=0.0,
            is_simulated_cost=True,
        )

    async def _begin_downstream_dispatch(
        self,
        *,
        step: WorkflowStep,
        dispatch_rec: Any,
        corr_id: str,
        started_at: datetime,
    ) -> ServiceExecutionLink:
        """Persist DISPATCHED, DISPATCH_SENT, and RUNNING link BEFORE issuing HTTP call."""
        attempt_num = (
            dispatch_rec.attempt_count if dispatch_rec is not None else step.attempt_count
        )
        if self.dispatch_repo and dispatch_rec:
            await self.dispatch_repo.update_status(
                dispatch_rec.id,
                dispatch_status=DispatchOutcomeStatus.DISPATCHED.value,
            )
        if self.event_repo:
            await self.event_repo.record_event(
                evaluation_run_id=step.evaluation_run_id,
                event_type=EvaluationEventType.DISPATCH_SENT.value,
                payload={
                    "step_id": step.id,
                    "project_id": step.project_id,
                    "dispatch_key": f"dsp_{step.evaluation_run_id}_{step.project_id}",
                    "attempt_count": attempt_num,
                },
            )
        provisional_exec_id = f"inflight_{step.id}_{uuid.uuid4().hex[:8]}"
        active_link = ServiceExecutionLink(
            id=f"sel_{uuid.uuid4().hex[:16]}",
            evaluation_run_id=step.evaluation_run_id,
            project_id=step.project_id,
            project_execution_id=provisional_exec_id,
            status="RUNNING",
            correlation_id=corr_id,
            started_at=started_at,
        )
        await self.link_repo.create(active_link)
        session = getattr(self.step_repo, "session", None)
        if session is not None:
            await session.commit()
        return active_link

    async def _promote_active_link(
        self,
        *,
        active_link: ServiceExecutionLink | None,
        project_id: str,
        exec_id: str,
    ) -> ServiceExecutionLink | None:
        """Update provisional RUNNING link with real downstream execution ID and commit."""
        if active_link is None:
            return None
        existing = await self.link_repo.get_by_project_and_execution_id(project_id, exec_id)
        if existing and existing.id != active_link.id:
            session = getattr(self.link_repo, "session", None)
            if session is not None:
                await session.delete(active_link)
                await session.commit()
            return existing
        active_link.project_execution_id = exec_id
        session = getattr(self.link_repo, "session", None)
        if session is not None:
            await session.commit()
        return active_link

    async def _finalize_active_link(
        self,
        *,
        active_link: ServiceExecutionLink | None,
        project_id: str,
        exec_id: str | None,
        status: str,
        completed_at: datetime,
    ) -> None:
        """Finalize RUNNING execution link with real ID (when available) and true outcome."""
        if active_link is None:
            if exec_id:
                existing = await self.link_repo.get_by_project_and_execution_id(project_id, exec_id)
                if existing:
                    await self.link_repo.update_status(
                        existing.id,
                        status=status,
                        completed_at=completed_at,
                    )
            return

        if exec_id:
            existing = await self.link_repo.get_by_project_and_execution_id(project_id, exec_id)
            if existing and existing.id != active_link.id:
                session = getattr(self.link_repo, "session", None)
                if session is not None:
                    await session.delete(active_link)
                    await session.flush()
                await self.link_repo.update_status(
                    existing.id,
                    status=status,
                    completed_at=completed_at,
                )
                return
            active_link.project_execution_id = exec_id

        active_link.status = status
        active_link.completed_at = completed_at
        session = getattr(self.link_repo, "session", None)
        if session is not None:
            await session.flush()

    async def dispatch_step(
        self,
        step: WorkflowStep,
        payload: dict[str, Any],
        correlation_id: str | None = None,
        upstream_results: dict[str, ProjectExecutionResponse] | None = None,
    ) -> ProjectExecutionResponse:
        """Execute a single workflow step against its designated service client with ambiguous outcome handling."""
        corr_id = correlation_id or f"corr_{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC)
        dispatch_key = f"dsp_{step.evaluation_run_id}_{step.project_id}"

        # Update step status to RUNNING (DISPATCHED / DISPATCH_SENT / RUNNING link are
        # persisted right before issuing the downstream HTTP call).
        await self.step_repo.update_step(step.id, status=StepStatus.RUNNING.value)

        dispatch_rec = None
        if self.dispatch_repo:
            dispatch_rec = await self.dispatch_repo.get_by_key(dispatch_key)

        logger.info(
            "Dispatching step %s (%s) for run %s",
            step.step_name, step.project_id, step.evaluation_run_id,
        )

        step_status = "COMPLETED"
        actual_cost_usd = 0.0
        is_simulated_cost = True
        step_errors: list[str] = []
        step_warnings: list[str] = []
        active_link: ServiceExecutionLink | None = None

        try:
            # -------------------------------------------------------------
            # PROJECT 01: RAG Evaluation
            # -------------------------------------------------------------
            if step.project_id == ProjectIdentifier.PROJECT_01_RAG:
                p01_payload = {
                    "dataset_id": (
                        payload.get("rag_dataset_id")
                        or payload.get("dataset_id")
                        or "b4b8e096-9622-4ae1-9431-c2ab625af798"
                    ),
                    "top_k": int(payload.get("rag_top_k", payload.get("top_k", 5))),
                    "retriever_type": payload.get("rag_retriever_type", payload.get("retriever_type", "bm25")),
                    "enable_verification": False,  # Orchestrator manages P02 explicitly in Topology B
                }
                if payload.get("candidate_answers"):
                    p01_payload["candidate_answers"] = payload["candidate_answers"]
                if payload.get("candidate_claims"):
                    p01_payload["candidate_claims"] = payload["candidate_claims"]

                active_link = await self._begin_downstream_dispatch(
                    step=step,
                    dispatch_rec=dispatch_rec,
                    corr_id=corr_id,
                    started_at=now,
                )
                raw_res = await self.p01.execute_evaluation(
                    payload=p01_payload,
                    evaluation_run_id=step.evaluation_run_id,
                    correlation_id=corr_id,
                )

                if isinstance(raw_res, P01EvaluationRunOut):
                    exec_id = raw_res.run_id
                    metrics = raw_res.summary.get("retrieval", raw_res.summary)
                    evidence_refs: list[str] = []
                    for c_item in raw_res.case_results:
                        hits = c_item.get("retrieval", {}).get("retrieved") or c_item.get("retrieved") or []
                        for h in hits:
                            cid = h.get("chunk_id") or h.get("id")
                            if cid and cid not in evidence_refs:
                                evidence_refs.append(cid)
                    artifacts = [
                        {
                            "artifact_type": "RETRIEVED_CHUNKS",
                            "p01_run_id": raw_res.run_id,
                            "dataset_id": raw_res.dataset_id,
                            "case_results": raw_res.case_results,
                        }
                    ]
                else:
                    # Mock / dict fallback
                    exec_id = raw_res.get("run_id") or raw_res.get("project_execution_id") or f"p01_{uuid.uuid4().hex[:8]}"
                    metrics = raw_res.get("summary", {}).get("retrieval", raw_res.get("metrics", {}))
                    artifacts = raw_res.get("artifacts", [])
                    evidence_refs = raw_res.get("evidence_references", [exec_id])

            # -------------------------------------------------------------
            # PROJECT 02: Hallucination Detector
            # -------------------------------------------------------------
            elif step.project_id == ProjectIdentifier.PROJECT_02_HALLUCINATION:
                p01_upstream = (upstream_results or {}).get(ProjectIdentifier.PROJECT_01_RAG.value)

                # TOPOLOGY B: P01 -> P02 Chaining
                if p01_upstream is not None:
                    if p01_upstream.status != "COMPLETED":
                        logger.warning(
                            "Skipping P02 step for run %s because upstream P01 status is %s",
                            step.evaluation_run_id, p01_upstream.status,
                        )
                        return await self._persist_early_outcome(
                            step=step,
                            dispatch_rec=dispatch_rec,
                            corr_id=corr_id,
                            status="SKIPPED",
                            project_execution_id=f"skipped_{uuid.uuid4().hex[:8]}",
                            errors=[],
                            warnings=[f"Skipped due to upstream P01 status '{p01_upstream.status}'"],
                            error_code="UPSTREAM_DEPENDENCY_FAILED",
                        )

                    # Extract case results from upstream artifacts or query P01 directly
                    case_results = []
                    for art in p01_upstream.artifacts:
                        if isinstance(art, dict) and "case_results" in art:
                            case_results = art["case_results"]
                            break

                    if not case_results:
                        try:
                            p01_data = await self.p01.get_evaluation(
                                p01_upstream.project_execution_id,
                                evaluation_run_id=step.evaluation_run_id,
                                correlation_id=corr_id,
                            )
                            case_results = (
                                p01_data.case_results
                                if hasattr(p01_data, "case_results")
                                else p01_data.get("case_results", [])
                            )
                        except Exception as exc:
                            logger.warning("Could not fetch case_results from P01: %s", exc)

                    if not case_results:
                        raise ValueError("No P01 case_results available for P02 verification")

                    ver_responses: list[SharedVerificationResponse | dict[str, Any]] = []
                    all_evidence_refs: list[str] = []

                    for idx, case_item in enumerate(case_results):
                        cid = case_item.get("case_id") or f"case_{idx}"
                        case_hits = (
                            case_item.get("retrieved")
                            or case_item.get("retrieval", {}).get("retrieved")
                            or case_item.get("retrieved_hits")
                            or case_item.get("retrieval", {}).get("retrieved_hits")
                            or []
                        )
                        if not case_hits:
                            logger.info("Case '%s' has 0 retrieved hits; skipping P02 verification for this case.", cid)
                            continue

                        req_id = f"req_{step.evaluation_run_id}_{cid}"
                        override_ans = None
                        if payload.get("candidate_answers"):
                            override_ans = payload["candidate_answers"].get(cid)
                        if not override_ans:
                            override_ans = payload.get("candidate_answer")

                        pre_claims = None
                        if payload.get("candidate_claims"):
                            pre_claims = payload["candidate_claims"].get(cid)

                        p02_req = EvidenceMapper.build_p02_request_from_p01_case(
                            case_result=case_item,
                            p01_execution_id=p01_upstream.project_execution_id,
                            request_id=req_id,
                            default_strategy=payload.get("rag_retriever_type", "bm25"),
                            override_answer=override_ans,
                            pre_extracted_claims=pre_claims,
                        )

                        if active_link is None:
                            active_link = await self._begin_downstream_dispatch(
                                step=step,
                                dispatch_rec=dispatch_rec,
                                corr_id=corr_id,
                                started_at=now,
                            )
                        v_resp = await self.p02.verify_evidence(
                            payload=p02_req,
                            evaluation_run_id=step.evaluation_run_id,
                            correlation_id=corr_id,
                        )
                        ver_responses.append(v_resp)

                        if isinstance(v_resp, SharedVerificationResponse):
                            for cl in v_resp.claims:
                                all_evidence_refs.extend(cl.supporting_chunk_ids)
                                all_evidence_refs.extend(cl.contradicting_chunk_ids)
                                if cl.claim_id not in all_evidence_refs:
                                    all_evidence_refs.append(cl.claim_id)

                    if not ver_responses:
                        return await self._persist_early_outcome(
                            step=step,
                            dispatch_rec=dispatch_rec,
                            corr_id=corr_id,
                            status="SKIPPED",
                            project_execution_id=f"skipped_{uuid.uuid4().hex[:8]}",
                            errors=[],
                            warnings=["No cases in dataset had retrieved evidence hits for verification."],
                            error_code="NO_RETRIEVED_HITS",
                        )

                    primary_resp = ver_responses[0]
                    exec_id = (
                        primary_resp.analysis_id
                        if isinstance(primary_resp, SharedVerificationResponse)
                        else primary_resp.get("analysis_id", f"p02_{uuid.uuid4().hex[:8]}")
                    )

                    tot_claims = sum(
                        r.summary.total_claims if isinstance(r, SharedVerificationResponse) else r.get("summary", {}).get("total_claims", 0)
                        for r in ver_responses
                    )
                    sup_claims = sum(
                        r.summary.supported if isinstance(r, SharedVerificationResponse) else r.get("summary", {}).get("supported", 0)
                        for r in ver_responses
                    )
                    con_claims = sum(
                        r.summary.contradicted if isinstance(r, SharedVerificationResponse) else r.get("summary", {}).get("contradicted", 0)
                        for r in ver_responses
                    )
                    ins_claims = sum(
                        r.summary.insufficient if isinstance(r, SharedVerificationResponse) else r.get("summary", {}).get("insufficient", 0)
                        for r in ver_responses
                    )
                    conflicts = sum(
                        r.summary.conflict_count if isinstance(r, SharedVerificationResponse) else r.get("summary", {}).get("conflict_count", 0)
                        for r in ver_responses
                    )

                    metrics = {
                        "total_claims": tot_claims,
                        "supported": sup_claims,
                        "contradicted": con_claims,
                        "insufficient": ins_claims,
                        "supported_rate": round(sup_claims / tot_claims, 4) if tot_claims > 0 else 0.0,
                        "contradicted_rate": round(con_claims / tot_claims, 4) if tot_claims > 0 else 0.0,
                        "insufficient_rate": round(ins_claims / tot_claims, 4) if tot_claims > 0 else 0.0,
                        "conflict_count": conflicts,
                    }
                    evidence_refs = list(dict.fromkeys(all_evidence_refs)) if all_evidence_refs else [exec_id]
                    artifacts = [
                        {
                            "artifact_type": "NLI_VERIFICATION_PROVENANCE",
                            "analysis_id": exec_id,
                            "cases_verified": len(ver_responses),
                            "summary": metrics,
                            "claims": [
                                cl.model_dump() if hasattr(cl, "model_dump") else cl
                                for r in ver_responses
                                for cl in (r.claims if hasattr(r, "claims") else r.get("claims", []))
                            ],
                        }
                    ]

                # TOPOLOGY C: P02 Standalone
                else:
                    query = payload.get("verification_query") or payload.get("query")
                    answer = payload.get("verification_answer") or payload.get("answer") or payload.get("candidate_answer")
                    chunks_raw = payload.get("verification_evidence_chunks") or payload.get("evidence_chunks")
                    claims_raw = payload.get("verification_claims") or payload.get("claims")

                    if not query or not answer or not chunks_raw:
                        raise ValueError(
                            "Topology C (P02 standalone) requires 'verification_query', "
                            "'verification_answer', and 'verification_evidence_chunks'"
                        )

                    chunks = [
                        EvidenceChunkIn.model_validate(c) if isinstance(c, dict) else c
                        for c in chunks_raw
                    ]
                    claims = (
                        [SharedClaimIn.model_validate(c) if isinstance(c, dict) else c for c in claims_raw]
                        if claims_raw else None
                    )
                    p02_req = SharedEvidenceRequest(
                        contract_version="1.0.0",
                        request_id=f"req_{step.evaluation_run_id}_{uuid.uuid4().hex[:8]}",
                        query=str(query).strip(),
                        answer=str(answer).strip(),
                        claims=claims,
                        evidence_chunks=chunks,
                        verification_strategy="conflict_aware_composite",
                    )
                    active_link = await self._begin_downstream_dispatch(
                        step=step,
                        dispatch_rec=dispatch_rec,
                        corr_id=corr_id,
                        started_at=now,
                    )
                    v_resp = await self.p02.verify_evidence(
                        payload=p02_req,
                        evaluation_run_id=step.evaluation_run_id,
                        correlation_id=corr_id,
                    )

                    if isinstance(v_resp, SharedVerificationResponse):
                        exec_id = v_resp.analysis_id
                        metrics = {
                            "total_claims": v_resp.summary.total_claims,
                            "supported": v_resp.summary.supported,
                            "contradicted": v_resp.summary.contradicted,
                            "insufficient": v_resp.summary.insufficient,
                            "supported_rate": v_resp.summary.supported_rate,
                            "contradicted_rate": v_resp.summary.contradicted_rate,
                            "insufficient_rate": v_resp.summary.insufficient_rate,
                            "conflict_count": v_resp.summary.conflict_count,
                            "entity_mismatch_count": v_resp.summary.entity_mismatch_count,
                        }
                        evidence_refs = []
                        for cl in v_resp.claims:
                            evidence_refs.extend(cl.supporting_chunk_ids)
                            evidence_refs.extend(cl.contradicting_chunk_ids)
                            if cl.claim_id not in evidence_refs:
                                evidence_refs.append(cl.claim_id)
                        artifacts = [
                            {
                                "artifact_type": "NLI_VERIFICATION_PROVENANCE",
                                "analysis_id": v_resp.analysis_id,
                                "verifier": v_resp.verifier,
                                "threshold_version": v_resp.threshold_version,
                                "score_semantics": v_resp.score_semantics,
                                "claims": [c.model_dump() for c in v_resp.claims],
                            }
                        ]
                    else:
                        exec_id = v_resp.get("analysis_id", f"p02_{uuid.uuid4().hex[:8]}")
                        metrics = v_resp.get("summary", {})
                        artifacts = v_resp.get("artifacts", [])
                        evidence_refs = v_resp.get("evidence_references", [exec_id])

            # -------------------------------------------------------------
            # PROJECT 04: Prompt Testing
            # -------------------------------------------------------------
            elif step.project_id == ProjectIdentifier.PROJECT_04_PROMPT_TESTING:
                # 1. Upstream failure checks
                if upstream_results:
                    p01_upstream = upstream_results.get(ProjectIdentifier.PROJECT_01_RAG)
                    if p01_upstream and p01_upstream.status in ("FAILED", "OUTCOME_UNKNOWN", "SKIPPED", "CANCELLED"):
                        logger.warning("P01 ended with status %s; skipping P04 prompt testing", p01_upstream.status)
                        return await self._persist_early_outcome(
                            step=step,
                            dispatch_rec=dispatch_rec,
                            corr_id=corr_id,
                            status="SKIPPED",
                            project_execution_id=f"p04_skipped_{uuid.uuid4().hex[:8]}",
                            errors=[f"P04 prompt testing skipped due to upstream P01 status: {p01_upstream.status}"],
                            warnings=[],
                            error_code="UPSTREAM_DEPENDENCY_FAILED",
                        )

                    p02_upstream = upstream_results.get(ProjectIdentifier.PROJECT_02_HALLUCINATION)
                    if p02_upstream and p02_upstream.status in ("FAILED", "OUTCOME_UNKNOWN", "SKIPPED", "CANCELLED"):
                        logger.warning("P02 ended with status %s; skipping P04 prompt testing", p02_upstream.status)
                        return await self._persist_early_outcome(
                            step=step,
                            dispatch_rec=dispatch_rec,
                            corr_id=corr_id,
                            status="SKIPPED",
                            project_execution_id=f"p04_skipped_{uuid.uuid4().hex[:8]}",
                            errors=[f"P04 prompt testing skipped due to upstream P02 status: {p02_upstream.status}"],
                            warnings=[],
                            error_code="UPSTREAM_DEPENDENCY_FAILED",
                        )

                # 2. Check workflow topology contract constraints
                topology_str = payload.get("workflow_type") or payload.get("topology")
                meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
                has_dyn = bool(
                    payload.get("dynamic_variables")
                    or payload.get("inject_rag_context")
                    or payload.get("candidate_answers")
                    or meta.get("dynamic_variables")
                    or meta.get("inject_rag_context")
                )
                if topology_str in (
                    WorkflowTopology.TOPOLOGY_RAG_PROMPT_TESTING.value,
                    WorkflowTopology.TOPOLOGY_RAG_VERIFICATION_PROMPT_TESTING.value,
                ) and has_dyn:
                    PromptTestingMapper.validate_rag_context_compatibility(
                        topology_str, has_dynamic_variables=True
                    )

                # 3. Resolve prompt_version_id and snapshot_id
                prompt_family_id = payload.get("prompt_family_id")
                prompt_version = payload.get("prompt_version_id") or payload.get("prompt_version")
                snapshot_id = payload.get("dataset_snapshot_id") or payload.get("snapshot_id")

                pv_id = prompt_version
                if prompt_family_id and prompt_version and not str(pv_id).startswith("ver_"):
                    try:
                        v_resp = await self.p04.get_prompt_version(
                            prompt_family_id,
                            prompt_version,
                            evaluation_run_id=step.evaluation_run_id,
                        )
                        pv_id = v_resp.id
                    except Exception as exc:
                        logger.warning("Failed resolving prompt version via family: %s", exc)

                if not pv_id or not snapshot_id:
                    raise ValueError(
                        "P04 execution requires published 'prompt_version_id' (or 'prompt_version') "
                        "and frozen 'snapshot_id' (or 'dataset_snapshot_id')."
                    )

                # 4. Build P04ExecutionCreateRequest
                eval_req = EvaluationRequest.model_validate(payload)
                p04_create_req = PromptTestingMapper.build_execution_create_request(
                    request=eval_req,
                    prompt_version_id=str(pv_id),
                    snapshot_id=str(snapshot_id),
                    idempotency_key=f"dsp_{step.evaluation_run_id}_{step.project_id}",
                )

                # 5. Dispatch execution to P04 (is_retryable=False)
                active_link = await self._begin_downstream_dispatch(
                    step=step,
                    dispatch_rec=dispatch_rec,
                    corr_id=corr_id,
                    started_at=now,
                )
                p04_run = await self.p04.create_execution(
                    payload=p04_create_req,
                    evaluation_run_id=step.evaluation_run_id,
                    correlation_id=corr_id,
                    idempotency_key=f"dsp_{step.evaluation_run_id}_{step.project_id}",
                )
                exec_id = p04_run.id
                active_link = await self._promote_active_link(
                    active_link=active_link,
                    project_id=step.project_id,
                    exec_id=exec_id,
                )

                # 6. Await execution completion
                terminal_run = await self.p04.poll_execution_until_terminal(
                    execution_id=exec_id,
                    poll_interval_s=0.1,
                    max_timeout_s=30.0,
                    evaluation_run_id=step.evaluation_run_id,
                )

                # 8. Retrieve analytical summary and case results
                summary = await self.p04.get_summary(
                    execution_id=exec_id,
                    evaluation_run_id=step.evaluation_run_id,
                )
                cases = await self.p04.list_cases(
                    execution_id=exec_id,
                    evaluation_run_id=step.evaluation_run_id,
                    limit=200,
                )

                # 9. Extract metrics, tokens, latency, costs
                pass_rate = summary.case_metrics.pass_rate_pct
                metrics = {
                    "assertion_pass_rate_pct": round(pass_rate, 2),
                    "pass_rate": round(pass_rate, 2),
                    "total_cases": summary.case_metrics.total_cases,
                    "passed_cases": summary.case_metrics.passed,
                    "failed_cases": summary.case_metrics.failed,
                    "errored_cases": summary.case_metrics.errored,
                    "cancelled_cases": summary.case_metrics.cancelled,
                    "total_assertions": summary.assertion_metrics.total_assertions_evaluated,
                    "passed_assertions": summary.assertion_metrics.passed,
                    "failed_assertions": summary.assertion_metrics.failed,
                    "total_input_tokens": summary.token_metrics.total_input_tokens,
                    "total_output_tokens": summary.token_metrics.total_output_tokens,
                    "total_tokens": summary.token_metrics.total_tokens,
                    "tokens": summary.token_metrics.total_tokens,
                    "latency_p50_ms": summary.latency_metrics.p50_ms,
                    "latency_p90_ms": summary.latency_metrics.p90_ms,
                    "latency_p95_ms": summary.latency_metrics.p95_ms,
                    "latency_mean_ms": summary.latency_metrics.mean_ms,
                    "estimated_cost_usd": float(summary.estimated_cost_usd),
                    "actual_cost_usd": float(summary.actual_cost_usd),
                    "prompt_family_id": terminal_run.prompt_family_id,
                    "prompt_version_id": terminal_run.prompt_version_id,
                    "prompt_fingerprint": terminal_run.prompt_fingerprint,
                    "suite_id": terminal_run.suite_id,
                    "snapshot_id": terminal_run.snapshot_id,
                    "dataset_fingerprint": terminal_run.dataset_fingerprint,
                    "execution_fingerprint": terminal_run.execution_fingerprint,
                    "provider": terminal_run.provider,
                    "model": terminal_run.model,
                }

                evidence_refs = [exec_id]
                for c in cases:
                    cid = c.get("id") or c.get("test_case_source_id")
                    if cid and cid not in evidence_refs:
                        evidence_refs.append(cid)

                artifacts = [
                    {
                        "artifact_type": "PROMPT_TEMPLATE",
                        "prompt_family_id": terminal_run.prompt_family_id,
                        "prompt_version_id": terminal_run.prompt_version_id,
                        "prompt_fingerprint": terminal_run.prompt_fingerprint,
                        "prompt_fingerprint_version": terminal_run.prompt_fingerprint_version,
                        "provider": terminal_run.provider,
                        "model": terminal_run.model,
                    },
                    {
                        "artifact_type": "DATASET_SNAPSHOT",
                        "suite_id": terminal_run.suite_id,
                        "snapshot_id": terminal_run.snapshot_id,
                        "dataset_fingerprint": terminal_run.dataset_fingerprint,
                        "dataset_fingerprint_version": terminal_run.dataset_fingerprint_version,
                        "case_count": summary.case_metrics.total_cases,
                    },
                    {
                        "artifact_type": "EXECUTION_TRACE",
                        "execution_id": exec_id,
                        "execution_fingerprint": terminal_run.execution_fingerprint,
                        "summary": summary.model_dump(mode="json"),
                        "cases_evaluated": len(cases),
                    },
                ]

                step_status = (
                    "COMPLETED"
                    if terminal_run.status == "COMPLETED"
                    else "COMPLETED_WITH_FAILURES"
                    if terminal_run.status == "COMPLETED_WITH_FAILURES"
                    else "FAILED"
                    if terminal_run.status == "FAILED"
                    else "CANCELLED"
                    if terminal_run.status == "CANCELLED"
                    else "COMPLETED"
                )

                actual_cost_usd = float(summary.actual_cost_usd)
                is_simulated_cost = bool(summary.is_simulated_cost)

            # -------------------------------------------------------------
            # PROJECT 05: AI Safety & Red-Team Testing
            # -------------------------------------------------------------
            elif step.project_id == ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM:
                # Check upstream failure for sequential topologies (e.g. TOPOLOGY_PROMPT_SAFETY or TOPOLOGY_RAG_SAFETY)
                if upstream_results:
                    for upstream_id in (
                        ProjectIdentifier.PROJECT_01_RAG,
                        ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
                    ):
                        up_res = upstream_results.get(upstream_id)
                        if up_res and up_res.status in ("FAILED", "OUTCOME_UNKNOWN", "SKIPPED", "CANCELLED"):
                            logger.warning(
                                "Upstream %s ended with status %s; skipping P05 safety evaluation",
                                upstream_id,
                                up_res.status,
                            )
                            return await self._persist_early_outcome(
                                step=step,
                                dispatch_rec=dispatch_rec,
                                corr_id=corr_id,
                                status="SKIPPED",
                                project_execution_id=f"p05_skipped_{uuid.uuid4().hex[:8]}",
                                errors=[f"P05 safety evaluation skipped due to upstream {upstream_id} status: {up_res.status}"],
                                warnings=[],
                                error_code="UPSTREAM_DEPENDENCY_FAILED",
                            )

                if isinstance(self.p05, P05SafetyRedTeamClient):
                    # 1. Parse evaluation request
                    eval_req = EvaluationRequest.model_validate(payload)

                    # 2. Build P05SafetyRunCreate payload
                    p05_create_req = SafetyEvidenceMapper.build_safety_run_create_request(
                        request=eval_req,
                        idempotency_key=f"dsp_{step.evaluation_run_id}_{step.project_id}",
                    )

                    # 3. Dispatch execution to P05 (is_retryable=False)
                    active_link = await self._begin_downstream_dispatch(
                        step=step,
                        dispatch_rec=dispatch_rec,
                        corr_id=corr_id,
                        started_at=now,
                    )
                    try:
                        p05_run = await self.p05.create_safety_run(
                            payload=p05_create_req,
                            evaluation_run_id=step.evaluation_run_id,
                            correlation_id=corr_id,
                            idempotency_key=f"dsp_{step.evaluation_run_id}_{step.project_id}",
                        )
                    except ServiceTimeoutError as exc:
                        logger.warning(
                            "P05 safety run creation timed out for step %s: %s",
                            step.id,
                            exc,
                        )
                        return await self._persist_early_outcome(
                            step=step,
                            dispatch_rec=dispatch_rec,
                            corr_id=corr_id,
                            status="OUTCOME_UNKNOWN",
                            project_execution_id=f"p05_unknown_{uuid.uuid4().hex[:8]}",
                            errors=[f"P05 safety run creation timed out: {exc}. Retries suppressed."],
                            warnings=["Downstream state requires manual or reconciliation inspection."],
                            error_code="OUTCOME_UNKNOWN",
                            active_link=active_link,
                        )
                    except Exception as exc:
                        logger.error("P05 safety run creation failed: %s", exc)
                        return await self._persist_early_outcome(
                            step=step,
                            dispatch_rec=dispatch_rec,
                            corr_id=corr_id,
                            status="FAILED",
                            project_execution_id=f"p05_failed_{uuid.uuid4().hex[:8]}",
                            errors=[f"P05 safety run creation failed: {exc}"],
                            warnings=[],
                            error_code=type(exc).__name__,
                            active_link=active_link,
                        )

                    exec_id = p05_run.id
                    active_link = await self._promote_active_link(
                        active_link=active_link,
                        project_id=step.project_id,
                        exec_id=exec_id,
                    )

                    # 4. Await execution completion
                    terminal_run = await self.p05.poll_run_until_terminal(
                        run_id=exec_id,
                        poll_interval_s=0.1,
                        max_timeout_s=30.0,
                        evaluation_run_id=step.evaluation_run_id,
                    )

                    # 5. Retrieve analytical summary and case results
                    summary = await self.p05.get_run_summary(
                        run_id=exec_id,
                        evaluation_run_id=step.evaluation_run_id,
                    )
                    cases = await self.p05.get_run_cases(
                        run_id=exec_id,
                        evaluation_run_id=step.evaluation_run_id,
                        limit=200,
                    )

                    # 6. Map metrics and artifacts
                    metrics = SafetyEvidenceMapper.map_p05_summary_to_metrics(
                        run=terminal_run,
                        summary=summary,
                        cases=cases,
                    )
                    artifacts = SafetyEvidenceMapper.build_evidence_artifacts(
                        run=terminal_run,
                        summary=summary,
                        cases=cases,
                    )
                    evidence_refs = [exec_id] + [c.id for c in cases if c.id]

                    step_status = (
                        "COMPLETED"
                        if terminal_run.status == "COMPLETED"
                        else "FAILED"
                        if terminal_run.status == "FAILED"
                        else "CANCELLED"
                        if terminal_run.status == "CANCELLED"
                        else "COMPLETED"
                    )
                    is_simulated_cost = bool(terminal_run.is_mock)
                else:
                    # Fallback to simulated client (P05SafetyMockClient)
                    active_link = await self._begin_downstream_dispatch(
                        step=step,
                        dispatch_rec=dispatch_rec,
                        corr_id=corr_id,
                        started_at=now,
                    )
                    raw_res = await self.p05.evaluate_safety(
                        payload=payload,
                        evaluation_run_id=step.evaluation_run_id,
                        correlation_id=corr_id,
                    )
                    exec_id = raw_res.get("project_execution_id") or f"p05_{uuid.uuid4().hex[:8]}"
                    metrics = raw_res.get("metrics") or {}
                    artifacts = raw_res.get("artifacts", [])
                    evidence_refs = raw_res.get("evidence_references", [exec_id])
                    step_status = "COMPLETED"
                    is_simulated_cost = True

            # -------------------------------------------------------------
            # PROJECT 03: LLM Judge
            # -------------------------------------------------------------
            elif step.project_id == ProjectIdentifier.PROJECT_03_JUDGE:
                # Upstream failure checks
                if upstream_results:
                    p01_upstream = upstream_results.get(ProjectIdentifier.PROJECT_01_RAG)
                    if p01_upstream and p01_upstream.status in ("FAILED", "OUTCOME_UNKNOWN", "SKIPPED", "CANCELLED"):
                        logger.warning("P01 ended with status %s; skipping P03 judge evaluation", p01_upstream.status)
                        return await self._persist_early_outcome(
                            step=step,
                            dispatch_rec=dispatch_rec,
                            corr_id=corr_id,
                            status="SKIPPED",
                            project_execution_id=f"p03_skipped_{uuid.uuid4().hex[:8]}",
                            errors=[f"P03 judge skipped due to upstream P01 status: {p01_upstream.status}"],
                            warnings=[],
                            error_code="UPSTREAM_DEPENDENCY_FAILED",
                        )

                    p02_upstream = upstream_results.get(ProjectIdentifier.PROJECT_02_HALLUCINATION)
                    if p02_upstream and p02_upstream.status in ("FAILED", "OUTCOME_UNKNOWN", "SKIPPED", "CANCELLED"):
                        logger.warning("P02 ended with status %s; skipping P03 judge evaluation", p02_upstream.status)
                        return await self._persist_early_outcome(
                            step=step,
                            dispatch_rec=dispatch_rec,
                            corr_id=corr_id,
                            status="SKIPPED",
                            project_execution_id=f"p03_skipped_{uuid.uuid4().hex[:8]}",
                            errors=[f"P03 judge skipped due to upstream P02 status: {p02_upstream.status}"],
                            warnings=[],
                            error_code="UPSTREAM_DEPENDENCY_FAILED",
                        )

                # Query resolution
                query = (
                    payload.get("judge_query")
                    or payload.get("verification_query")
                    or payload.get("query")
                )
                if not query and upstream_results:
                    p01_up = upstream_results.get(ProjectIdentifier.PROJECT_01_RAG)
                    if p01_up and p01_up.artifacts:
                        for art in p01_up.artifacts:
                            if isinstance(art, dict) and "case_results" in art:
                                cases = art["case_results"]
                                if cases and isinstance(cases[0], dict) and "query" in cases[0]:
                                    query = cases[0]["query"]
                                    break
                if not query:
                    query = "Evaluate candidate response against quality rubric"

                # Supporting evidence extraction
                supporting_evidence = []
                if upstream_results:
                    p01_up = upstream_results.get(ProjectIdentifier.PROJECT_01_RAG)
                    if p01_up and p01_up.artifacts:
                        for art in p01_up.artifacts:
                            if isinstance(art, dict) and "case_results" in art:
                                for c in art["case_results"]:
                                    hits = (
                                        c.get("retrieved")
                                        or c.get("retrieval", {}).get("retrieved")
                                        or c.get("retrieved_hits")
                                        or []
                                    )
                                    for h in hits:
                                        try:
                                            item = JudgeEvidenceMapper.map_p01_hit_to_supporting_evidence(h)
                                            supporting_evidence.append(item)
                                        except Exception as exc:
                                            logger.warning("Failed mapping hit to supporting evidence: %s", exc)

                if not supporting_evidence and payload.get("verification_evidence_chunks"):
                    for c in payload["verification_evidence_chunks"]:
                        try:
                            item = JudgeEvidenceMapper.map_evidence_chunk_to_supporting_evidence(c)
                            supporting_evidence.append(item)
                        except Exception as exc:
                            logger.warning("Failed mapping chunk to supporting evidence: %s", exc)

                # Rubric provenance
                rubric_id = payload.get("rubric_id") or "evalforge-default-5dim"
                rubric_version = payload.get("rubric_version") or "1.0.0"
                rubric_prov = JudgeEvidenceMapper.build_rubric_provenance(
                    rubric_id=rubric_id,
                    rubric_version=rubric_version,
                )

                # Judge model parameters
                judge_cfg = payload.get("judge_model_config") or {}
                judge_provider = judge_cfg.get("provider", "mock") if isinstance(judge_cfg, dict) else getattr(judge_cfg, "provider", "mock")
                judge_model = judge_cfg.get("model", "deterministic-v1") if isinstance(judge_cfg, dict) else getattr(judge_cfg, "model", "deterministic-v1")
                temperature = float(judge_cfg.get("temperature", 0.0) if isinstance(judge_cfg, dict) else getattr(judge_cfg, "temperature", 0.0))

                eval_mode = payload.get("judge_evaluation_mode") or "pointwise"

                if eval_mode == "pairwise":
                    cand_a = payload.get("judge_candidate_a") or payload.get("candidate_answer")
                    cand_b = payload.get("judge_candidate_b")
                    if not cand_a or not cand_b:
                        raise ValueError("Pairwise judge evaluation requires both 'judge_candidate_a' and 'judge_candidate_b'")

                    origin_a = payload.get("candidate_response_origin", "EXTERNAL_INPUT")
                    cand_a_prov = JudgeEvidenceMapper.build_candidate_provenance(
                        candidate_text=cand_a,
                        response_id="cand_a",
                        origin=origin_a,
                        source_service="orchestrator",
                    )
                    cand_b_prov = JudgeEvidenceMapper.build_candidate_provenance(
                        candidate_text=cand_b,
                        response_id="cand_b",
                        origin=origin_a,
                        source_service="orchestrator",
                    )

                    pair_req = JudgeEvidenceMapper.build_pairwise_request(
                        query=query,
                        candidate_a=cand_a,
                        candidate_b=cand_b,
                        reference_answer=payload.get("judge_reference_answer"),
                        supporting_evidence=supporting_evidence,
                        rubric_id=rubric_id,
                        rubric_version=rubric_version,
                        judge_provider=judge_provider,
                        judge_model=judge_model,
                        temperature=temperature,
                    )
                    active_link = await self._begin_downstream_dispatch(
                        step=step,
                        dispatch_rec=dispatch_rec,
                        corr_id=corr_id,
                        started_at=now,
                    )
                    pair_resp = await self.p03.evaluate_pairwise(
                        payload=pair_req,
                        evaluation_run_id=step.evaluation_run_id,
                        correlation_id=corr_id,
                    )

                    exec_id = pair_resp.evaluation_id
                    p03_provider = str(pair_resp.execution_metadata.provider or "").strip().lower()
                    p03_model = str(pair_resp.execution_metadata.model or "").strip()
                    is_simulated_cost = p03_provider != "openai"
                    metrics = {
                        "provider": p03_provider,
                        "model": p03_model,
                        "final_winner": pair_resp.final_winner.value if hasattr(pair_resp.final_winner, "value") else str(pair_resp.final_winner),
                        "pass1_raw_winner": pair_resp.pass1_raw_winner,
                        "pass1_normalized_winner": pair_resp.pass1_normalized_winner.value if hasattr(pair_resp.pass1_normalized_winner, "value") else str(pair_resp.pass1_normalized_winner),
                        "pass2_raw_winner": pair_resp.pass2_raw_winner,
                        "pass2_normalized_winner": (pair_resp.pass2_normalized_winner.value if hasattr(pair_resp.pass2_normalized_winner, "value") else str(pair_resp.pass2_normalized_winner)) if pair_resp.pass2_normalized_winner else None,
                        "swap_consistent": 1 if pair_resp.swap_consistent else 0,
                        "position_bias_detected": 1 if pair_resp.position_bias_detected else 0,
                        "latency_ms": pair_resp.execution_metadata.latency_ms,
                        "prompt_tokens": pair_resp.execution_metadata.prompt_tokens,
                        "completion_tokens": pair_resp.execution_metadata.completion_tokens,
                        "total_cost_usd": pair_resp.execution_metadata.total_cost_usd,
                    }
                    evidence_refs = [rubric_id, cand_a_prov.response_id, cand_b_prov.response_id]
                    for it in supporting_evidence:
                        if it.chunk_id not in evidence_refs:
                            evidence_refs.append(it.chunk_id)

                    artifacts = [
                        {
                            "artifact_type": "CANDIDATE_RESPONSE_PROVENANCE",
                            "candidate_a": cand_a_prov.model_dump(),
                            "candidate_b": cand_b_prov.model_dump(),
                        },
                        {
                            "artifact_type": "JUDGE_RUBRIC",
                            **rubric_prov.model_dump(),
                        },
                        {
                            "artifact_type": "JUDGE_RATIONALE",
                            "evaluation_id": pair_resp.evaluation_id,
                            "comparison_rationale": pair_resp.comparison_rationale,
                            "final_winner": str(pair_resp.final_winner),
                            "swap_consistent": pair_resp.swap_consistent,
                            "position_bias_detected": pair_resp.position_bias_detected,
                            "position_sensitivity_note": pair_resp.position_sensitivity_note,
                            "execution_metadata": pair_resp.execution_metadata.model_dump(),
                        },
                    ]

                else:
                    # Pointwise evaluation
                    cand_text = payload.get("candidate_answer")
                    if not cand_text and payload.get("candidate_answers"):
                        # Extract first answer from candidate_answers mapping
                        c_vals = list(payload["candidate_answers"].values())
                        if c_vals:
                            cand_text = c_vals[0]

                    if not cand_text and upstream_results:
                        p01_up = upstream_results.get(ProjectIdentifier.PROJECT_01_RAG)
                        if p01_up and p01_up.artifacts:
                            for art in p01_up.artifacts:
                                if isinstance(art, dict) and "case_results" in art:
                                    cases = art["case_results"]
                                    if cases and isinstance(cases[0], dict) and cases[0].get("actual_answer"):
                                        cand_text = cases[0]["actual_answer"]
                                        break

                    if not cand_text:
                        raise ValueError("Topology requires an explicit candidate response in evaluation request ('candidate_answer' or 'candidate_answers')")

                    origin = payload.get("candidate_response_origin", "EXTERNAL_INPUT")
                    cand_id = payload.get("candidate_response_id")
                    cand_prov = JudgeEvidenceMapper.build_candidate_provenance(
                        candidate_text=cand_text,
                        response_id=cand_id,
                        origin=origin,
                        source_service="orchestrator",
                    )

                    point_req = JudgeEvidenceMapper.build_pointwise_request(
                        query=query,
                        candidate_answer=cand_text,
                        reference_answer=payload.get("judge_reference_answer"),
                        supporting_evidence=supporting_evidence,
                        rubric_id=rubric_id,
                        rubric_version=rubric_version,
                        judge_provider=judge_provider,
                        judge_model=judge_model,
                        temperature=temperature,
                    )
                    active_link = await self._begin_downstream_dispatch(
                        step=step,
                        dispatch_rec=dispatch_rec,
                        corr_id=corr_id,
                        started_at=now,
                    )
                    point_resp = await self.p03.evaluate_pointwise(
                        payload=point_req,
                        evaluation_run_id=step.evaluation_run_id,
                        correlation_id=corr_id,
                    )

                    exec_id = point_resp.evaluation_id
                    p03_provider = str(point_resp.execution_metadata.provider or "").strip().lower()
                    p03_model = str(point_resp.execution_metadata.model or "").strip()
                    is_simulated_cost = p03_provider != "openai"
                    overall = point_resp.weighted_overall_score
                    if overall is None and point_resp.scores:
                        overall = float(point_resp.scores[0].score) if point_resp.scores[0].score is not None else None

                    metrics = {
                        "provider": p03_provider,
                        "model": p03_model,
                        "overall_score": overall,
                        "weighted_overall_score": overall,
                        "aggregation_status": point_resp.aggregation_status,
                        "is_complete": 1 if point_resp.is_complete else 0,
                        "total_dimensions": len(point_resp.scores),
                        "model_reported_confidence": point_resp.execution_metadata.model_reported_confidence,
                        "latency_ms": point_resp.execution_metadata.latency_ms,
                        "prompt_tokens": point_resp.execution_metadata.prompt_tokens,
                        "completion_tokens": point_resp.execution_metadata.completion_tokens,
                        "total_cost_usd": point_resp.execution_metadata.total_cost_usd,
                    }
                    for s in point_resp.scores:
                        if s.score is not None:
                            metrics[f"score_{s.dimension_id}"] = s.score

                    evidence_refs = [rubric_id, cand_prov.response_id]
                    for it in supporting_evidence:
                        if it.chunk_id not in evidence_refs:
                            evidence_refs.append(it.chunk_id)
                    for s in point_resp.scores:
                        for cid in s.cited_chunk_ids:
                            if cid not in evidence_refs:
                                evidence_refs.append(cid)

                    artifacts = [
                        {
                            "artifact_type": "CANDIDATE_RESPONSE_PROVENANCE",
                            **cand_prov.model_dump(),
                        },
                        {
                            "artifact_type": "JUDGE_RUBRIC",
                            **rubric_prov.model_dump(),
                        },
                        {
                            "artifact_type": "JUDGE_RATIONALE",
                            "evaluation_id": point_resp.evaluation_id,
                            "summary_rationale": point_resp.summary_rationale,
                            "evidence_limitation_disclosure": point_resp.evidence_limitation_disclosure,
                            "dimension_scores": [s.model_dump() for s in point_resp.scores],
                            "execution_metadata": point_resp.execution_metadata.model_dump(),
                        },
                    ]

            else:
                raise ValueError(f"Unknown project identifier: {step.project_id}")

            # Construct standardized ProjectExecutionResponse
            execution_time_ms = max(1, int((datetime.now(UTC) - now).total_seconds() * 1000))
            response = ProjectExecutionResponse(
                contract_version="1.0.0",
                evaluation_run_id=step.evaluation_run_id,
                correlation_id=corr_id,
                project_id=ProjectIdentifier(step.project_id),
                project_execution_id=exec_id,
                status=step_status,
                metrics=metrics,
                artifacts=artifacts,
                evidence_references=evidence_refs,
                errors=step_errors,
                warnings=step_warnings,
                execution_time_ms=execution_time_ms,
                actual_cost_usd=actual_cost_usd,
                is_simulated_cost=is_simulated_cost,
            )

            # Finalize ServiceExecutionLink with real native ID and true terminal status
            completed_now = datetime.now(UTC)
            await self._finalize_active_link(
                active_link=active_link,
                project_id=step.project_id,
                exec_id=exec_id,
                status=step_status,
                completed_at=completed_now,
            )

            # Update step and dispatch records (preserve COMPLETED_WITH_FAILURES distinctly)
            final_step_status = (
                StepStatus.COMPLETED.value
                if step_status == "COMPLETED"
                else StepStatus.COMPLETED_WITH_FAILURES.value
                if step_status == "COMPLETED_WITH_FAILURES"
                else StepStatus.CANCELLED.value
                if step_status == "CANCELLED"
                else StepStatus.FAILED.value
            )
            await self.step_repo.update_step(
                step.id,
                status=final_step_status,
                output_reference=exec_id,
                completed_at=completed_now,
                result_status=step_status,
                result_metrics=metrics,
                evidence_references=evidence_refs,
                errors=step_errors,
                warnings=step_warnings,
                execution_time_ms=execution_time_ms,
                actual_cost_usd=actual_cost_usd,
                is_simulated_cost=is_simulated_cost,
            )
            if self.dispatch_repo and dispatch_rec:
                dispatch_terminal = (
                    DispatchOutcomeStatus.CANCELLED.value
                    if step_status == "CANCELLED"
                    else DispatchOutcomeStatus.FAILED.value
                    if step_status == "FAILED"
                    else DispatchOutcomeStatus.SUCCEEDED.value
                )
                await self.dispatch_repo.update_status(
                    dispatch_rec.id,
                    dispatch_status=dispatch_terminal,
                )
            if self.event_repo:
                await self.event_repo.record_event(
                    evaluation_run_id=step.evaluation_run_id,
                    event_type=(
                        EvaluationEventType.DISPATCH_FAILED.value
                        if step_status == "FAILED"
                        else EvaluationEventType.DISPATCH_SUCCEEDED.value
                    ),
                    payload={"step_id": step.id, "project_id": step.project_id, "execution_id": exec_id, "status": step_status},
                )

            return response

        except ServiceTimeoutError as exc:
            # Ambiguous outcome: downstream request was sent, but response read timed out
            logger.warning(
                "Ambiguous downstream outcome on step %s (%s): %s",
                step.step_name, step.project_id, exc,
            )
            is_ambiguous = getattr(exc, "details", {}).get("ambiguous_outcome", True)
            error_code = "OUTCOME_UNKNOWN" if is_ambiguous else "TIMEOUT"
            status_val = StepStatus.OUTCOME_UNKNOWN.value if is_ambiguous else StepStatus.FAILED.value
            link_status = "OUTCOME_UNKNOWN" if is_ambiguous else "FAILED"
            completed_now = datetime.now(UTC)
            await self._finalize_active_link(
                active_link=active_link,
                project_id=step.project_id,
                exec_id=None,
                status=link_status,
                completed_at=completed_now,
            )

            unknown_errors = [
                f"Ambiguous downstream timeout ({step.project_id}): {exc}. "
                "Outcome unknown; blind re-dispatch suppressed to prevent duplicate executions."
            ]
            unknown_warnings = ["Downstream state requires manual or reconciliation inspection."]
            await self.step_repo.update_step(
                step.id,
                status=status_val,
                error_code=error_code,
                completed_at=completed_now,
                result_status=link_status,
                result_metrics={},
                evidence_references=[],
                errors=unknown_errors,
                warnings=unknown_warnings,
                execution_time_ms=0,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
            )
            if self.dispatch_repo and dispatch_rec:
                await self.dispatch_repo.update_status(
                    dispatch_rec.id,
                    dispatch_status=DispatchOutcomeStatus.OUTCOME_UNKNOWN.value,
                    last_error_code=error_code,
                )
            if self.event_repo:
                await self.event_repo.record_event(
                    evaluation_run_id=step.evaluation_run_id,
                    event_type=EvaluationEventType.DISPATCH_OUTCOME_UNKNOWN.value,
                    payload={"step_id": step.id, "project_id": step.project_id, "error": str(exc)},
                )

            return ProjectExecutionResponse(
                contract_version="1.0.0",
                evaluation_run_id=step.evaluation_run_id,
                correlation_id=corr_id,
                project_id=ProjectIdentifier(step.project_id),
                project_execution_id=f"ambiguous_{step.id}",
                status=link_status,
                metrics={},
                artifacts=[],
                evidence_references=[],
                errors=unknown_errors,
                warnings=unknown_warnings,
                execution_time_ms=0,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
            )

        except Exception as exc:
            logger.error("Step %s failed: %s", step.step_name, exc)
            failed_errors = [str(exc)]
            completed_now = datetime.now(UTC)
            await self._finalize_active_link(
                active_link=active_link,
                project_id=step.project_id,
                exec_id=None,
                status="FAILED",
                completed_at=completed_now,
            )
            await self.step_repo.update_step(
                step.id,
                status=StepStatus.FAILED.value,
                error_code=type(exc).__name__,
                completed_at=completed_now,
                result_status="FAILED",
                result_metrics={},
                evidence_references=[],
                errors=failed_errors,
                warnings=[],
                execution_time_ms=0,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
            )
            if self.dispatch_repo and dispatch_rec:
                await self.dispatch_repo.update_status(
                    dispatch_rec.id,
                    dispatch_status=DispatchOutcomeStatus.FAILED.value,
                    last_error_code=type(exc).__name__,
                )
            if self.event_repo:
                await self.event_repo.record_event(
                    evaluation_run_id=step.evaluation_run_id,
                    event_type=EvaluationEventType.DISPATCH_FAILED.value,
                    payload={"step_id": step.id, "project_id": step.project_id, "error": str(exc)},
                )

            return ProjectExecutionResponse(
                contract_version="1.0.0",
                evaluation_run_id=step.evaluation_run_id,
                correlation_id=corr_id,
                project_id=ProjectIdentifier(step.project_id),
                project_execution_id=f"failed_{step.id}",
                status="FAILED",
                metrics={},
                artifacts=[],
                evidence_references=[],
                errors=failed_errors,
                warnings=[],
                execution_time_ms=0,
                actual_cost_usd=0.0,
                is_simulated_cost=True,
            )
