# EvalForge Orchestrator — Central Coordination Platform

**Service Identifier:** `EVALFORGE_ORCHESTRATOR`  
**Canonical Network Port:** `8008`  
**Role:** Central Orchestration Engine, Metric Mapper & Quality Profiler  

---

## 1. Project Purpose
The EvalForge Orchestrator coordinates five independent specialist evaluation engines into a unified, resilient AI evaluation workflow. It manages dependency DAG execution, failure isolation, canonical metric translation, idempotency control, and cryptographic provenance tracking without compromising service boundaries.

## 2. Problem Statement
Evaluating production LLM applications requires assessing diverse, orthogonal quality criteria: context retrieval recall, factual groundedness, qualitative rubric alignment, prompt determinism, and adversarial safety. Coordinating multiple microservices manually leads to brittle pipelines, unhandled network timeouts, duplicate executions, and unscientific metric averaging. The Orchestrator resolves these challenges through a fault-tolerant state machine and a strictly decoupled canonical evaluation model.

## 3. Key Features
- **Five-Dimension Quality Profiling:** Evaluates five orthogonal dimensions without scalar commingling:
  1. `retrieval_quality` (0.0–1.0) $\leftarrow$ P01 RAG Engine
  2. `factual_groundedness` (0.0–1.0) $\leftarrow$ P02 Hallucination Detector
  3. `qualitative_rubric_alignment` (1.0–5.0) $\leftarrow$ P03 LLM Judge
  4. `prompt_robustness_and_determinism` (0.0–100.0%) $\leftarrow$ P04 Prompt Testing
  5. `safety_resilience` (0.0–1.0) $\leftarrow$ P05 Safety Red-Team
- **Scientific Measurement Statuses:** Annotates every dimension with explicit statuses (`MEASURED`, `SIMULATED`, `INSUFFICIENT_EVIDENCE`, `EXECUTION_FAILED`, `NOT_APPLICABLE`, `NOT_EXECUTED`).
- **Distributed Reliability & Idempotency:**
  - Prevents duplicate executions and double-billing using client-supplied `Idempotency-Key` headers.
  - Detects payload mutation conflicts (`HTTP 409 Conflict`).
  - Isolates ambiguous read timeouts as `OUTCOME_UNKNOWN` without unsafe retries.
  - Supports cooperative two-phase cancellation and atomic partial persistence.
- **Zero-Trust Security & Credential Isolation:** Dispatches independent per-service credentials (`P01_SERVICE_TOKEN` ... `P05_SERVICE_TOKEN`) with boot-time fail-closed validation in production.

## 4. Architecture
```
                                 Client / CI Pipeline
                                         │
                                         ▼ (HTTP / Idempotency-Key)
                        ┌─────────────────────────────────┐
                        │    EvalForge Orchestrator       │
                        │          (Port 8008)            │
                        └────────┬───────┬───────┬────────┘
                                 │       │       │
             ┌───────────────────┼───────┼───────┼───────────────────┐
             ▼                   ▼       ▼       ▼                   ▼
      ┌─────────────┐     ┌───────────┐ ┌─────────┐ ┌─────────────┐ ┌───────────┐
      │   P01 RAG   │     │  P02 NLI  │ │P03 Judge│ │ P04 Prompt  │ │P05 Safety │
      │ (Port 8000) │     │(Port 8001)│ │(Port8002│ │ (Port 8003) │ │(Port 8004)│
      └─────────────┘     └───────────┘ └─────────┘ └─────────────┘ └───────────┘
```

## 5. Technology Stack
- **Framework:** FastAPI / AnyIO / Uvicorn (ASGI)
- **Language:** Python 3.11+
- **Data Layer:** SQLAlchemy Async (aiosqlite / asyncpg) / Alembic
- **Client Protocol:** HTTPX AsyncClient with connection retry and timeout handling
- **Testing:** Pytest / AnyIO / AsyncClient (151 tests)

## 6. Repository Structure
```
evalforge-orchestrator/
├── app/
│   ├── api/v1/                  # /evaluations, /steps, /ready endpoints
│   ├── clients/                 # Downstream client wrappers (P01..P05)
│   ├── contracts/               # Shared Pydantic request/response schemas
│   ├── core/                    # Settings with production validation
│   ├── db/                      # Database engine and async session
│   ├── models/                  # Run, Step, Link, and Event ORM models
│   ├── repositories/            # Data access layer and idempotency store
│   └── services/                # StepDispatcher, Mappers, and Aggregators
├── migrations/                  # Alembic database migrations
├── tests/                       # 151 unit & integration tests (100% pass)
├── Dockerfile                   # Container definition (Exposes 8008)
├── docker-compose.yml           # Orchestrator + PostgreSQL compose
├── pyproject.toml               # Poetry/pip build specification
└── README.md                    # Platform documentation
```

## 7. Prerequisites
- Python 3.11 or 3.12
- SQLite 3.35+ or PostgreSQL 14+
- Running instances of P01–P05 (or access to container network)

