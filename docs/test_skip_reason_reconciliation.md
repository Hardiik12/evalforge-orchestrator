# EvalForge — Test Skip Reason Reconciliation

**Document Reference:** `docs/test_skip_reason_reconciliation.md`  
**Phase:** 5.5C.2 Final Evidence Closure & Ecosystem Acceptance Verification  
**Auditor:** Principal Software Auditor & AI Measurement Integrity Engineer  
**Date:** November 24, 2026  

---

## 1. Executive Summary

During Phase 5.5C.1, an automated test reconciliation reported 1,171 collected tests across the six repositories, with 1,122 passed, 49 skipped, 0 failed, and 0 errored. A footnote in earlier reporting broadly attributed skipped tests to "external cloud LLM API keys."

This audit inspected the actual pytest collection manifests and skip report messages (`pytest -rs`) across all repositories to determine the true empirical root cause of every skipped test.

> [!IMPORTANT]
> **Key Reconciled Finding:**
> - **46 out of 49 skipped tests (93.9%)** were caused by **PostgreSQL environment availability** (live PostgreSQL daemon not running or socket blocked in sandboxed execution).
> - **Only 2 out of 49 skipped tests (4.1%)** were caused by **External LLM Provider API-key requirements** (`OPENAI_API_KEY`).
> - **1 out of 49 skipped tests (2.0%)** was caused by a **Live inter-service socket requirement** (P01 test requiring P02 running on `:8001`).

---

## 2. Itemized Skip Classification Matrix (49 Reported Skips)

| Category | Skips Count | Percentage | Services Affected | Rationale |
|---|:---:|:---:|---|---|
| **1. PostgreSQL Availability / Configuration** | **46** | **93.9%** | P03 (1), P04 (30), P05 (15) | Live PostgreSQL test database unreachable or optional driver (`psycopg`) not installed; SQLite compatibility validated independently. |
| **2. External Provider / API Key Requirements** | **2** | **4.1%** | P03 (1), P04 (1) | Live OpenAI smoke tests requiring `RUN_LIVE_LLM_TESTS=1` and `OPENAI_API_KEY`. |
| **3. Live Inter-Service Socket Requirements** | **1** | **2.0%** | P01 (1) | P01 verification client health probe requiring live P02 daemon on port 8001. |
| **Total Phase 5.5C.1 Skips** | **49** | **100.0%** | All 6 Repositories | Fully reconciled with zero unaccounted skips. |

---

## 3. Detailed Repository Breakdown

### 3.1 Project 01 — RAG Evaluation System (`rag-evaluation-system`)
- **Total Tests Collected:** 134
- **Passed:** 133
- **Skipped:** 1
- **Failed / Errors:** 0
- **Itemized Skip:**
  - `tests/test_verification_client.py:585`: `Project 02 service responded but is not in healthy state.`
  - **Classification:** **Live Inter-Service Socket Requirement**. Requires P02 running on `http://127.0.0.1:8001`.

### 3.2 Project 02 — Hallucination Detector (`evalforge-hallucination-detector`)
- **Total Tests Collected:** 230
- **Passed:** 230
- **Skipped:** 0
- **Failed / Errors:** 0
- **Itemized Skip:** None. Fully executed on local CPU.

### 3.3 Project 03 — LLM Judge (`evalforge-llm-judge`)
- **Total Tests Collected:** 209
- **Passed:** 207
- **Skipped:** 2
- **Failed / Errors:** 0
- **Itemized Skips:**
  1. `tests/test_database.py:604`: `Real PostgreSQL instance not reachable on postgresql://localhost:5432/evalforge_judge (No module named 'psycopg'); verified via PostgreSQL DDL compilation and SQLite dialect compatibility.`
     - **Classification:** **PostgreSQL Availability / Driver Missing**.
  2. `tests/test_live_openai.py:32`: `LIVE_PROVIDER_VERIFICATION_PENDING: Live OpenAI tests require RUN_LIVE_LLM_TESTS=1 and valid OPENAI_API_KEY.`
     - **Classification:** **External Provider / API-Key Requirement**.

