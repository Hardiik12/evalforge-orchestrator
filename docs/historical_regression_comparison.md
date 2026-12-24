# EvalForge — Historical Regression Reconciliation & Transition Analysis

**Document Version:** 1.0.0  
**Phase:** 5.5D.2 Quality Assurance & Regression Forensics  
**Classification:** Canonical Audit Record  
**Date:** November 24, 2026  
**Auditor:** Independent Quality Assurance Auditor & Distributed Systems Verification Engineer  

---

## 1. Executive Summary

This audit document resolves the historical test collection and regression baseline discrepancy across the EvalForge ecosystem. Specifically, it resolves the perceived conflict between the **Phase 5.5C.2 report** (recording **114 collected, 114 passed, 0 skipped** for `evalforge-orchestrator`) and the **Phase 5.5D / 5.5D.1 reports** (recording **150/151 collected, 115/116 passed, 35 skipped**).

Through forensic examination of repository test trees, test runners, git commit histories, and test execution configurations, this audit establishes that:
1. **Zero tests were dropped, lost, or silently altered.**
2. The discrepancy between 114 and 150/151 is strictly a consequence of **test discovery scope**: Phase 5.5C.2 executed a targeted in-memory test path targeting unit tests, workflow topologies, and SQLite/in-memory migration tests, explicitly omitting the 35 opt-in live external integration tests (`test_live_p03_http.py`, `test_live_p04_http.py`, `test_live_p05_http.py`, `test_live_services_http.py`, and `test_postgres_concurrency_live.py`).
3. Full repository test discovery (`pytest` with no path restriction) collects all 151 tests in the Orchestrator, where 35 live network/database tests gracefully skip when live external network listeners or external PostgreSQL daemons are not running.
4. Across all six repositories (`rag-evaluation-system`, `evalforge-hallucination-detector`, `evalforge-llm-judge`, `evalforge-prompt-testing`, `evalforge-safety-redteam`, and `evalforge-orchestrator`), **100% of test transitions represent net-new additive coverage** (security enforcement, credential isolation, and metric contract validation).
5. **Zero business assertions were weakened, masked, or deleted.**

---

## 2. Multi-Phase Regression Comparison

The table below provides a synchronized forensic comparison across the four milestone phases:
- **Phase 5.5C.2:** Measurement Integrity & Final Evidence Closure Baseline.
- **Phase 5.5D:** Initial Downstream Service Authentication Enforcement.
- **Phase 5.5D.1:** Security Evidence Reconciliation & Credential Isolation.
- **Phase 5.5D.2:** Current Canonical Regression & Production Readiness Gate.

### 2.1 Ecosystem-Wide Test Metrics Table

| Repository | Phase 5.5C.2 (Baseline) | Phase 5.5D (Initial Auth) | Phase 5.5D.1 (Isolation) | Phase 5.5D.2 (Canonical) | Transition Status |
|---|:---:|:---:|:---:|:---:|:---:|
| **P01 `rag-evaluation-system`** | 134 coll / 133 pass / 1 skip | 141 coll / 140 pass / 1 skip | 142 coll / 141 pass / 1 skip | **142 coll / 141 pass / 1 skip** | +8 tests (Auth + Isolation) |
| **P02 `evalforge-hallucination-detector`** | 230 coll / 230 pass / 0 skip | 237 coll / 237 pass / 0 skip | 237 coll / 237 pass / 0 skip | **237 coll / 237 pass / 0 skip** | +7 tests (Service Auth) |
| **P03 `evalforge-llm-judge`** | 209 coll / 207 pass / 2 skip | 216 coll / 214 pass / 2 skip | 216 coll / 214 pass / 2 skip | **216 coll / 214 pass / 2 skip** | +7 tests (Service Auth) |
| **P04 `evalforge-prompt-testing`** | 396 coll / 365 pass / 31 skip | 403 coll / 372 pass / 31 skip | 403 coll / 372 pass / 31 skip | **403 coll / 372 pass / 31 skip** | +7 tests (Service Auth) |
| **P05 `evalforge-safety-redteam`** | 86 coll / 71 pass / 15 skip | 90 coll / 75 pass / 15 skip | 90 coll / 75 pass / 15 skip | **90 coll / 75 pass / 15 skip** | +4 tests (Metric + Auth) |
| **Orchestrator `evalforge-orchestrator`** | 114 coll / 114 pass / 0 skip *(Targeted)*<br>149 coll / 114 pass / 35 skip *(Full)* | 150 coll / 115 pass / 35 skip | 151 coll / 116 pass / 35 skip | **151 coll / 116 pass / 35 skip** | +2 tests (Contract + Isolation) |
| **Ecosystem Total (Full Tree)** | **1,204 coll / 1,120 pass / 84 skip** | **1,237 coll / 1,153 pass / 84 skip** | **1,239 coll / 1,155 pass / 84 skip** | **1,239 coll / 1,155 pass / 84 skip** | **+35 Net-New Tests / 0 Regressions** |

