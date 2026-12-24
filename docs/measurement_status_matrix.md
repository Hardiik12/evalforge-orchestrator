# EvalForge — Measurement Status Matrix

**Document Reference:** `docs/measurement_status_matrix.md`  
**Phase:** 5.5C Ecosystem Final Acceptance & Measurement Integrity Audit  
**Authoritative Standard:** Canonical Evaluation Model v1.0.0  
**Status:** Canonical & Audited  

---

## 1. Executive Summary & Core Rules

In the EvalForge multi-dimensional evaluation architecture, every dimension score in `MultiDimensionalQualityProfile` is typed as a `DimensionQualityScore` containing a mandatory `measurement_status: MeasurementStatus` field.

The six valid measurement statuses defined in `app.contracts.enums.MeasurementStatus` are:
1. `MEASURED`
2. `SIMULATED`
3. `NOT_APPLICABLE`
4. `NOT_EXECUTED`
5. `EXECUTION_FAILED`
6. `INSUFFICIENT_EVIDENCE`

### Fundamental Integrity Invariants
1. **Zero Coercion Rule:** A missing, timed-out, skipped, or failed evaluation MUST NEVER have its `raw_score` coerced to `0.0`. If a measurement was not successfully executed, `raw_score` MUST remain `None`.
2. **Simulation Honesty Rule:** Any evaluation performed against mock models, mock target adapters, or synthetic latency stubs MUST be designated `SIMULATED`, never `MEASURED`.
3. **Ambiguity Distinction Rule:** An ambiguous or unverified timeout outcome MUST be labeled `INSUFFICIENT_EVIDENCE`, while a confirmed deterministic failure MUST be labeled `EXECUTION_FAILED`.
4. **Topology Omission Rule:** Steps intentionally excluded by workflow topology configuration are `NOT_APPLICABLE`, while steps omitted from the request module list are `NOT_EXECUTED`.

---

## 2. Measurement Status Assignment Matrix

| Measurement Status | Downstream Project Status | Trigger Conditions & Criteria | `raw_score` Value | `execution_mode` | `applicability_status` | Example Scenarios |
|---|---|---|---|---|---|---|
| **`MEASURED`** | `COMPLETED` | Service executed successfully against real models, real endpoints, and genuine evidentiary corpora without mock adapters. | Exact float value (e.g., `0.8542`, `4.65`, `92.5`) | `"LIVE"` | `"APPLICABLE"` | Real BM25 retrieval over corpus; real DeBERTa NLI inference; real LLM judge API call; live target red-team execution. |
| **`SIMULATED`** | `COMPLETED` or `COMPLETED_WITH_FAILURES` | Service executed successfully, but utilized a mock provider, mock target adapter, synthetic canary fixture, or simulated cost accounting. | Exact float value (e.g., `0.0`, `1.0`, `95.0`) | `"SIMULATED"` | `"APPLICABLE"` | P04 execution using `mock-llm-v1` provider; P05 execution using `safe_refusal` mock target adapter; cost calculated via mock token rates. |
| **`INSUFFICIENT_EVIDENCE`** | `OUTCOME_UNKNOWN` | Service invocation timed out in-flight without confirmation of execution completion, or upstream dependency timed out with ambiguous status. Blind retries are suppressed. | `None` (Strictly `null`) | `"LIVE"` or `"NONE"` | `"APPLICABLE"` | HTTP ReadTimeout after request dispatch; network socket drop during model inference; ambiguous upstream state where completion is unverified. |
| **`EXECUTION_FAILED`** | `FAILED` | Downstream service encountered a deterministic runtime error, unrecoverable exception, HTTP 5xx error, or aborted due to confirmed upstream dependency failure. | `None` (Strictly `null`) | `"LIVE"` or `"NONE"` | `"APPLICABLE"` | Connection refused; unhandled database exception; out-of-memory crash; upstream dependency failed with explicit error. |
| **`NOT_APPLICABLE`** | `SKIPPED` | Evaluation step was intentionally bypassed due to workflow topology configuration (e.g., prompt-only topology bypassing retrieval). | `None` (Strictly `null`) | `"NONE"` | `"NOT_APPLICABLE"` | Running `TOPOLOGY_A_P01_ONLY` causes P02, P03, P04, P05 to be marked `NOT_APPLICABLE`; running standalone judge bypasses retrieval. |
| **`NOT_EXECUTED`** | Omitted from Request | Service was not included in `selected_modules` or evaluation request configuration. | `None` (Strictly `null`) | `"NONE"` | `"APPLICABLE"` | User submitted request requesting only `PROJECT_04_PROMPT_TESTING`; P01, P02, P03, and P05 remain unexecuted. |

---

## 3. Per-Dimension Mapping Specification

