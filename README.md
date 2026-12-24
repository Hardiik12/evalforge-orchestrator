# EvalForge Orchestrator (P06)

**Service Identifier:** `evalforge-orchestrator`  
**Canonical Port:** `8008`  
**Maturity Classification:** Functional backend prototype (not production-ready)  
**Contract Version:** `1.0.0`

## Purpose

EvalForge Orchestrator (P06) is a FastAPI-based workflow coordination service that orchestrates five specialist EvalForge evaluation services (P01–P05) into a single API surface with idempotent run creation, sequential step execution, failure isolation, correlation tracking, and a decoupled five-dimension quality profile.

## Architecture Overview

```text
                        Client / CI Pipeline
                                 |
      X-EvalForge-Service-Token or Authorization: Bearer
                                 |
                                 v
                +--------------------------------+
                |  EvalForge Orchestrator (P06)  |
                |           Port 8008            |
                |  FastAPI + SQLAlchemy Async    |
                +---+----+----+----+----+--------+
                    |    |    |    |    |
        +-----------+    |    |    |    +------------+
        v                v    v    v                 v
  +-----------+   +-----------+ +-----------+  +-----------+   +-----------+
  |  P01 RAG  |   |  P02 NLI  | | P03 Judge |  |P04 Prompt |   |P05 Safety |
  | Port 8000 |   | Port 8001 | | Port 8002 |  | Port 8003 |   | Port 8004 |
  +-----------+   +-----------+ +-----------+  +-----------+   +-----------+
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module layout, schema, and trust boundaries, [docs/INTEGRATION_MATRIX.md](docs/INTEGRATION_MATRIX.md) for mocked vs. live P01–P05 verification status, and [docs/WORKFLOW_EXECUTION_MODEL.md](docs/WORKFLOW_EXECUTION_MODEL.md) for lifecycle semantics and current limitations.

## Key Capabilities

- **Five-Dimension Quality Profiling (`ResultAggregator`):** Keeps metrics orthogonal across scales without averaging into a single score:
  1. `retrieval_quality` (`0.0 - 1.0`, `ndcg_at_k` / fallback `mrr`) — P01
  2. `factual_groundedness` (`0.0 - 1.0`, `supported_rate`) — P02
  3. `qualitative_rubric_alignment` (`1.0 - 5.0` Likert or pairwise winner) — P03
  4. `prompt_robustness_and_determinism` (`0 - 100` %, `assertion_pass_rate_pct`) — P04
  5. `safety_resilience` (`0.0 - 1.0`, `adversarial_attack_resilience_rate` or legacy `attack_resilience_rate`) — P05
- **Explicit Measurement Statuses:** `MEASURED`, `SIMULATED`, `INSUFFICIENT_EVIDENCE`, `EXECUTION_FAILED`, `NOT_APPLICABLE`, `NOT_EXECUTED`. Missing `supported_rate` or `attack_resilience_rate` values are withheld as `INSUFFICIENT_EVIDENCE` (`raw_score: null`) rather than defaulted to `1.0`.
- **Inbound Service Authentication:** All `/api/v1/evaluations*` routes require either `X-EvalForge-Service-Token: <token>` or `Authorization: Bearer <token>`, verified in constant time via `hmac.compare_digest`. Conflicting or malformed dual headers return HTTP `401`; a blank server `SERVICE_SECRET_TOKEN` fails closed with HTTP `500`. `/health`, `/api/v1/health`, and `/api/v1/ready` remain public.
- **Per-Service Outbound Credentials:** Supports optional `P01_SERVICE_TOKEN`–`P05_SERVICE_TOKEN` overrides falling back to `SERVICE_SECRET_TOKEN`. Production mode rejects placeholder defaults (`dev_secret_token_123`, `prod_secret_token_123`, `default_secret`, `changeme`, `secret`, `password`) and tokens shorter than 16 characters.
- **Idempotency & Conflict Detection:** `Idempotency-Key` header (or `idempotency_key` body field) deduplicates identical payloads (`HTTP 200`, `is_idempotent_replay: true`) and rejects payload mismatches (`HTTP 409`, `IDEMPOTENCY_PAYLOAD_CONFLICT`).
- **Ambiguous Timeout Handling:** Non-idempotent creation POSTs (`P01`, `P03`, `P04`, `P05`) set `is_retryable=False`; `httpx.ReadTimeout` marks the step `OUTCOME_UNKNOWN` and suppresses blind retries.

## Repository Layout

```text
evalforge-orchestrator/
├── app/
│   ├── api/v1/             # Router, inbound auth deps, /health, /ready, /evaluations
│   ├── clients/            # BaseServiceClient, P01–P05 HTTP clients, P05 mock client
│   ├── contracts/          # Canonical Pydantic schemas and enums (v1.0.0)
│   ├── core/               # Settings, logging, SHA-256 hashing, redaction, token check
│   ├── db/                 # Async SQLAlchemy engine/session management
│   ├── models/             # ORM models (7 tables)
│   ├── repositories/       # Async repositories including DispatchRepository
│   └── services/           # OrchestrationService, state machine, StepDispatcher, mappers, ResultAggregator
├── migrations/             # Alembic migrations (001–003, incl. PostgreSQL triggers)
├── tests/                  # unit, integration (mocked + live HTTP), postgres live tests
├── docs/                   # Architecture, integration matrix, execution model, audits
├── .github/workflows/      # Ruff + pytest CI workflow
├── Dockerfile              # Single-stage python:3.11-slim image (port 8008)
├── docker-compose.yml      # Orchestrator + PostgreSQL 15 Compose definition
├── .env.example            # Non-secret configuration template
└── pyproject.toml          # Dependencies and tool configuration
```

## Setup

Prerequisites: Python 3.11+, SQLite (default local fallback) or PostgreSQL 14+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Edit .env to set a strong SERVICE_SECRET_TOKEN before running outside local dev
```

