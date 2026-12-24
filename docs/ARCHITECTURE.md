# Architecture — EvalForge Orchestrator (P06)

**Version:** `1.0.0`  
**Service:** `evalforge-orchestrator` (`port 8008`)

## 1. System Context

P06 acts as the central HTTP control plane coordinating five independent specialist evaluation services:

```text
+--------------------+
| Client / CI Runner |
+---------+----------+
          | HTTP + X-EvalForge-Service-Token (or Bearer)
          | + optional Idempotency-Key
          v
+-------------------------------------------------------------------+
|               EvalForge Orchestrator (FastAPI :8008)              |
|                                                                   |
|  app/api/v1/router.py                                             |
|    - health.py (/health, /api/v1/health, /api/v1/ready) [public]  |
|    - evaluations.py (/api/v1/evaluations*) [require_service_token]|
|                                                                   |
|  OrchestrationService                                             |
|    - Canonical SHA-256 request fingerprint & IdempotencyRecord    |
|    - WorkflowStep + DispatchRecord creation (atomic TX)           |
|    - validate_run_transition (strict state machine)               |
|    - Inline sequential StepDispatcher invocation                  |
|    - ResultAggregator -> MultiDimensionalQualityProfile           |
|                                                                   |
|  Data Mappers (app/services/mapping/)                             |
|    - evidence_mapper.py   (P01 -> P02)                            |
|    - judge_mapper.py      (P01/P02 -> P03)                        |
|    - prompt_mapper.py     (P01/request -> P04)                    |
|    - safety_mapper.py     (P05 -> canonical metrics/artifacts)    |
+-----+-----------+-----------+-----------+-----------+-------------+
      |           |           |           |           |
   P01 RAG    P02 NLI     P03 Judge   P04 Prompt  P05 Safety
   (:8000)    (:8001)     (:8002)     (:8003)     (:8004 or mock)
```

## 2. Layered Module Map

| Layer | Path | Responsibility |
|---|---|---|
| Entrypoint | `app/main.py` | Lifespan DB init/close, configurable CORS middleware, router registration, root `/health` |
| Configuration | `app/core/config.py` | Pydantic `Settings`, per-service URLs/timeouts/tokens, `CORS_ALLOWED_ORIGINS`, production token validator (>=16 chars, rejects placeholders) |
| Security utils | `app/core/security.py` | Secret redaction regexes, canonical JSON SHA-256 hashing, constant-time `hmac.compare_digest` verification |
| Inbound auth | `app/api/v1/deps.py` | `require_service_token` FastAPI dependency enforcing `X-EvalForge-Service-Token` / `Authorization: Bearer` with dual-header conflict rejection and fail-closed `500` |
| Contracts | `app/contracts/` | `enums.py`, `requests.py`, `responses.py`, `shared_evidence.py`, `p01_contract.py`, `p03_contract.py`, `p04_contract.py`, `p05_contract.py` |
| HTTP clients | `app/clients/` | `BaseServiceClient` (pooling, `trust_env=False`, correlation headers, selective retry), `P01RAGClient`, `P02HallucinationClient`, `P03JudgeClient`, `P04PromptTestingClient`, `P05SafetyRedTeamClient`, `P05SafetyMockClient` |
| Persistence | `app/db/session.py`, `app/models/orchestration.py`, `app/repositories/` | Async SQLAlchemy (`aiosqlite`/`asyncpg`) with 7 ORM tables and Alembic migrations `001`–`003` |
| Orchestration | `app/services/orchestration/` | `OrchestrationService` and `state_machine.py` |
| Dispatch | `app/services/dispatch/dispatcher.py` | Per-service request construction, upstream failure skip propagation, `ServiceTimeoutError` -> `OUTCOME_UNKNOWN` |
| Aggregation | `app/services/aggregation/aggregator.py` | Decoupled 5-dimension `MultiDimensionalQualityProfile` with explicit `MeasurementStatus` |

## 3. Database Schema (Alembic `003_pg_immutability_triggers`)

1. `evaluation_runs` — Top-level run metadata, `workflow_type`, `status`, `request_fingerprint`, `contract_version`, JSON `configuration`, timestamps.
2. `workflow_steps` — One row per module selected in the request (`project_id`, `step_name`, `status`, `attempt_count`, `output_reference`, `error_code`).
3. `dispatch_records` — Unique `dispatch_key` (`dsp_{run_id}_{project_id}`), `payload_hash`, `dispatch_status`, `attempt_count`, `claimed_by`, `lease_expires_at`, `last_error_code`.
4. `service_execution_links` — Unique `(project_id, project_execution_id)` mapping canonical run IDs to downstream execution IDs and `correlation_id`.
5. `evidence_artifacts` — Artifact metadata rows (`originating_project`, `artifact_type`, `content_hash`, `storage_reference`, JSON `provenance`).
6. `idempotency_records` — Unique `idempotency_key` mapped to `request_fingerprint` and `evaluation_run_id`.
7. `evaluation_events` — Append-only chronological audit event log (`RUN_CREATED`, `DISPATCH_SENT`, `DISPATCH_SUCCEEDED`, `DISPATCH_FAILED`, `DISPATCH_OUTCOME_UNKNOWN`, `DISPATCH_SKIPPED`, `RUN_AGGREGATING`, `RUN_COMPLETED`, `RUN_CANCELLED`).

Migration `003_pg_immutability_triggers` installs PostgreSQL triggers (`trg_prevent_terminal_run_update`, `trg_prevent_historical_run_deletion`) blocking status mutations out of terminal states and deletion of `COMPLETED`/`COMPLETED_WITH_FAILURES` runs. On SQLite, migration `003` is a no-op.

Note: `app/db/session.py:init_db()` runs `Base.metadata.create_all` on FastAPI startup rather than invoking Alembic automatically.

## 4. Trust Boundaries & Credential Flow

- **External client → P06:** Protected by `require_service_token` on `/api/v1/evaluations*`. Accepts `X-EvalForge-Service-Token` or `Authorization: Bearer`. Public routes are strictly `/health`, `/api/v1/health`, and `/api/v1/ready`.
- **P06 → P01–P05:** `BaseServiceClient` attaches `X-Originating-Service: evalforge-orchestrator`, `X-EvalForge-Service-Token: <per-service token>`, `X-Evaluation-Run-ID`, `X-Correlation-ID`, and optional `Idempotency-Key`. `trust_env=False` prevents unexpected proxy forwarding of internal tokens.
- **Database:** Readiness endpoint sanitizes DB connection errors (`error: "database_unavailable"`) and logs details server-side only.
- **CORS:** Driven by `CORS_ALLOWED_ORIGINS` (defaulting to localhost origins); `allow_credentials` is automatically disabled if `*` is explicitly configured.
- **Shared contract duplication:** Pydantic schemas (`shared_evidence.py`, `p01_contract.py`..`p05_contract.py`) are maintained as local copies inside P06 rather than imported from a versioned shared package.

## 5. Known Architectural Gaps

- No standalone background worker consuming `dispatch_records` (see [WORKFLOW_EXECUTION_MODEL.md](WORKFLOW_EXECUTION_MODEL.md)).
- No persisted step-level metrics column/table, causing historical `GET /api/v1/evaluations/{id}/summary` to return `INSUFFICIENT_EVIDENCE` / `raw_score: null`.
- `EvidenceArtifactModel` writes random UUID strings into `content_hash` and `mem://` URIs into `storage_reference` rather than writing content-addressed files to `ARTIFACT_STORAGE_PATH`.
- No distributed tracing (OpenTelemetry), Prometheus metrics endpoint, rate limiting, or circuit breaker.