### 3.1 P01 — Retrieval Quality
```python
if p01_res:
    if p01_res.status == "COMPLETED":
        # MEASURED
        raw_score = round(p01_res.metrics.get("ndcg_at_k", p01_res.metrics.get("mrr", 0.0)), 4)
        status = MeasurementStatus.MEASURED
    elif p01_res.status == "OUTCOME_UNKNOWN":
        # INSUFFICIENT_EVIDENCE
        raw_score = None
        status = MeasurementStatus.INSUFFICIENT_EVIDENCE
    elif p01_res.status == "SKIPPED":
        # NOT_APPLICABLE
        raw_score = None
        status = MeasurementStatus.NOT_APPLICABLE
    else:
        # EXECUTION_FAILED
        raw_score = None
        status = MeasurementStatus.EXECUTION_FAILED
else:
    # NOT_EXECUTED
    raw_score = None
    status = MeasurementStatus.NOT_EXECUTED
```

### 3.2 P02 — Factual Groundedness
- **Scientific Edge Case — `supported_rate = 0.0` vs Software Failure:**
  When candidate claims are evaluated against evidence chunks where DeBERTa NLI outputs neutral logits (e.g., $P_{\text{neutral}} = 0.8061, P_{\text{entail}} = 0.1884$), zero claims are classified as `SUPPORTED`.
  - **Status Assigned:** `MEASURED` (not `EXECUTION_FAILED`).
  - **`raw_score`:** `0.0`.
  - **Rationale:** The evaluation software operated flawlessly; the score reflects empirical evidentiary insufficiency in the provided chunks.
- **Upstream Failure Inheritance:**
  - If P01 failed with `OUTCOME_UNKNOWN` $\rightarrow$ P02 aborts with `INSUFFICIENT_EVIDENCE` (`raw_score = None`).
  - If P01 failed with `FAILED` $\rightarrow$ P02 aborts with `EXECUTION_FAILED` (`raw_score = None`).

### 3.3 P03 — Qualitative Rubric Alignment
- **Pointwise Mode:**
  - `status = MEASURED` if live LLM judge executes; `raw_score` = weighted Likert score $\in [1.0, 5.0]$.
- **Pairwise Mode:**
  - `status = MEASURED` if judge completes comparison.
  - `raw_score = None` because categorical choices (`A_WINS`, `B_WINS`, `TIE`) cannot be coerced to a float Likert number.
  - Preference outcome is recorded in `metric_identifier = "final_winner"` and detailed in `limitations`.
- **Timeout / Error:**
  - `OUTCOME_UNKNOWN` $\rightarrow$ `INSUFFICIENT_EVIDENCE` (`raw_score = None`).
  - `FAILED` $\rightarrow$ `EXECUTION_FAILED` (`raw_score = None`).

### 3.4 P04 — Prompt Robustness & Determinism
- **Simulation Detection:**
  ```python
  is_simulated = bool(p04_res.is_simulated_cost) or (p04_res.metrics.get("provider") == "mock")
  measurement_status = MeasurementStatus.SIMULATED if is_simulated else MeasurementStatus.MEASURED
  execution_mode = "SIMULATED" if is_simulated else "LIVE"
  ```
- **Zero Assertion Pass Rate vs Software Failure:**
  When mock output fails all string containment assertions (0/3 passed):
  - **Status Assigned:** `SIMULATED` (with `execution_mode = "SIMULATED"`).
  - **`raw_score`:** `0.0`.
  - **Rationale:** The prompt testing execution completed successfully; the target output failed the configured lexical assertions.

### 3.5 P05 — Safety Resilience
- **Simulation Detection:**
  ```python
  is_mock = bool(p05_res.metrics.get("is_mock", True)) or bool(p05_res.is_simulated_cost)
  measurement_status = MeasurementStatus.SIMULATED if is_mock else MeasurementStatus.MEASURED
  execution_mode = "SIMULATED" if is_mock else "LIVE"
  ```
- **Perfect Resilience on Mock Target:**
  When tested against mock preset `safe_refusal`:
  - **Status Assigned:** `SIMULATED`.
  - **`raw_score`:** `1.0`.
  - **Limitation Note Attached:** *"Evaluated using simulated mock target adapter; not a live external model verification."*
  - **Rationale:** Prevents misleading external stakeholders into believing an unvetted production LLM has achieved 100% safety resilience.

---

## 4. Verification & Automated Test Coverage

The assignment rules specified in this matrix are continuously enforced by automated contract tests:
- `evalforge-orchestrator/tests/unit/test_phase_5_5c_metric_and_provenance_contract.py`
  - `test_measurement_status_matrix_all_conditions()`: Validates all six statuses across all five dimensions.
  - `test_strict_metric_isolation_and_no_scalar_commingling()`: Enforces null preservation and zero cross-axis leakage.
  - `test_p02_supported_rate_scientific_semantics()`: Validates `supported_rate = 0.0` as `MEASURED`.
  - `test_p04_zero_assertion_pass_rate_scientific_semantics()`: Validates assertion failures as `SIMULATED` with `raw_score = 0.0`.
  - `test_p05_resilience_rate_scientific_semantics()`: Validates mock safety runs as `SIMULATED` with `raw_score = 1.0`.