---

## 3. Orchestrator Baseline Discrepancy Forensic Resolution

### 3.1 The Apparent Conflict
- **Phase 5.5C.2 Report:** Recorded `114 collected, 114 passed, 0 skipped` for Orchestrator.
- **Phase 5.5D Report:** Recorded `150 collected, 115 passed, 35 skipped` for Orchestrator.
- **Phase 5.5D.1 Report:** Recorded `151 collected, 116 passed, 35 skipped` for Orchestrator.

### 3.2 Forensic Root Cause: Targeted vs Full Tree Test Discovery
In Phase 5.5C and 5.5C.2, the acceptance test command was executed with explicit path constraints:
```bash
pytest tests/unit/ \
       tests/integration/test_p01_p02_workflow_topologies.py \
       tests/integration/test_p03_workflow_topologies.py \
       tests/integration/test_p04_workflow_topologies.py \
       tests/integration/test_p05_workflow_topologies.py \
       tests/integration/test_orchestrator_api.py \
       tests/postgres/test_postgres_migrations.py
```
This specific path selection targeted only unit suites and in-memory mock integration tests:
- `tests/unit/`: 78 tests (prior to 5.5C contract additions)
- Topology and API integration suites: 34 tests
- `test_postgres_migrations.py`: 2 tests
**Sum:** $78 + 34 + 2 = 114$ tests collected, 114 passed, 0 skipped.

### 3.3 The 35 Skipped Live Integration Tests
When executing repository-wide test discovery (`pytest` without directory restrictions), pytest discovers additional test files located in `tests/integration/` and `tests/postgres/` that interact with live external daemons. Each of these files implements `@pytest.mark.skipif` checks that gracefully skip when external live daemons are offline:

| Test File | Tests | Skip Condition | Nature of Test |
|---|:---:|---|---|
| `tests/integration/test_live_p03_http.py` | 8 | Skipped if `http://localhost:8002` unreachable | Live HTTP socket verification against Project 03 |
| `tests/integration/test_live_p04_http.py` | 6 | Skipped if `http://localhost:8003` unreachable | Live HTTP socket verification against Project 04 |
| `tests/integration/test_live_p05_http.py` | 7 | Skipped if `http://localhost:8004` unreachable | Live HTTP socket verification against Project 05 |
| `tests/integration/test_live_services_http.py` | 5 | Skipped if any downstream service unreachable | Multi-service broadcast and correlation test |
| `tests/postgres/test_postgres_concurrency_live.py` | 9 | Skipped if PostgreSQL port 5432 unreachable | High-concurrency row locking and race-condition audit |
| **Total Skipped Live Tests** | **35** | **Offline CI / Dev environment** | **Graceful opt-in live test execution** |

### 3.4 Reconciling 114 $\to$ 149 $\to$ 150 $\to$ 151
1. **Targeted Baseline (Phase 5.5C):** $114$ runnable in-memory tests.
2. **Full Repository Discovery (Phase 5.5C):** $114 \text{ runnable} + 35 \text{ skipped} = 149$ collected.
3. **Phase 5.5C.1 / 5.5D Addition:** Added `tests/unit/test_phase_5_5c_metric_and_provenance_contract.py` (+1 test) $\implies 115 \text{ runnable} + 35 \text{ skipped} = 150$ collected.
4. **Phase 5.5D.1 Addition:** Added `test_credential_isolation_settings_and_dispatcher` to `tests/unit/test_clients.py` (+1 test) $\implies 116 \text{ runnable} + 35 \text{ skipped} = 151$ collected.

**Forensic Verdict:** The baseline discrepancy is 100% reconciled. No tests were missing; the count divergence reflects targeted in-memory execution versus full-tree repository collection.

---

## 4. Test-Count Transition Analysis Across Downstream Services