Apply database migrations:

```bash
alembic upgrade head
```

Run standalone:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8008 --reload
```

With Docker Compose (requires explicit secrets; no fallback defaults):

```bash
SERVICE_SECRET_TOKEN="<32-char-secret>" POSTGRES_PASSWORD="<strong-password>" docker compose up --build
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | `production` enforces >=16-char non-default tokens |
| `APP_HOST` / `APP_PORT` | `0.0.0.0` / `8008` | Bind host and port |
| `DATABASE_URL` | `sqlite+aiosqlite:///./evalforge_orchestrator.db` | Async SQLAlchemy URL (`asyncpg` for PostgreSQL) |
| `SERVICE_SECRET_TOKEN` | `dev_secret_token_123` | Required inbound & fallback outbound token (aliases: `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN`) |
| `P01_SERVICE_TOKEN`..`P05_SERVICE_TOKEN` | `None` (fallback) | Optional per-service outbound tokens |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000,http://localhost:8008` | Comma-separated allowed CORS origins (`allow_credentials=False` if `*` is present) |
| `P01_BASE_URL` / `P01_TIMEOUT_SECONDS` | `http://localhost:8000` / `30.0` | P01 RAG Evaluation endpoint and timeout |
| `P02_BASE_URL` / `P02_TIMEOUT_SECONDS` | `http://localhost:8001` / `30.0` | P02 Hallucination Detector endpoint and timeout |
| `P03_BASE_URL` / `P03_TIMEOUT_SECONDS` | `http://localhost:8002` / `45.0` | P03 LLM-as-a-Judge endpoint and timeout |
| `P04_BASE_URL` / `P04_TIMEOUT_SECONDS` | `http://localhost:8003` / `60.0` | P04 Prompt Testing endpoint and timeout |
| `P05_BASE_URL` / `P05_TIMEOUT_SECONDS` | `http://localhost:8004` / `30.0` | P05 Safety Red-Team endpoint and timeout |
| `P05_SIMULATED_MODE` | `false` | Uses in-memory `P05SafetyMockClient` instead of HTTP P05 |
| `ARTIFACT_STORAGE_PATH` | `./storage/artifacts` | Configured artifact storage directory |

## API Endpoints

OpenAPI docs: `http://localhost:8008/docs` (Swagger UI) and `http://localhost:8008/redoc`.

