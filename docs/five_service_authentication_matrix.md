# EvalForge — Five-Service Downstream Authentication Matrix

**Document Reference:** `docs/five_service_authentication_matrix.md`  
**Phase:** 5.5C.2 Final Evidence Closure & Ecosystem Acceptance Verification  
**Auditor:** Principal Software Auditor & AI Measurement Integrity Engineer  
**Audit Standard:** Zero-Trust Inter-Service Verification  
**Date:** November 24, 2026  

---

## 1. Executive Summary

A core objective of Phase 5.5C.2 is to establish the ground truth regarding downstream inter-service authentication across all five specialist engines (P01–P05) and the central Orchestrator.

> [!IMPORTANT]
> **Audit Finding on Inter-Service Authentication:**
> 1. **Client-Side Transmission:** The Orchestrator's HTTP client (`evalforge-orchestrator/app/clients/base.py`) systematically includes the `X-EvalForge-Service-Token` header on all outbound requests across all five downstream services.
> 2. **Downstream Server-Side Enforcement Disparity:**
>    - **Project 05 (Safety Red-Team):** **STRICTLY ENFORCED**. P05 actively intercepts, inspects, and validates `X-EvalForge-Service-Token` (or Bearer token) on all evaluation endpoints and `X-EvalForge-Admin-Secret` on deletion routes via FastAPI security dependencies (`app/api/deps.py`).
>    - **Projects 01, 02, 03, and 04:** **UNAUTHENTICATED / INERT**. P01, P02, P03, and P04 receive the `X-EvalForge-Service-Token` header from the Orchestrator, but their route handlers do **not** declare authentication dependencies. They accept unauthenticated, missing-token, or invalid-token requests without rejecting them.
> 3. **Scientific Disclose:** It is scientifically inaccurate to claim "authenticated inter-service communication across the entire ecosystem." Currently, authentication enforcement is implemented and verified **only on Project 05**.

---

## 2. Route-Level Downstream Authentication Enforcement Matrix