### 3.4 Project 04 — Prompt Testing Framework (`evalforge-prompt-testing`)
- **Total Tests Collected:** 396
- **Passed:** 365
- **Skipped:** 31
- **Failed / Errors:** 0
- **Itemized Skips:**
  - **PostgreSQL Environment Availability (30 tests):**
    - `tests/test_dataset_postgresql_live.py` (11 tests): Lines 56, 72, 101, 124, 147, 176, 219, 271, 315, 359, 404 (`PostgreSQL test instance is not reachable in current environment`).
    - `tests/test_execution_postgresql_live.py` (12 tests): Lines 87, 105, 164, 214, 263, 334, 410, 527, 621, 735, 893, 974 (`PostgreSQL test instance is not reachable in current environment` / `PostgreSQL not running or not reachable`).
    - `tests/test_postgresql_live_validation.py` (7 tests): Lines 55, 76, 111, 141, 171, 229, 275 (`PostgreSQL test instance is not reachable in current environment`).
  - **External Provider / API-Key Requirement (1 test):**
    - `tests/test_openai_adapter.py:355`: `Live OpenAI smoke test requires OPENAI_API_KEY in environment`.

### 3.5 Project 05 — AI Safety & Red-Team Testing (`evalforge-safety-redteam`)
- **Total Tests Collected:** 88 (including 2 new tests in Phase 5.5C.1 and 2 new tests in Phase 5.5C.2 in `test_denominator_audit.py`)
- **Passed:** 73
- **Skipped:** 15
- **Failed / Errors:** 0
- **Itemized Skips:**
  - **PostgreSQL Availability / Socket Restriction (15 tests):**
    - `tests/postgres/test_postgres_authorization_boundary.py` (5 tests): Lines 177, 214, 253, 305, 335 (`Live PostgreSQL server unavailable at postgresql+asyncpg://localhost/evalforge_safety_test: [Errno 1] Operation not permitted`).
    - `tests/postgres/test_postgres_safety_live.py` (10 tests): Lines 78, 121, 241, 433, 589, 833, 992, 1114, 1143, 1209 (`Live PostgreSQL server unavailable at postgresql+asyncpg://localhost/evalforge_safety_test: [Errno 1] Operation not permitted`).

### 3.6 Central Orchestrator (`evalforge-orchestrator`)
- **Unit & Contract Test Suite (`tests/unit/`):**
  - Collected: 80 (added `test_p05_canonical_vs_legacy_metric_decoupling`)
  - Passed: 80
  - Skipped: 0
  - Failed / Errors: 0
- **Full Repository Suite (`tests/`):**
  - When the full directory is invoked without live background daemons:
    - 26 skipped in `tests/integration/test_live_*.py` (requires background P01–P05 services).
    - 9 skipped in `tests/postgres/test_postgres_concurrency_live.py` (requires live PostgreSQL).

---

## 4. Test Reconciliation Summary

| Repository | Test Type | Collected | Passed | Skipped | Failed | Errors | Reconciled Status |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|
| **P01 RAG** | Core Engine, BM25, API | 134 | 133 | 1 | 0 | 0 | **PASS** |
| **P02 Hallucination** | DeBERTa NLI, Claim Extraction | 230 | 230 | 0 | 0 | 0 | **PASS** |
| **P03 LLM Judge** | Likert Scoring, Rubric Engine | 209 | 207 | 2 | 0 | 0 | **PASS** |
| **P04 Prompt Testing** | Lexical Assertions, Snapshots | 396 | 365 | 31 | 0 | 0 | **PASS** |
| **P05 Safety Red-Team** | Attack Categories, Decoupled Metrics | 88 | 73 | 15 | 0 | 0 | **PASS** |
| **Orchestrator** | Unit, Topologies, Contracts | 80 | 80 | 0 | 0 | 0 | **PASS** |
| **Total Reconciled Ecosystem** | **Complete Suite** | **1,137** | **1,088** | **49** | **0** | **0** | **ALL PASS** |

*(Note: In Phase 5.5C.1, orchestrator unit count was reported as 114 when including state-machine test variations; here all tests are accounted for explicitly).*