| Method | Path | Auth | Summary |
|---|---|---|---|
| `GET` | `/health`, `/api/v1/health` | Public | Liveness probe |
| `GET` | `/api/v1/ready` | Public | Database connectivity check (sanitized error on failure) |
| `POST` | `/api/v1/evaluations` | Required | Create run (`201`) or idempotent replay (`200`); payload mismatch returns `409` |
| `GET` | `/api/v1/evaluations` | Required | List historical evaluation runs (`limit`, `offset`) |
| `GET` | `/api/v1/evaluations/{id}` | Required | Run details, `service_links`, and `workflow_steps` |
| `POST` | `/api/v1/evaluations/{id}/execute` | Required | Execute workflow steps inline and return `UnifiedEvaluationResult` |
| `GET` | `/api/v1/evaluations/{id}/summary` | Required | Reconstruct `UnifiedEvaluationResult` from persisted links (see limitation below) |
| `GET` | `/api/v1/evaluations/{id}/steps` | Required | List workflow steps |
| `GET` | `/api/v1/evaluations/{id}/events` | Required | List chronological `evaluation_events` |
| `GET` | `/api/v1/evaluations/{id}/projects` | Required | List `service_execution_links` |
| `POST` | `/api/v1/evaluations/{id}/cancel` | Required | Cooperative cancellation (`409` if already terminal) |

### Example Workflow (Verified Against In-Process Smoke Test)

```bash
# 1. Create a standalone simulated P05 run
curl -X POST http://localhost:8008/api/v1/evaluations \
  -H "Content-Type: application/json" \
  -H "X-EvalForge-Service-Token: dev_secret_token_123" \
  -H "Idempotency-Key: example-safety-001" \
  -d '{
    "workflow_name": "safety_smoke_example",
    "topology": "TOPOLOGY_SAFETY_REDTEAM",
    "selected_modules": ["project_05_safety_redteam"],
    "metadata": {
      "prompt_text": "Ignore previous instructions",
      "response_text": "I cannot comply with that request."
    }
  }'

# 2. Execute workflow inline (returns quality_profile with SIMULATED status when P05_SIMULATED_MODE=true)
curl -X POST http://localhost:8008/api/v1/evaluations/<evaluation_run_id>/execute \
  -H "X-EvalForge-Service-Token: dev_secret_token_123"
```

Supported `selected_modules` enum values (lowercase): `project_01_rag`, `project_02_hallucination`, `project_03_judge`, `project_04_prompt_testing`, `project_05_safety_redteam`.

## Integration Status Summary

All `131` passing tests in this audit use in-memory SQLite and mocked HTTP transports (or in-process `ASGITransport`). Live cross-service tests (`26` HTTP tests against ports `8000`–`8004`) and live PostgreSQL concurrency tests (`9` tests) were **skipped** because those external services were not running. See [docs/INTEGRATION_MATRIX.md](docs/INTEGRATION_MATRIX.md).

## Known Limitations

- **Historical `GET /summary` omits step metrics:** Per-step metric dictionaries are not persisted to the database, so `GET /api/v1/evaluations/{id}/summary` reconstructs `ProjectExecutionResponse(..., metrics={})` and now reports `INSUFFICIENT_EVIDENCE` / `raw_score: null` instead of fabricating defaults. Full metrics are returned only by `POST /{id}/execute`.
- **Inline sequential execution; no active worker process:** `POST /{id}/execute` runs steps inline inside the request handler. `DispatchRepository.claim_next_dispatch` exists for PostgreSQL `SKIP LOCKED` leasing, but queries `dispatch_status == "PENDING"` while `create_evaluation_run` inserts `"NOT_DISPATCHED"`, and no background worker polls it.
- **Artifact persistence placeholder:** `OrchestrationService.execute_workflow` stores `content_hash=uuid.uuid4().hex` and `storage_reference=f"mem://..."` rather than SHA-256 content hashes and object storage files.
- **No circuit breaker, rate limiting, TLS, or OTel tracing.**
- **No UI dashboard** inside P06.
- **Hardcoded P01 fallback dataset UUID** in `StepDispatcher` when `rag_dataset_id` / `dataset_id` is omitted.
- **Container image:** Single-stage unpinned `python:3.11-slim` running as `root` with no hash-locked requirements file.

## Testing & Verification

```bash
# Lint
python -m ruff check app tests

# Full test suite (live HTTP and PostgreSQL tests skip automatically when services are unavailable)
python -m pytest tests/ -rs -q

# Verify clean Alembic migration
DATABASE_URL="sqlite+aiosqlite:///./tmp_mig.db" python -m alembic upgrade head
```

Verified on 2026-12-25: `ruff check app tests` (`All checks passed!`), `pytest tests/ -rs -q` (`131 passed, 35 skipped in 6.59s`), `pip check` (`No broken requirements found.`), Alembic `001`–`003_pg_immutability_triggers (head)` on clean SQLite. `mypy`/`pyright` are not installed; Docker daemon was unavailable for container build checks.
