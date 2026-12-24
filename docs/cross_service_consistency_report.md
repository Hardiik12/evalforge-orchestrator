# EvalForge — Cross-Service Consistency & Distributed Reliability Report

**Document Reference:** `docs/cross_service_consistency_report.md`  
**Phase:** 5.5C Ecosystem Final Acceptance & Measurement Integrity Audit  
**Authoritative Standard:** Canonical Evaluation Model v1.0.0  
**Status:** Canonical & Audited  

---

## 1. Executive Summary

In a distributed evaluation ecosystem comprising six independent services (five evaluation engines plus one orchestrator), reliability depends upon **clean architectural decoupling**. Failures, latency spikes, or crashes in one specialist service must never cascade to corrupt the orchestrator, halt independent evaluations, or taint unrelated dimension scores.

This report evaluates four foundational distributed systems guarantees across EvalForge:
1. **Failure Isolation & Partial Evaluation Integrity**
2. **Dual-State Cooperative Cancellation**
3. **Idempotency & Deduplication**
4. **API, Dashboard & Persistence Consistency**

---

## 2. Failure Isolation & Partial Evaluation Integrity

EvalForge implements strict bulkheading between evaluation engines:
- Each specialist engine runs on an isolated port (`8000` through `8004`) in its own process and virtual environment.
- The Orchestrator interacts exclusively over HTTP using asynchronous timeouts, circuit breakers, and bounded retry handlers.

```mermaid
flowchart TD
    Orch["EvalForge Orchestrator"]
    
    subgraph Services["Independent Engines"]
        P01["P01: RAG (Port 8000)"]
        P02["P02: Hallucination (Port 8001)"]
        P03["P03: Judge (Port 8002)"]
        P04["P04: Prompt (Port 8003)"]
        P05["P05: Safety (Port 8004)<br>[OFFLINE / CRASH]"]
    end
    
    Orch -->|HTTP POST| P01
    P01 -->|ndcg: 1.0 (MEASURED)| Orch
    
    Orch -->|HTTP POST| P02
    P02 -->|supported: 0.0 (MEASURED)| Orch
    
    Orch -->|HTTP POST| P03
    P03 -->|score: 4.65 (MEASURED)| Orch
    
    Orch -->|HTTP POST| P04
    P04 -->|pass_rate: 0.0% (SIMULATED)| Orch
    
    Orch -.->|HTTP POST (Timeout/Refused)| P05
    P05 -.->|Connection Refused| Orch
    
    Orch -->|Aggregate Profile| UER["UnifiedEvaluationResult<br>• P01..P04 scores intact<br>• P05: EXECUTION_FAILED (raw_score=None)<br>• Overall: COMPLETED_WITH_FAILURES"]
```

### 2.1 Empirical Failure Isolation Tests
Automated topology tests confirm this isolation behavior:
- **`test_upstream_failure_skips_p05()`:** When an upstream dependency fails, downstream dependent steps skip cleanly with `EXECUTION_FAILED`, attaching explicit error logs without blocking.
- **`test_p05_creation_timeout_outcome_unknown()`:** When P05 times out, the Orchestrator records `OUTCOME_UNKNOWN` on the step and maps the safety dimension to `INSUFFICIENT_EVIDENCE` (`raw_score = None`). Unrelated dimensions (P01–P04) are preserved with full fidelity.
- **`test_topology_b_p02_failure_preserves_partial_results()`:** Confirms that P01 retrieval scores are preserved even if P02 hallucination detection fails.

---

## 3. Dual-State Cooperative Cancellation

EvalForge employs a **dual-state cooperative cancellation protocol** to prevent orphaned tasks, runaway compute costs, and database state corruption.

### 3.1 State Machine Lifecycle
```
QUEUED ───────────► RUNNING ───────────► COMPLETED
  │                   │                      ▲
  │ (cancel)          │ (cancel)             │
  ▼                   ▼                      │
CANCELLED      CANCELLING ──────────► CANCELLED
```

