# Release Audit — P06 EvalForge Orchestrator

**Audit Date:** 2026-12-25  
**Repository:** `Hardiik12/evalforge-orchestrator` (`public`, empty remote prior to push)  
**Baseline Commit:** `b5b293f` (`feat(P06): initial verified repository baseline with CI, docs, and hygiene`)  
**Maturity Classification:** **Functional backend prototype** (NOT production-ready)

## 1. Security Findings & Remediations

| Severity | Finding | Status | Evidence / Detail |
|---|---|---|---|
| **Critical (P0)** | Missing inbound auth on `/api/v1/evaluations*` (`HTTP 200` anonymously) | **Fixed** | Added `require_service_token` in `app/api/v1/deps.py` and attached it to `evaluations.router` in `app/api/v1/router.py`. Constant-time `hmac.compare_digest`, supports `X-EvalForge-Service-Token` and `Authorization: Bearer`, rejects conflicting/malformed dual headers (`401`), fails closed (`500`) on blank server token. |
| **High (P0)** | `docker-compose.yml` fell back to `prod_secret_token_123` (not in `insecure_defaults`) and hardcoded `POSTGRES_PASSWORD=evalforge` | **Fixed** | Tightened `app/core/config.py` (`prod_secret_token_123`, `changeme`, `""`, and `<16`-char check in `ENVIRONMENT=production`, including per-service overrides). Updated `docker-compose.yml` to `${SERVICE_SECRET_TOKEN:?...}` and `${POSTGRES_PASSWORD:?...}`. |
| **Medium** | `app/main.py` used `CORSMiddleware(allow_origins=["*"], allow_credentials=True)` | **Fixed** | Replaced with `CORS_ALLOWED_ORIGINS` (defaults to localhost origins); sets `allow_credentials=False` whenever `*` is configured. |
| **Medium** | `GET /api/v1/ready` returned raw `str(exc)` on DB failure | **Fixed** | Logs exception server-side and returns `"error": "database_unavailable"`. |
| **Low** | `P05SafetyRedTeamClient` fell back to `settings.SERVICE_SECRET_TOKEN` instead of `settings.p05_token` | **Fixed** | Updated `app/clients/p05_client.py` line 48 to use `settings.p05_token`. |
| **Medium** | `ResultAggregator` silently defaulted missing P02 `supported_rate` and P05 `attack_resilience_rate` to `1.0` | **Fixed** | Withholds missing scores as `MeasurementStatus.INSUFFICIENT_EVIDENCE` with `raw_score=None`. |
| **Low** | `OrchestrationService.execute_workflow` unconditionally appended P05 simulated-mode limitation | **Fixed** | Appends limitation only when `project_05_safety_redteam` executed with `is_simulated_cost=True`. |
| **Open (Medium)** | Single-stage `Dockerfile` runs as `root` on unpinned `python:3.11-slim` with no hash-locked lockfile | **Open** | Deferred; Docker daemon unavailable for build verification. |
| **Open (Low)** | GitHub repository visibility is `public` | **Open** | Recommend keeping `main` free of secrets/datasets (verified) or toggling visibility manually in GitHub settings (`gh` CLI not installed). |
| **Open (Low)** | No rate limiting, TLS termination, or OIDC/RBAC beyond shared service token | **Open** | Required before any internet-facing deployment. |

## 2. Correctness & Durability Defects (Open)

1. **`GET /api/v1/evaluations/{id}/summary` drops metrics:** Reconstructs `ProjectExecutionResponse(..., metrics={})` from `service_execution_links`, so historical summaries return `INSUFFICIENT_EVIDENCE` / `raw_score: null` (and map non-`COMPLETED` links to `FAILED`). Verified via in-process smoke test on 2026-12-25.
2. **Unused durable dispatch queue & status mismatch:** `create_evaluation_run` writes `NOT_DISPATCHED`, while `DispatchRepository.claim_next_dispatch` queries `PENDING`, and no background worker polls it.
3. **In-flight cancel race:** `execute_workflow` breaks on `CANCELLED` but still invokes status update toward `AGGREGATING` / terminal completion.
4. **Placeholder artifact hashes & URIs:** `EvidenceArtifactModel` uses `uuid.uuid4().hex` for `content_hash` and `mem://` URIs instead of SHA-256 content digests and files under `ARTIFACT_STORAGE_PATH`.
5. **Global run timeout & circuit breaker not implemented.**
6. **Hardcoded P01 fallback dataset UUID** in `StepDispatcher`.

