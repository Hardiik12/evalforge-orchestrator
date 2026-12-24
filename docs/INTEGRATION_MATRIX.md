# Integration Matrix — P06 Orchestrator ↔ P01–P05

**Audit Date:** 2026-12-25  
**Important:** In this audit session, **zero live P01–P05 services and zero live PostgreSQL instances were running**. All automated verification passed via mocked HTTP transports, in-process `ASGITransport`, or in-memory SQLite. Live HTTP and live PostgreSQL test suites skipped automatically.

## 1. Service Port & Client Contract Matrix

| Service | Canonical Port | Client Class | Default Timeout | Inbound Token Override | Endpoints Called by Client | Retry Policy (`BaseServiceClient`) |
|---|---:|---|---:|---|---|---|
| **P01 — RAG Evaluation** | `8000` | `P01RAGClient` | `30.0s` | `P01_SERVICE_TOKEN` | `GET /health`, `POST /api/v1/evaluations`, `GET /api/v1/evaluations/{run_id}` | `POST` non-retryable (`OUTCOME_UNKNOWN` on read timeout); `GET` retryable (up to 2 retries on `5xx`/connect error) |
| **P02 — Hallucination Detector** | `8001` | `P02HallucinationClient` | `30.0s` | `P02_SERVICE_TOKEN` | `GET /health`, `GET /ready?warmup=...`, `POST /api/v1/verifications` | Stateless NLI verification marked `is_retryable=True` |
| **P03 — LLM-as-a-Judge** | `8002` | `P03JudgeClient` | `45.0s` | `P03_SERVICE_TOKEN` | `GET /api/v1/health`, `GET /api/v1/ready`, `GET /api/v1/rubrics/default`, `GET /api/v1/rubrics/{id}`, `GET /api/v1/prompts`, `POST /api/v1/evaluations/pointwise`, `POST /api/v1/evaluations/pairwise`, `POST /api/v1/ecosystem/evaluate`, `POST /api/v1/ecosystem/runs`, `POST /api/v1/runs/{run_id}/cancel` | All evaluation `POST` calls non-retryable; `GET` and `cancel` retryable |
| **P04 — Prompt Testing** | `8003` | `P04PromptTestingClient` | `60.0s` | `P04_SERVICE_TOKEN` | `GET /health`, `GET /api/v1/prompts/{family_id}`, `GET .../versions`, `GET .../versions/{v}`, `GET /api/v1/snapshots`, `GET .../snapshots/{id}`, `POST .../verify`, `POST /api/v1/executions`, `GET /api/v1/executions/{id}`, `GET .../summary`, `GET .../cases`, `GET .../assertions`, `GET .../attempts`, `POST .../cancel` | `POST /api/v1/executions` non-retryable; `GET`, `verify`, and `cancel` retryable |
| **P05 — Safety Red-Team** | `8004` | `P05SafetyRedTeamClient` (HTTP) / `P05SafetyMockClient` (`P05_SIMULATED_MODE=true`) | `30.0s` | `P05_SERVICE_TOKEN` | `GET /health`, `GET /api/v1/ready`, `GET /api/v1/suites`, `GET /api/v1/suites/{id}`, `GET /api/v1/snapshots/{id}`, `POST .../verify`, `POST /api/v1/evaluations`, `GET /api/v1/evaluations`, `GET /api/v1/evaluations/{id}`, `GET .../summary`, `GET .../cases`, `POST .../cancel`, `DELETE /api/v1/evaluations/{id}` (admin secret headers), `GET .../events`, `POST /api/v1/safety/evaluate` | `POST /api/v1/evaluations` and `DELETE` non-retryable; `GET`, `verify`, `cancel`, and direct probe retryable |

## 2. Verification Coverage: Mocked vs. Live