### 3.2 Cancellation Rules
1. **Queued Cancellation:** A workflow canceled while `QUEUED` transitions immediately to `CANCELLED` without dispatching downstream requests.
2. **In-Flight Cancellation (`CANCELLING` $\rightarrow$ `CANCELLED`):**
   - When an in-flight cancellation request is received (`POST /api/v1/evaluations/{id}/cancel`), the evaluation transitions to `CANCELLING`.
   - The Orchestrator dispatches asynchronous cancellation signals to active downstream services (e.g., `POST /api/v1/safety/runs/{id}/cancel` on P05, `POST /api/v1/executions/{id}/cancel` on P04).
   - Once child cancellations are acknowledged or timed out, the run enters the terminal state `CANCELLED`.
3. **Immutability of Terminal States:**
   - Attempting to cancel a `COMPLETED`, `FAILED`, or `CANCELLED` evaluation is rejected with HTTP `409 CONFLICT`.
   - Automated tests (`test_cannot_cancel_completed_run`, `test_terminal_statuses`) enforce this boundary.

---

## 4. Idempotency & Deduplication

In distributed evaluation systems, duplicate execution requests can cause redundant cloud inference charges and metric collisions.

### 4.1 Idempotency Architecture
- Every evaluation request may carry a client-supplied `idempotency_key` (e.g. `idm_<hash>`).
- If omitted, the Orchestrator computes an SHA-256 fingerprint over the request payload:
  $$\text{idempotency\_key} = \text{SHA256}(\text{workflow\_name} + \text{topology} + \text{selected\_modules} + \dots)$$
- **Cache Hit Behavior:**
  - Submitting an identical request returns the existing evaluation run with HTTP `200 OK` (instead of `201 CREATED`).
  - Downstream services receive the propagated `idempotency_key` and similarly deduplicate their internal runs.
- **Race Condition Protection:**
  - Database unique constraints on `(idempotency_key)` prevent concurrent duplicate runs from being created.
  - Automated tests (`test_service_execution_link_uniqueness_enforced`) verify database-level enforcement.

---

## 5. API, Dashboard & Persistence Consistency

### 5.1 Verification Across Live Endpoints
During the Phase 5.5B.3 five-service live integration verification, all endpoints were queried over real TCP sockets:

1. **`GET /api/v1/evaluations/{id}`:**
   - Returns the complete `UnifiedEvaluationResult`.
   - Correctly includes `quality_profile` with five orthogonal dimensions.
   - Correctly includes `project_execution_links` pointing to native downstream primary keys.
   - Preserves timestamps with ISO 8601 UTC fidelity (`created_at`, `completed_at`).
2. **`GET /api/v1/evaluations/{id}/steps`:**
   - Returns an ordered array of execution steps representing the lifecycle of each participating module.
   - Step statuses (`COMPLETED`, `SKIPPED`, `FAILED`, `CANCELLED`) match individual module execution outcomes.
3. **`GET /api/v1/evaluations` (Dashboard List):**
   - Lists evaluations with pagination, status filters, and summarized metric profiles.
   - Accurately renders `MEASURED` and `SIMULATED` flags without data corruption.

---

## 6. Summary of Reliability Guarantees

| Distributed Guarantee | Implementation Mechanism | Test Verification |
|---|---|---|
| **Bulkheading / Isolation** | Independent processes, asynchronous HTTP client timeouts, isolated DB connections | `test_upstream_failure_skips_p05`, `test_p05_creation_timeout_outcome_unknown` |
| **No Silent Coercion** | Orchestrator Aggregator maps failed/timed-out runs to `None` raw score | `test_aggregator_missing_dimensions_not_zero`, `test_measurement_status_matrix_all_conditions` |
| **Cooperative Cancellation** | Dual-state state machine with child service cancellation dispatches | `test_in_flight_cancellation`, `test_p05_cooperative_cancellation` |
| **Idempotent Replay** | Cryptographic payload fingerprints and database unique constraints | `test_service_execution_link_uniqueness_enforced`, `test_idempotency_and_concurrency` |
| **Audit Linkage** | Native execution ID indexing across all 5 projects | `test_native_execution_id_linkage_in_unified_result` |