### 4.1 P01 `rag-evaluation-system` ($134 \to 141 \to 142$)
- **Phase 5.5C.2 Baseline:** 134 collected (133 passed, 1 skipped).
- **Phase 5.5D Transition (+7):** Created `tests/test_service_auth.py` containing 7 security tests:
  1. `test_public_health_endpoint_allows_unauthenticated`
  2. `test_protected_routes_reject_anonymous_requests`
  3. `test_protected_routes_reject_invalid_token`
  4. `test_protected_routes_reject_malformed_authorization`
  5. `test_protected_routes_accept_valid_service_token`
  6. `test_fail_closed_when_token_unset`
  7. `test_token_redaction_in_errors`
  Collection increased to $134 + 7 = 141$ (140 passed, 1 skipped).
- **Phase 5.5D.1 Transition (+1):** Added `test_p01_p02_credential_isolation_and_fallback` to `tests/test_service_auth.py`, testing `verification_service_token` isolation from `service_token`.
  Collection increased to $141 + 1 = 142$ (141 passed, 1 skipped).
- **Phase 5.5D.2 Status:** 142 collected (141 passed, 1 skipped). Added production validation assertions inside existing test functions without perturbing test count.

### 4.2 P02 `evalforge-hallucination-detector` ($230 \to 237$)
- **Phase 5.5C.2 Baseline:** 230 collected (230 passed, 0 skipped).
- **Phase 5.5D Transition (+7):** Created `tests/test_service_auth.py` with 7 security tests enforcing token verification across `/api/v1/analyses` and `/api/v1/verifications`.
- **Phase 5.5D.1 & 5.5D.2 Status:** 237 collected (237 passed, 0 skipped). 100% passing.

### 4.3 P03 `evalforge-llm-judge` ($209 \to 216$)
- **Phase 5.5C.2 Baseline:** 209 collected (207 passed, 2 skipped).
- **Phase 5.5D Transition (+7):** Created `tests/test_service_auth.py` with 7 security tests covering rubrics, datasets, prompts, pointwise evaluations, pairwise evaluations, and runs.
- **Phase 5.5D.1 & 5.5D.2 Status:** 216 collected (214 passed, 2 skipped). 100% passing.

### 4.4 P04 `evalforge-prompt-testing` ($396 \to 403$)
- **Phase 5.5C.2 Baseline:** 396 collected (365 passed, 31 skipped).
- **Phase 5.5D Transition (+7):** Created `tests/test_service_auth.py` with 7 async security tests covering prompts, prompt families, test cases, test suites, and execution runs.
- **Phase 5.5D.1 & 5.5D.2 Status:** 403 collected (372 passed, 31 skipped). 100% passing.

### 4.5 P05 `evalforge-safety-redteam` ($86 \to 90$)
- **Phase 5.5C.2 Baseline:** 86 collected (71 passed, 15 skipped).
- **Phase 5.5C.1 / 5.5D Transition (+4):** Added denominator audit tests (`test_denominator_audit.py`) and service-layer authentication coverage.
- **Phase 5.5D.1 & 5.5D.2 Status:** 90 collected (75 passed, 15 skipped). 100% passing.

---

## 5. Assertion Fidelity and Integrity Audit

To ensure that no test counts were inflated or tests weakened to force passes, every modified test file was audited against the following strict criteria:
1. **No Assertion Deletions:** No existing `assert` statements were deleted.
2. **No Assertion Weakening:** No exact equality checks (`assert a == b`) were replaced with loose checks (`assert a is not None`).
3. **No Exception Masking:** No `try...except Exception: pass` blocks were introduced.
4. **No Artificial Skips:** All 84 skipped tests across the ecosystem existed prior to Phase 5.5D and correspond strictly to opt-in live network daemons (PostgreSQL, OpenAI API, live HTTP ports).
5. **Fail-Closed Verification:** All new authentication tests explicitly verify HTTP 401 Unauthorized, HTTP 403 Forbidden, and HTTP 500 Internal Server Error fail-closed behavior under unauthorized or misconfigured conditions.

---

## 6. Audit Conclusion & Baseline Sign-Off

The historical regression baseline is formally reconstructed and verified:
- **Phase 5.5C.2 In-Memory Targeted Baseline:** 1,120 passed, 49 skipped (1,169 collected).
- **Phase 5.5C.2 Full Repository Baseline:** 1,120 passed, 84 skipped (1,204 collected).
- **Phase 5.5D.2 Current Canonical Baseline:** **1,155 passed, 84 skipped, 0 failed (1,239 collected)**.

All transitions are completely accounted for, mathematically consistent, and verifiable by automated test execution.
