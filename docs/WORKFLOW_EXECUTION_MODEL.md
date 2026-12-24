# Workflow Execution Model — EvalForge Orchestrator (P06)

**Version:** `1.0.0`

## 1. Evaluation Run State Machine

Enforced by `app/services/orchestration/state_machine.py` (`validate_run_transition`). Self-transitions are permitted; transitions outside the table raise `InvalidStateTransitionError` (mapped to `HTTP 409 Conflict` by API routes).

```text
  QUEUED ------> RUNNING ------> AGGREGATING ------> COMPLETED [terminal]
    |               |                 |
    |               |                 +------------> COMPLETED_WITH_FAILURES [terminal]
    |               |                 +------------> FAILED [terminal]
    |               |                 +------------> CANCELLED [terminal]
    |               +------------------------------> COMPLETED_WITH_FAILURES [terminal]
    |               +------------------------------> FAILED [terminal]
    |               +------------------------------> CANCELLED [terminal]
    |               +------------------------------> TIMED_OUT [terminal]
    +----------------------------------------------> CANCELLED [terminal]
    +----------------------------------------------> FAILED [terminal]
```

Terminal states (`is_terminal_status`): `COMPLETED`, `COMPLETED_WITH_FAILURES`, `FAILED`, `CANCELLED`, `TIMED_OUT`. On PostgreSQL, migration `003_pg_immutability_triggers` blocks status updates leaving terminal states and deletes on `COMPLETED`/`COMPLETED_WITH_FAILURES` rows.

## 2. Step Statuses & Dispatch Outcome Statuses

- **`StepStatus`:** `PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `SKIPPED`, `CANCELLED`, `OUTCOME_UNKNOWN`.
- **`DispatchOutcomeStatus`:** `NOT_DISPATCHED`, `DISPATCHED`, `ACKNOWLEDGED`, `SUCCEEDED`, `FAILED`, `OUTCOME_UNKNOWN`, `CANCELLED`.

## 3. Run Creation & Idempotency

`OrchestrationService.create_evaluation_run`:
1. Computes a deterministic SHA-256 `request_fingerprint` over the JSON request payload excluding `evaluation_run_id` and `idempotency_key`.
2. If `Idempotency-Key` header or `request.idempotency_key` is supplied:
   - Existing key + matching fingerprint → returns existing run (`HTTP 200`, `is_idempotent_replay: true`).
   - Existing key + different fingerprint → raises `IdempotencyConflictError` (`HTTP 409`, `IDEMPOTENCY_PAYLOAD_CONFLICT`).
3. If no idempotency key is supplied, deduplicates by `request_fingerprint`.
4. Atomically inserts `EvaluationRun` (`QUEUED`), optional `IdempotencyRecord`, one `WorkflowStep` (`PENDING`) per module in `selected_modules`, one `DispatchRecord` (`NOT_DISPATCHED`) per module, and a `RUN_CREATED` `EvaluationEvent`.
5. Handles concurrent `IntegrityError` races by rolling back and re-querying `IdempotencyRecord`.

## 4. Execution Semantics (Actual Behavior)

`POST /api/v1/evaluations/{id}/execute` invokes `OrchestrationService.execute_workflow(run_id)`:
- Transitions the run to `RUNNING` and commits.
- **Executes steps inline and sequentially** in `run.workflow_steps` insertion order inside the HTTP request coroutine (there is **no parallel fan-out** and **no external task queue/worker**).
- Before each step, re-reads `EvaluationRun.status` to check for cooperative cancellation (`CANCELLED`); if cancelled, breaks out of the loop (note: still transitions to `AGGREGATING` / terminal completion afterward in the current implementation — see Gaps below).
- Passes `upstream_results` to `StepDispatcher.dispatch_step`. When upstream dependencies fail or return `OUTCOME_UNKNOWN`, downstream steps (`P02`, `P03`, `P04`, `P05`) transition to `SKIPPED` with an explicit error note referencing the upstream status.
- Records `EvidenceArtifactModel` rows (currently with random `uuid4().hex` `content_hash` and `mem://` `storage_reference` placeholders).
- Computes `MultiDimensionalQualityProfile` via `ResultAggregator`:
  - Only appends the P05 simulated-mode limitation when `project_results["project_05_safety_redteam"].is_simulated_cost` is `True` (fixed from unconditional static message).
  - Withholds `supported_rate` (P02) and `attack_resilience_rate` (P05) as `INSUFFICIENT_EVIDENCE` / `raw_score: null` if missing (fixed from silent `1.0` default).