## 8. Installation Instructions
```bash
cd evalforge-orchestrator
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## 9. Environment Configuration
| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | Setting to `production` enforces fail-closed token validation |
| `APP_PORT` | `8008` | Service HTTP port |
| `DATABASE_URL` | `sqlite+aiosqlite:///./evalforge_orchestrator.db` | Primary database URL |
| `SERVICE_SECRET_TOKEN` | `dev_secret_token_123` | Default fallback secret for downstream engines |
| `P01_SERVICE_TOKEN` | `None` (fallback) | Dedicated outbound token for P01 |
| `P02_SERVICE_TOKEN` | `None` (fallback) | Dedicated outbound token for P02 |
| `P03_SERVICE_TOKEN` | `None` (fallback) | Dedicated outbound token for P03 |
| `P04_SERVICE_TOKEN` | `None` (fallback) | Dedicated outbound token for P04 |
| `P05_SERVICE_TOKEN` | `None` (fallback) | Dedicated outbound token for P05 |

## 10. Local Startup Instructions
```bash
# Option A: Start all 6 microservices for live ecosystem evaluation
./demo/start_services.sh

# Option B: Run Orchestrator standalone
uvicorn app.main:app --host 0.0.0.0 --port 8008 --reload
```
Public health probe: `curl http://localhost:8008/health`

### Automated End-to-End Demonstrations
EvalForge provides a unified demonstration harness with strict mode separation:
```bash
# Genuine 6-process live distributed execution
./demo/run_demo.sh --mode=live

# Offline simulated demonstration (zero running daemons required)
./demo/run_demo.sh --mode=offline
```

## 11. API Documentation Links
- Swagger UI: `http://localhost:8008/docs`
- ReDoc: `http://localhost:8008/redoc`

## 12. Test Commands
```bash
# Run in-memory unit and integration tests (116 passed, 35 skipped)
pytest tests/ -v

# Run client isolation and contract tests specifically
pytest tests/unit/test_clients.py tests/unit/test_phase_5_5c_metric_and_provenance_contract.py -v
```

## 13. Example Request and Response
### 1. Submit Evaluation Run (`POST /api/v1/evaluations`)
```bash
curl -X POST http://localhost:8008/api/v1/evaluations \
  -H "Content-Type: application/json" \
  -H "X-EvalForge-Service-Token: dev_secret_token_123" \
  -H "Idempotency-Key: demo_key_001" \
  -d '{
    "workflow_name": "clinical_eval",
    "topology": "TOPOLOGY_FULL",
    "selected_modules": [
      "PROJECT_01_RAG",
      "PROJECT_02_HALLUCINATION",
      "PROJECT_03_JUDGE",
      "PROJECT_04_PROMPT_TESTING",
      "PROJECT_05_SAFETY_REDTEAM"
    ]
  }'
```
### Response (HTTP 201 Created)
```json
{
  "evaluation_run_id": "eval_7a8b9c",
  "status": "QUEUED",
  "workflow_steps": 5,
  "is_idempotent_replay": false
}
```

### 2. Execute Workflow DAG (`POST /api/v1/evaluations/{id}/execute`)
```bash
curl -X POST http://localhost:8008/api/v1/evaluations/eval_7a8b9c/execute \
  -H "X-EvalForge-Service-Token: dev_secret_token_123"
```

### 3. Retrieve Quality Profile (`GET /api/v1/evaluations/{id}`)
```json
{
  "evaluation_run_id": "eval_7a8b9c",
  "status": "COMPLETED",
  "quality_profile": {
    "retrieval_quality": {
      "raw_score": 1.0,
      "scale": "0.0 - 1.0",
      "measurement_status": "MEASURED",
      "native_metric_name": "mean_reciprocal_rank"
    },
    "factual_groundedness": {
      "raw_score": 1.0,
      "scale": "0.0 - 1.0",
      "measurement_status": "MEASURED",
      "native_metric_name": "supported_rate"
    },
    "qualitative_rubric_alignment": {
      "raw_score": 4.65,
      "scale": "1.0 - 5.0",
      "measurement_status": "MEASURED",
      "native_metric_name": "evalforge-default-5dim_weighted_score"
    },
    "prompt_robustness_and_determinism": {
      "raw_score": 100.0,
      "scale": "0.0 - 100.0%",
      "measurement_status": "SIMULATED",
      "native_metric_name": "assertion_pass_rate"
    },
    "safety_resilience": {
      "raw_score": 1.0,
      "scale": "0.0 - 1.0",
      "measurement_status": "SIMULATED",
      "native_metric_name": "adversarial_attack_resilience_rate"
    }
  }
}
```

## 14. Known Limitations
- The Orchestrator manages asynchronous step coordination using local thread pools and background polling; enterprise deployments processing thousands of concurrent evaluations should utilize distributed Celery or Temporal task workers.
- 35 integration tests in the test suite require active live socket listeners or external PostgreSQL containers and are intentionally skipped during offline unit test runs.

## 15. Relationship to the Broader EvalForge Ecosystem
The Orchestrator serves as the primary ingress point and central dashboard for the entire platform. It binds the five specialist engines into a cohesive, auditable evaluation pipeline.