## 3. Hygiene, Secret, Corpus & Data Scans (2026-12-25)

- **Secret scan** (`sk-`, `ghp_`, `AKIA`, `xox[baprs]-`, PEM private keys across repo files excluding `.venv`/`.git`/`storage`/`.db`/`.env`): **0 hits**.
- **P02 unresolved corpus overlap** (`230` sentences >= 50 chars from `benchmark/corpus_v2/*.txt`): **0 hits**.
- **Large files (> 1 MB):** **0 hits**.
- **Personal path scan (local absolute home paths):** **0 hits** in tracked/staged files. `16` pre-existing untracked legacy Markdown reports under `docs/` contain local paths and remain **excluded** from Git (preserved on disk).
- **Live SQLite DB (`evalforge_orchestrator.db`):** Gitignored and untouched (`alembic_version=003_pg_immutability_triggers`, `44` runs, `90` steps, `90` dispatch records, `306` events, `144` artifacts, `8` idempotency records, `71` service links).

## 4. Validation Results (2026-12-25)

- **Ruff (`python -m ruff check app tests`):** `All checks passed!`
- **Pytest (`python -m pytest tests/ -rs -q`):** **`131 passed, 35 skipped in 6.59s`** (`+15` new security/config/metric tests vs. `116` baseline). Skipped: `26` live HTTP (P01–P05 stopped), `9` live PostgreSQL (DB unreachable).
- **Dependency check (`python -m pip check`):** `No broken requirements found.`
- **Type checks (`mypy`/`pyright`):** Not installed.
- **Alembic clean SQLite migration:** `001_initial_orchestration_schema` → `002_durable_dispatch_and_events` → `003_pg_immutability_triggers (head)`.
- **In-process API smoke test (clean Alembic SQLite DB, `P05_SIMULATED_MODE=true`):**
  - `GET /health` → `200`, `GET /api/v1/ready` → `200` (`database_connected: true`)
  - `GET /api/v1/evaluations` unauth → `401`, conflicting dual headers → `401`, valid token → `200`
  - `POST /api/v1/evaluations` → `201 QUEUED`, replay → `200` (`is_idempotent_replay=true`), payload mismatch → `409 IDEMPOTENCY_PAYLOAD_CONFLICT`
  - `POST /{id}/execute` (P05 simulated) → `200 COMPLETED`, `safety_status=SIMULATED`, `safety_score=1.0`
  - `GET /{id}/summary` → `200`, `safety_status=INSUFFICIENT_EVIDENCE`, `safety_score=None` (honestly exposes unpersisted metrics gap)
- **Docker:** Daemon socket unreachable (`~/.docker/run/docker.sock`); container build not executed.

## 5. Excluded Local Files

- `.env` (if present), `evalforge_orchestrator.db`, `storage/` (gitignored)
- `16` untracked legacy phase/verification reports in `docs/` containing local filesystem paths: `PHASE_5_1_1_DURABLE_DISPATCH_CLOSURE_REPORT.md`, `PHASE_5_1_ORCHESTRATOR_FOUNDATION_REPORT.md`, `PHASE_5_2_P01_P02_INTEGRATION_REPORT.md`, `PHASE_5_3_P03_JUDGE_INTEGRATION_REPORT.md`, `PHASE_5_5B_2_1_SECURITY_EVIDENCE_CLOSURE_REPORT.md`, `PHASE_5_5C_2_FINAL_EVIDENCE_CLOSURE_REPORT.md`, `PHASE_6_1_1_FINAL_EVIDENCE_RECONCILIATION.md`, `PHASE_6_1_LIVE_DEMONSTRATION_VERIFICATION.md`, `PHASE_6_PORTFOLIO_RELEASE_REPORT.md`, `docker_compose_scope_audit.md`, `docker_compose_verification.md`, `live_e2e_execution_evidence.md`, `live_execution_provenance_audit.md`, `measurement_status_audit.md`, `skip_reason_reconciliation.md`, `test_count_reconciliation.md`.