- Marks overall run `COMPLETED_WITH_FAILURES` if any step ended in `FAILED` or `OUTCOME_UNKNOWN`; otherwise `COMPLETED`.

## 5. Failure, Retry, Timeout & Cancellation Handling

- **Retries (`BaseServiceClient`):** Only performed when `is_retryable=True` (`GET` checks, stateless P02 verification, snapshot verification, cancels, P05 direct probe). Retries up to `max_retries=2` with jittered exponential backoff on HTTP `5xx`, `httpx.ConnectError`, and `httpx.ConnectTimeout`.
- **Non-retryable errors:** HTTP `401`/`403` (`ServiceAuthenticationError`) and HTTP `4xx` (`ServiceResponseError`) never retry.
- **Ambiguous timeouts (`ReadTimeout`):** Non-idempotent creation POSTs (`P01`, `P03`, `P04`, `P05`) set `is_retryable=False`. A `ReadTimeout` raises `ServiceTimeoutError` with `details["ambiguous_outcome"] = True`, marking the step and dispatch record `OUTCOME_UNKNOWN` and recording `DISPATCH_OUTCOME_UNKNOWN`. Blind re-dispatch is suppressed to prevent duplicate execution or double-billing.
- **No circuit breaker:** Repeated failures to an unhealthy downstream service are not short-circuited across runs.
- **Cooperative cancellation (`POST /{id}/cancel`):** Marks pending/running steps `CANCELLED`, updates the run to `CANCELLED`, emits `RUN_CANCELLED`, and rejects already-terminal runs with `HTTP 409`. Does not issue downstream HTTP cancel calls to in-flight P01–P05 executions.

## 6. Known Execution & Durability Gaps

1. **Unused durable queue & status mismatch:** `DispatchRepository.claim_next_dispatch` implements PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` leasing, **but** queries `dispatch_status == "PENDING"` while `OrchestrationService.create_evaluation_run` inserts `"NOT_DISPATCHED"`. No background worker process exists to invoke `claim_next_dispatch` or `recover_stale_leases`.
2. **Process-crash recovery absent:** Because `execute_workflow` runs inline inside the HTTP request, a worker restart mid-run leaves the run in `RUNNING` with no automatic reconciliation loop.
3. **In-flight cancel race:** If `cancel_run` runs while `execute_workflow` is between steps, `execute_workflow` breaks out of the loop and subsequently calls `update_status(..., AGGREGATING)` and `COMPLETED`/`COMPLETED_WITH_FAILURES` — on SQLite (no triggers) this can overwrite `CANCELLED`, while on PostgreSQL trigger `trg_prevent_terminal_run_update` raises an exception.
4. **Historical `GET /summary` metric loss:** Per-step `metrics` dicts are not stored in the database, so `GET /api/v1/evaluations/{id}/summary` reconstructs empty `metrics={}` and returns `INSUFFICIENT_EVIDENCE` / `raw_score: null` (verified via smoke test on 2026-12-25).
5. **No downstream cancellation propagation:** Cancelling a P06 run does not invoke `cancel` on P03/P04/P05.
6. **Workflow timeout unused:** `EvaluationRequest.timeout_seconds` is validated and stored in `configuration`, but `execute_workflow` does not enforce a global run deadline (`TIMED_OUT` is never automatically assigned).
