# Development Roadmap — P06 EvalForge Orchestrator

**Classification:** **Functional backend prototype** (NOT production-ready)

## 1. Completed in This Audit (2026-12-25)
- Enforced constant-time inbound authentication across `/api/v1/evaluations*` with dual-header conflict rejection and fail-closed `500` on blank server token.
- Hardened `validate_production_credentials` (blocks `prod_secret_token_123`, `changeme`, and `<16`-char secrets) and removed insecure fallbacks from `docker-compose.yml`.
- Replaced wildcard CORS + credentials with configurable `CORS_ALLOWED_ORIGINS`.
- Sanitized `GET /api/v1/ready` database errors.
- Fixed `P05SafetyRedTeamClient` fallback token (`settings.p05_token`), removed unconditional P05 simulated-mode limitation string, and stopped silently defaulting missing P02/P05 metrics to `1.0`.
- Added 15 new unit/security tests (`131 passed, 35 skipped`).

## 2. Prioritized Next Milestones

### Milestone 1 — Execution & Persistence Correctness (P1)
- Persist per-step `metrics` JSON and `is_simulated_cost` on `workflow_steps` (or a dedicated step-result table) so `GET /api/v1/evaluations/{id}/summary` returns real historical scores and preserves `SKIPPED` / `OUTCOME_UNKNOWN`.
- Fix `execute_workflow` cancellation race so breaking out on `CANCELLED` exits immediately without overwriting terminal status.
- Propagate cancellation HTTP calls to in-flight P03/P04/P05 executions and enforce `EvaluationRequest.timeout_seconds` deadlines.
- Replace random `uuid4().hex` `content_hash` / `mem://` URIs in `EvidenceArtifactModel` with real SHA-256 digests and filesystem/object storage under `ARTIFACT_STORAGE_PATH`.
- Remove the hardcoded P01 fallback dataset UUID in `StepDispatcher` (fail with `422` when omitted).

### Milestone 2 — Durable Background Worker & Reliability (P1)
- Align `DispatchRecord` initial status (`NOT_DISPATCHED` vs. `PENDING`) and implement a dedicated async worker process invoking `claim_next_dispatch` (PostgreSQL `SKIP LOCKED`) and `recover_stale_leases`.
- Add per-service circuit breakers and bulkheads; consider parallel DAG execution for independent branches (e.g., P04 and P05).
- Switch startup schema management from `Base.metadata.create_all` to explicit Alembic migration checks.

### Milestone 3 — Hardening, Live CI & Ecosystem Integration (P2)
- Harden `Dockerfile` (multi-stage, pinned base digest, non-root user, hash-locked requirements).
- Add CI jobs with a PostgreSQL 15 service container running `tests/postgres/` and a multi-service Compose smoke test across P01–P06.
- Extract shared versioned contract schemas (`shared_evidence`, P01–P05 DTOs) into an installable package to remove duplicated Pydantic models across repos.
- Add OpenTelemetry tracing, Prometheus metrics, rate limiting, and TLS/OIDC auth options for external access.
- Build a lightweight unified platform UI linking P01–P05 drill-downs.
- Review `Hardiik12/evalforge-orchestrator` visibility and CI permissions (currently `public`).