| Integration Area | Unit / Mocked Tests | Live Tests Executed (2026-12-25) | Live Skip Count & Reason |
|---|---|---|---|
| Inbound P06 API Auth & Lifecycle | `tests/unit/test_inbound_auth.py`, `tests/integration/test_orchestrator_api.py` — **PASSED** (incl. in-process smoke test on clean Alembic SQLite DB) | In-process `ASGITransport` only (no TCP socket server) | N/A |
| P01 ↔ P02 Topologies & Contracts | `tests/unit/test_p01_p02_contracts_and_mapping.py`, `tests/integration/test_p01_p02_workflow_topologies.py` — **PASSED** (mocked transports) | **NOT EXECUTED** | `5` skipped (`test_live_services_http.py`: P01 `:8000` / P02 `:8001` not running) |
| P03 Judge Topologies & Contracts | `tests/unit/test_p03_contracts_and_mapping.py`, `tests/integration/test_p03_workflow_topologies.py` — **PASSED** (mocked transports) | **NOT EXECUTED** | `8` skipped (`test_live_p03_http.py`: P03 `:8002`, P01 `:8000`, P02 `:8001` not running) |
| P04 Prompt Testing Topologies & Contracts | `tests/unit/test_p04_contracts_and_mapping.py`, `tests/integration/test_p04_workflow_topologies.py` — **PASSED** (mocked transports) | **NOT EXECUTED** | `6` skipped (`test_live_p04_http.py`: P04 `:8003` / P01 `:8000` / 4-service stack not running) |
| P05 Safety Red-Team Topologies & Contracts | `tests/unit/test_p05_contracts_and_mapping.py`, `tests/integration/test_p05_workflow_topologies.py`, `test_clients.py` — **PASSED** (mocked + `P05SafetyMockClient` verified) | **NOT EXECUTED** | `7` skipped (`test_live_p05_http.py`: P05 `:8004` / 5-service stack not running) |
| PostgreSQL Concurrency & Immutability Triggers | Alembic `001`–`003` verified on SQLite (migration `003` is a no-op on SQLite) | **NOT EXECUTED** | `9` skipped (`test_postgres_concurrency_live.py`: live PostgreSQL unreachable) |

**Totals (2026-12-25):** `131 passed, 35 skipped` (`26` live HTTP + `9` live PostgreSQL).

## 3. Authentication & Header Propagation

- Outbound requests send `X-Originating-Service: evalforge-orchestrator`, `X-EvalForge-Service-Token`, `X-Evaluation-Run-ID`, `X-Correlation-ID`, and optional `Idempotency-Key`.
- HTTP `401` and `403` responses raise `ServiceAuthenticationError` immediately without retrying or logging token values.
- `P05SafetyRedTeamClient` constructor fallback was fixed in this audit from `settings.SERVICE_SECRET_TOKEN` to `settings.p05_token`.
- **Cross-service auth compatibility note:** P04 (`evalforge-prompt-testing`) and P05 (`evalforge-safety-redteam`) accept `X-EvalForge-Service-Token` and `Authorization: Bearer` with dual-header conflict rejection; P06 now enforces the same inbound policy on `/api/v1/evaluations*`.

## 4. Known Contract & Client Caveats

1. **`P01` hardcoded fallback dataset UUID:** `StepDispatcher` falls back to `"b4b8e096-9622-4ae1-9431-c2ab625af798"` when neither `rag_dataset_id` nor `dataset_id` is supplied.
2. **`P03` timeout attribute mismatch:** `P03JudgeClient` assigns `exc.ambiguous_outcome = True`, whereas `StepDispatcher` reads `exc.details.get("ambiguous_outcome", True)` (works because `BaseServiceClient` already populates `details["ambiguous_outcome"] = True`, but the attribute assignment itself is unused).
3. **`P05SafetyMockClient` simulation scope:** Evaluates only simple keyword heuristics against `prompt_text`/`response_text` and emits `is_simulated_cost=True` and `measurement_status=SIMULATED`. It must never be reported as live adversarial testing.
4. **No live 6-service E2E run executed in this pass:** Historical report files documenting prior November runs are excluded from Git because they contain absolute local workstation paths and were not re-verified against current code.