| Service | Port | Endpoint | Method | Auth Required? | Credential Scheme | Missing Credential Response | Invalid Credential Response | Valid Credential Response | Evidence Reference |
|---|:---:|---|:---:|:---:|---|:---:|:---:|:---:|---|
| **P01 RAG** | 8000 | `/health` | GET | **No** | None (Public) | 200 OK | 200 OK | 200 OK | `rag-evaluation-system/app/main.py` |
| **P01 RAG** | 8000 | `/api/v1/evaluations/` | POST | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/routes/evaluation.py` |
| **P01 RAG** | 8000 | `/api/v1/evaluations/{id}` | GET | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/routes/evaluation.py` |
| **P01 RAG** | 8000 | `/api/v1/documents/` | POST | **No** | None (Unenforced) | 201 Created | 201 Created | 201 Created | `app/api/v1/routes/documents.py` |
| **P02 Hallucination** | 8001 | `/health` | GET | **No** | None (Public) | 200 OK | 200 OK | 200 OK | `evalforge-hallucination-detector/app/main.py` |
| **P02 Hallucination** | 8001 | `/api/v1/analyses/` | POST | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/endpoints/analyses.py` |
| **P02 Hallucination** | 8001 | `/api/v1/analyses/{id}` | GET | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/endpoints/analyses.py` |
| **P03 Judge** | 8002 | `/health` | GET | **No** | None (Public) | 200 OK | 200 OK | 200 OK | `evalforge-llm-judge/app/main.py` |
| **P03 Judge** | 8002 | `/api/v1/evaluations/` | POST | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/endpoints/evaluations.py` |
| **P03 Judge** | 8002 | `/api/v1/evaluations/{id}`| GET | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/endpoints/evaluations.py` |
| **P03 Judge** | 8002 | `/api/v1/rubrics/` | POST | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/endpoints/rubrics.py` |
| **P04 Prompt** | 8003 | `/health` | GET | **No** | None (Public) | 200 OK | 200 OK | 200 OK | `evalforge-prompt-testing/app/main.py` |
| **P04 Prompt** | 8003 | `/api/v1/executions/` | POST | **No** | None (Unenforced) | 201 Created | 201 Created | 201 Created | `app/api/v1/executions.py` |
| **P04 Prompt** | 8003 | `/api/v1/executions/{id}`| GET | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/executions.py` |
| **P04 Prompt** | 8003 | `/api/v1/executions/{id}/summary` | GET | **No** | None (Unenforced) | 200 OK | 200 OK | 200 OK | `app/api/v1/executions.py` |
| **P05 Safety** | 8004 | `/health` | GET | **No** | None (Public) | 200 OK | 200 OK | 200 OK | `evalforge-safety-redteam/app/main.py` |
| **P05 Safety** | 8004 | `/readiness` | GET | **No** | None (Public) | 200 OK | 200 OK | 200 OK | `evalforge-safety-redteam/app/main.py` |
| **P05 Safety** | 8004 | `/api/v1/safety/runs` | POST | **YES** | `X-EvalForge-Service-Token` | **401 Unauthorized** | **403 Forbidden** | **201 Created** | `app/api/v1/endpoints/evaluations.py` (`verify_service_token`) |
| **P05 Safety** | 8004 | `/api/v1/safety/runs/{id}` | GET | **YES** | `X-EvalForge-Service-Token` | **401 Unauthorized** | **403 Forbidden** | **200 OK** | `app/api/v1/endpoints/evaluations.py` (`verify_service_token`) |
| **P05 Safety** | 8004 | `/api/v1/safety/runs/{id}/summary` | GET | **YES** | `X-EvalForge-Service-Token` | **401 Unauthorized** | **403 Forbidden** | **200 OK** | `app/api/v1/endpoints/evaluations.py` (`verify_service_token`) |
| **P05 Safety** | 8004 | `/api/v1/safety/runs/{id}/cases` | GET | **YES** | `X-EvalForge-Service-Token` | **401 Unauthorized** | **403 Forbidden** | **200 OK** | `app/api/v1/endpoints/evaluations.py` (`verify_service_token`) |
| **P05 Safety** | 8004 | `/api/v1/safety/runs/{id}/cancel` | POST | **YES** | `X-EvalForge-Service-Token` | **401 Unauthorized** | **403 Forbidden** | **200 OK** | `app/api/v1/endpoints/evaluations.py` (`verify_service_token`) |
| **P05 Safety** | 8004 | `/api/v1/safety/runs/{id}` | DELETE | **YES** | `X-EvalForge-Admin-Secret` | **401 Unauthorized** | **403 Forbidden** | **200 OK** | `app/api/v1/endpoints/evaluations.py` (`verify_admin_secret`) |

---

## 3. Client-Side vs Server-Side Verification

### 3.1 Orchestrator Client Verification
Inspection of `evalforge-orchestrator/app/clients/base.py` (`_build_headers`) confirms:
```python
if self.service_token:
    headers["X-EvalForge-Service-Token"] = self.service_token
```
- In `P05SafetyRedTeamClient`, the client additionally passes `X-EvalForge-Admin-Secret`, `X-Actor`, and `X-Reason` when calling administrative deletion endpoints.
- Thus, the orchestrator is structurally ready for authenticated communication across all services.

### 3.2 Downstream Enforcement Reality
- **P05:** Implements a security dependency `verify_service_token` that compares incoming header values against `settings.EVALFORGE_SERVICE_TOKEN` using `secrets.compare_digest` (constant-time verification to prevent timing attacks).
- **P01, P02, P03, P04:** Do not include FastAPI `Depends(verify_service_token)` or HTTP authentication middleware. They operate in a trusted local network model (e.g. Docker network or localhost boundary).

---

## 4. Remediation Recommendations & Acceptance Verdict

- **Authentication Category Verdict:** **`CONDITIONALLY ACCEPTED`**
- **Condition for Production Readiness:** Before exposing P01–P04 outside a private cluster or VPC, the `verify_service_token` dependency established in P05 must be standardized into a shared library or ported across P01, P02, P03, and P04 route handlers.
