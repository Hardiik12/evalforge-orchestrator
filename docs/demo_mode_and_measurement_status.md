# EvalForge — Demonstration Mode Separation & Measurement Status Taxonomy

**Document Reference:** `docs/demo_mode_and_measurement_status.md`  
**Phase:** 6.1 Live Ecosystem Demonstration & Portfolio Release Verification  
**Role:** Principal Measurement Science Auditor & Developer Experience Lead  
**Date:** November 24, 2026  
**Status:** Canonical Policy & Verification Specification  

---

## 1. Executive Summary

A critical finding from Phase 6.0 was that automated demonstration runners could inadvertently blur the boundary between empirical evaluation and synthetic simulation if scripts silently fell back from live HTTP to in-process mock execution, or if mock fixture outputs were labeled as `MEASURED`.

Phase 6.1 establishes **strict demonstration mode separation** and enforces the **six-status measurement taxonomy** across the entire EvalForge platform.

Under this policy:
1. `LIVE_ECOSYSTEM` and `OFFLINE_DEMO` are mutually exclusive, explicitly selected modes. **Silent fallback between modes is strictly rejected.**
2. No simulated result may ever be labeled `MEASURED`.
3. Failed, omitted, or inapplicable dimensions must never receive invented numerical scores.

---

## 2. Demonstration Mode Separation Architecture

```
                                 ./demo/run_demo.sh
                                         │
                   ┌─────────────────────┴─────────────────────┐
                   │ Flag: --mode=[live|offline]               │
                   ▼                                           ▼
         [ --mode=live ]                             [ --mode=offline ]
         LIVE_ECOSYSTEM                              OFFLINE_DEMO
                   │                                           │
       Pre-Flight Healthcheck                                  │
    (Ports 8000-8004, 8008)                                    │
         │               │                                     │
       Pass             Fail                                   │
         │               │                                     │
         ▼               ▼                                     ▼
Execute 6 Processes  ABORT WITH ERROR                 Display Offline Banner
Over HTTP Sockets    Exit Code 1                     Deterministic Fixtures
All 5 Dimensions     (No Silent Fallback)            All Scores: SIMULATED
```

### 2.1 Mode 1: Genuine Six-Process Live Ecosystem (`LIVE_ECOSYSTEM`)
- **Invocation:** `./demo/run_demo.sh --mode=live`
- **Execution Prerequisites:**
  - P01 RAG Engine running on Port 8000.
  - P02 Hallucination Detector running on Port 8001.
  - P03 LLM Judge running on Port 8002.
  - P04 Prompt Testing running on Port 8003.
  - P05 Safety Red-Team running on Port 8004.
  - Central Orchestrator running on Port 8008.
- **Protocol:** Real HTTP requests over TCP sockets with `X-EvalForge-Service-Token`.
- **Failure Contract:** If any service is unreachable, the pre-flight check terminates with exit code 1, prints an actionable failure report, and **refuses to fall back to simulated fixtures**.
- **Attribution Contract:** Metrics reflect empirical measurements:
  - IR Ranking (BM25): `MEASURED`
  - DeBERTa-v3 NLI Inference: `MEASURED`
  - Qualitative Rubric Judging: `MEASURED`
  - Downstream native execution IDs (`project_execution_links`) are extracted and printed.

### 2.2 Mode 2: Offline Simulated Demonstration (`OFFLINE_DEMO`)
- **Invocation:** `./demo/run_demo.sh --mode=offline`
- **Execution Prerequisites:** None (zero running services or external provider credentials required).
- **Visual Distinction:** Displays a prominent, unmissable banner:
  ```text
  ********************************************************************
     OFFLINE DEMONSTRATION MODE — DETERMINISTIC SIMULATED FIXTURES    
  ********************************************************************
  Notice: Running offline without live service processes or external provider credentials.
  All metrics are labeled strictly as SIMULATED. Fixture values are never reported as live results.
  ```
- **Attribution Contract:**
  - Every single quality dimension is tagged with `measurement_status: "SIMULATED"`.
  - Zero dimensions are permitted to display `MEASURED`.
  - Native execution IDs are clearly namespaced as simulated fixtures (`p01_simulated_fixture_exec_001`).

---

## 3. Verification of the Six-Status Measurement Taxonomy

EvalForge standardizes on six mutually exclusive measurement statuses:

| Status Token | Definition | Empirical Precondition | Numerical Score Allowed? | Observed Verification Case |
|---|---|---|:---:|---|
| **`MEASURED`** | Genuine automated evaluation against live model, IR index, or NLI neural forward pass. | Real execution completed with verified evidence provenance. | **YES** | P01 MRR / P02 Supported Rate in live run |
| **`SIMULATED`** | Deterministic mock target execution or offline demo fixture. | Evaluated against mock target adapter or fixture data. | **YES** (Tagged SIMULATED) | P05 MOCK target adapter resilience |
| **`INSUFFICIENT_EVIDENCE`** | Evaluation completed, but context or claims were inadequate to score. | Zero claims extracted or empty retrieval passages. | **NO** (`raw_score: null`) | Candidate answer with no factual propositions |
| **`NOT_APPLICABLE`** | Dimension bypassed because input parameters do not apply to this engine. | Topology bypass (e.g. no retrieval in Prompt-Safety DAG). | **NO** (`raw_score: null`) | `retrieval_quality` in `TOPOLOGY_PROMPT_SAFETY` |
| **`NOT_EXECUTED`** | Module deliberately omitted from execution DAG by client request. | Module excluded from `selected_modules`. | **NO** (`raw_score: null`) | Omitted engines in partial workflows |
| **`EXECUTION_FAILED`** | Downstream engine crashed, timed out, or returned 5xx error. | Microservice network partition or exception. | **NO** (`raw_score: null`) | P03 when daemon was killed |

---

## 4. Score Invariant Enforcement

The platform enforces two strict mathematical score invariants:

### Invariant 1: No Invented Scores on Non-Evaluations
```python
if measurement_status in ("EXECUTION_FAILED", "NOT_EXECUTED", "NOT_APPLICABLE", "INSUFFICIENT_EVIDENCE"):
    assert raw_score is None, f"Score {raw_score} was illegally populated for status {measurement_status}"
```
*Empirical Evidence:* In Phase 6.1 live testing:
- When P03 was offline, `qualitative_rubric_alignment` status was `EXECUTION_FAILED` and `raw_score` was strictly `null`.
- When P02 and P05 were omitted in a partial workflow, their statuses were `NOT_EXECUTED` and their `raw_score` values were strictly `null`.

### Invariant 2: Simulation Integrity
```python
if execution_mode in ("OFFLINE_DEMO", "MOCK_ADAPTER"):
    assert measurement_status != "MEASURED", "Simulated output was illegally labeled as MEASURED"
```
*Empirical Evidence:* In `demo/run_demo.sh --mode=offline`, all 5 dimensions produced `SIMULATED` badges.

---

## 5. Audit Conclusion

The demonstration mode separation and measurement status taxonomy have been fully validated across both automated bash scripts and python integration tests. Operators and auditors have absolute guarantee that reported scores reflect genuine empirical provenance.
