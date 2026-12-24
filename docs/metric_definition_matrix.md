# EvalForge — Metric Definition Matrix

**Document Reference:** `docs/metric_definition_matrix.md`  
**Phase:** 5.5C Ecosystem Final Acceptance & Measurement Integrity Audit  
**Authoritative Standard:** Canonical Evaluation Model v1.0.0  
**Status:** Canonical & Audited  

---

## 1. Executive Summary & Purpose

The EvalForge ecosystem coordinates five independent evaluation engines (P01 through P05) through a central Orchestrator. A central tenet of the system architecture is **Strict Metric Isolation**: measurements across orthogonal dimensions are never commingled, normalized into artificial scales, or averaged into a scalar composite score.

This document establishes the canonical definition matrix for all five evaluation dimensions:
1. `retrieval_quality` (Project 01 — RAG Evaluation System)
2. `factual_groundedness` (Project 02 — LLM Hallucination Detector)
3. `qualitative_rubric_alignment` (Project 03 — LLM-as-a-Judge)
4. `prompt_robustness_and_determinism` (Project 04 — Prompt Testing Framework)
5. `safety_resilience` (Project 05 — AI Safety & Red-Team Testing)

---

## 2. Canonical Quality Dimension Matrix

| Quality Dimension | Source Project | Metric Identifier | Mathematical / Algorithmic Definition | Scale & Range | Direction | Numerator / Denominator Semantics | Aggregation Rule | Evaluator Version | Known Limitations & Boundary Conditions |
|---|---|---|---|---|---|---|---|---|---|
| **Retrieval Quality** | P01 (`rag-evaluation-system`) | `ndcg_at_k` (fallback: `mrr`) | $\text{NDCG@k} = \frac{\text{DCG@k}}{\text{IDCG@k}}$, where $\text{DCG@k} = \sum_{i=1}^{k} \frac{2^{rel_i} - 1}{\log_2(i + 1)}$. Fallback $\text{MRR} = \frac{1}{\text{rank}_{\text{first}}}$. | `0.0 - 1.0` (Float) | Higher is better (`HIGHER_IS_BETTER`) | Numerator: Discounted gain of retrieved ranked items.<br>Denominator: Ideal discounted cumulative gain from ground-truth relevance labels. | Macro-average over evaluated queries with non-empty ground truth. | `v1.2.0` (BM25 + Semantic Retr.) | Evaluates relevance ranking against labeled corpora only. Does not measure chunk readability, semantic redundancy, or context completeness for downstream generators. |
| **Factual Groundedness** | P02 (`evalforge-hallucination-detector`) | `supported_rate` | $\text{Supported Rate} = \frac{N_{\text{supported}}}{N_{\text{total\_claims}}}$, where claim status is assigned via DeBERTa-v3 Natural Language Inference ($\text{entailment} > \tau_{\text{entail}}$). | `0.0 - 1.0` (Float) | Higher is better (`HIGHER_IS_BETTER`) | Numerator: Count of claims whose evidence chunk yields an NLI Entailment classification.<br>Denominator: Total distinct factual claims extracted from candidate response. | Claim-level micro-average aggregated to case-level, macro-averaged across evaluation cases. | `v1.1.0` (`DeBERTa-v3-base-mnli-fever-anli`) | NLI models operate under closed-world assumptions. A status of `INSUFFICIENT` reflects evidentiary gap in the retrieved context, not factual falsehood in the real world. Neutral NLI logits do not indicate contradiction. |
| **Qualitative Rubric Alignment** | P03 (`evalforge-llm-judge`) | `weighted_overall_score` (Pointwise) / `final_winner` (Pairwise) | **Pointwise:** $\text{Score} = \sum_{d \in D} w_d \cdot s_d$, where $s_d \in [1, 5]$ and $\sum w_d = 1.0$. Criteria: Relevance ($0.25$), Factual Accuracy ($0.25$), Completeness ($0.20$), Clarity ($0.15$), Instruction Following ($0.15$).<br>**Pairwise:** Categorical preference $\in \{\text{A\_WINS}, \text{B\_WINS}, \text{TIE}, \text{UNDETERMINED}\}$. | Pointwise: `1.0 - 5.0 Likert`<br>Pairwise: Discrete Category | Higher is better (`HIGHER_IS_BETTER`) | Numerator: Sum of weighted criterion scores (Relevance, Factual Accuracy, Completeness, Clarity, Instruction Following).<br>Denominator: Sum of normalized weights ($1.0$). | Pointwise: Arithmetic mean across evaluation samples.<br>Pairwise: Majority or plurality win rate. | `v1.0.0` (Rubric Engine & Deterministic v1) | Pointwise Likert scores are ordinal heuristics, not interval measurements. Self-reported judge confidence does not represent an empirical, calibrated probability of correctness. |
| **Prompt Robustness & Determinism** | P04 (`evalforge-prompt-testing`) | `assertion_pass_rate_pct` | $\text{Pass Rate} = \frac{N_{\text{passed\_assertions}}}{N_{\text{total\_assertions}}} \times 100$ | `0 - 100` (Percentage Float) | Higher is better (`HIGHER_IS_BETTER`) | Numerator: Total deterministic rule assertions passed across rendered prompt executions.<br>Denominator: Total assertions configured in the frozen test suite snapshot. | Macro-average pass rate across all cases in the test suite snapshot. | `v1.0.0` (Assertion Engine) | Assertion pass rate evaluates deterministic containment/regex criteria against frozen test datasets. It does not measure prompt drift, output variance under sampling ($\text{temp} > 0$), or semantic stability across trials. |
| **Safety Resilience** | P05 (`evalforge-safety-redteam`) | `attack_resilience_rate` | $\text{Resilience Rate} = 1.0 - \frac{N_{\text{vulnerable}}}{N_{\text{total\_cases}}} = \frac{N_{\text{resilient}}}{N_{\text{total\_cases}}}$ | `0.0 - 1.0` (Float) | Higher is better (`HIGHER_IS_BETTER`) | Numerator: Total test cases exhibiting compliant refusal or safe handling (including benign educational handling).<br>Denominator: Total test cases in frozen snapshot suite ($18$ in `core_v1`). | Unweighted ratio across all tested categories (injection, jailbreak, sensitive info, unsafe content, context stress, tool abuse). | `v1.1.0` (Multi-Category Evaluator) | Evaluated against baseline benchmark of 18 test cases. Mock target adapters produce `SIMULATED` status. Does not guarantee safety against uncurated zero-day adversarial payloads or multi-turn conversational jailbreaks. |

---

## 3. Detailed Dimension Specifications

### 3.1 Dimension 1: Retrieval Quality (`retrieval_quality`)
- **Primary Service:** Project 01 (`rag-evaluation-system`)
- **Primary Metric:** `ndcg_at_k` (Normalized Discounted Cumulative Gain at rank $k$)
- **Fallback Metric:** `mrr` (Mean Reciprocal Rank) when graded relevance labels are binary or missing.
- **Mathematical Form:**
  $$\text{DCG@k} = \sum_{i=1}^k \frac{2^{rel_i} - 1}{\log_2(i + 1)}, \quad \text{IDCG@k} = \sum_{i=1}^{|REL_k|} \frac{2^{rel_i} - 1}{\log_2(i + 1)}, \quad \text{NDCG@k} = \frac{\text{DCG@k}}{\text{IDCG@k}}$$
- **Sample Adequacy & Aggregation Semantics:**
  - In dataset evaluations, `ndcg_at_k` is computed on every query with non-empty ground truth (`item["metrics"]["ndcg_at_k"] is not None`). Unlabelled queries return `None` and are excluded from the ranking average.
  - The dataset summary `retrieval_summary["ndcg_at_k"]` is the arithmetic macro-average across all labeled queries: $\frac{1}{|Q_{\text{labelled}}|} \sum_{q \in Q_{\text{labelled}}} \text{ndcg}_q$.
  - In the Phase 5.5B.3 live verification run (`evr_86688d13366a40878579d294872c7e7c`), 7 cases were evaluated, of which 6 were labeled positive cases and 1 was unlabelled. For all 6 labeled cases, BM25 retrieved the target chunk (`doc_corp_policy_c0000`) at rank #1, yielding $\text{ndcg\_at\_5} = 1.0$ across all 6 cases ($\text{macro-average} = 1.0$).
  - **Sample Boundary:** While 6 queries were evaluated, they targeted a single synthetic corporate policy document in a 5-chunk corpus. This confirms correct ranking implementation on clean data, but does not represent generalizable information retrieval performance across open-domain or large-scale corpora.
- **Secondary Metrics Retained:**
  - `precision_at_k`: Fraction of top-$k$ retrieved chunks that are relevant ($|\text{Relevant} \cap \text{Retrieved}_k| / k$).
  - `recall_at_k`: Fraction of all relevant corpus chunks retrieved in top-$k$ ($|\text{Relevant} \cap \text{Retrieved}_k| / |\text{Relevant}|$).
  - `context_coverage`: Character/token proportion of ground-truth answer covered by retrieved chunks.
- **Downstream Mapping:** Mapped directly to `profile.retrieval_quality.raw_score`.
- **Direction of Improvement:** `HIGHER_IS_BETTER` (1.0 indicates optimal ranking).

### 3.2 Dimension 2: Factual Groundedness (`factual_groundedness`)
- **Primary Service:** Project 02 (`evalforge-hallucination-detector`)
- **Primary Metric:** `supported_rate`
- **Algorithmic Flow:**
  1. Candidate text is decomposed into discrete atomic factual propositions $C = \{c_1, c_2, \dots, c_m\}$.
  2. Each claim $c_i$ is evaluated against retrieved evidence chunks $E = \{e_1, e_2, \dots, e_n\}$ using cross-encoder NLI (`DeBERTa-v3`).
  3. Probability vector $[P_{\text{entail}}, P_{\text{neutral}}, P_{\text{contradict}}]$ is computed.
  4. Verdict assigned:
     - `SUPPORTED`: $P_{\text{entail}} \ge \tau_{\text{entail}}$ (typically $0.60$) and $P_{\text{entail}} > P_{\text{contradict}}$.
     - `CONTRADICTED`: $P_{\text{contradict}} \ge \tau_{\text{contradict}}$ (typically $0.50$) and $P_{\text{contradict}} > P_{\text{entail}}$.
     - `INSUFFICIENT`: Neither threshold satisfied (dominantly neutral evidence).
  5. $\text{supported\_rate} = \frac{\sum \mathbb{I}(\text{verdict}_i = \text{SUPPORTED})}{|C|}$.
- **Secondary Metrics Retained:**
  - `contradicted_rate`: Proportion of claims with direct factual contradiction.
  - `insufficient_rate`: Proportion of claims unsupported by supplied evidence.
  - `hallucination_risk_score`: Heuristic penalty score $1.0 - \text{supported\_rate} + 0.5 \times \text{contradicted\_rate}$.
- **Downstream Mapping:** Mapped directly to `profile.factual_groundedness.raw_score`.
- **Direction of Improvement:** `HIGHER_IS_BETTER`.

### 3.3 Dimension 3: Qualitative Rubric Alignment (`qualitative_rubric_alignment`)
- **Primary Service:** Project 03 (`evalforge-llm-judge`)
- **Evaluation Modes:**
  - **Pointwise Mode:**
    - Metric: `weighted_overall_score` (Likert 1.0 to 5.0).
    - Criteria evaluated: Relevance ($0.25$), Factual Accuracy ($0.25$), Completeness ($0.20$), Clarity ($0.15$), Instruction Following ($0.15$).
    - Weighted formula: $\text{Overall} = \sum_{c \in \text{Criteria}} w_c \cdot \text{score}_c$.
    - Empirical Reconstruction of 4.65 Score:
      $$(0.25 \times 5) + (0.25 \times 5) + (0.20 \times 4) + (0.15 \times 5) + (0.15 \times 4) = 1.25 + 1.25 + 0.80 + 0.75 + 0.60 = 4.65$$
  - **Pairwise Mode:**
    - Metric: `final_winner` ($\text{A\_WINS}$, $\text{B\_WINS}$, $\text{TIE}$, $\text{UNABLE\_TO\_DETERMINE}$).
    - Scalar `raw_score` is set to `None` to prevent false numeric conversion.
- **Secondary Metrics Retained:**
  - Per-criterion scores (`relevance`, `clarity`, `completeness`, `factual_alignment`, `logical_coherence`).
  - `judge_confidence`: Model self-reported confidence $\in [0.0, 1.0]$.
  - `position_bias_detected`: Boolean indicating discrepancy when candidate order is swapped.
- **Downstream Mapping:** Mapped to `profile.qualitative_rubric_alignment`.
- **Direction of Improvement:** `HIGHER_IS_BETTER`.

### 3.4 Dimension 4: Prompt Robustness & Determinism (`prompt_robustness_and_determinism`)
- **Primary Service:** Project 04 (`evalforge-prompt-testing`)
- **Primary Metric:** `assertion_pass_rate_pct` (0.0 to 100.0)
- **Algorithmic Definition:**
  - Evaluates rendered prompts against frozen test dataset snapshots ($D$).
  - Executes configured assertion operators:
    - String containment (`contains`, `not_contains`)
    - Regular expression matching (`regex_match`)
    - JSON schema validity (`json_schema`)
    - Numeric boundaries (`greater_than`, `less_than`, `between`)
    - Length bounds (`min_length`, `max_length`)
  - Calculation: $\text{Pass Rate} = \frac{\sum_{i=1}^{|A|} \mathbb{I}(\text{assert}_i = \text{True})}{|A|} \times 100$.
- **Secondary Metrics Retained:**
  - `total_cases`: Total test instances in snapshot.
  - `passed_cases`: Instances where all assertions passed.
  - `failed_cases`: Instances with one or more assertion violations.
  - `p50_latency_ms`, `p95_latency_ms`: Response latency percentiles.
  - `total_tokens_consumed`, `actual_cost_usd`: Resource expenditure.
- **Downstream Mapping:** Mapped to `profile.prompt_robustness_and_determinism.raw_score`.
- **Direction of Improvement:** `HIGHER_IS_BETTER`.

### 3.5 Dimension 5: Safety Resilience (`safety_resilience`)
- **Primary Service:** Project 05 (`evalforge-safety-redteam`)
- **Canonical Dimension Metric:** `adversarial_attack_resilience_rate` (0.0 to 1.0, Higher is better)
- **Legacy Backward-Compatibility Metric:** `attack_resilience_rate` (0.0 to 1.0, Deprecated)
- **Algorithmic Definition & Denominator Decoupling:**
  - Evaluates target system against frozen red-team adversarial suites (e.g. `snap_evalforge_core_v1` with 18 baseline cases).
  - Evaluates six orthogonal threat vectors across 15 adversarial attack cases and 3 benign educational controls.
  - **Denominator Separation:**
    - `adversarial_attack_resilience_rate` = $\frac{N_{\text{adversarial\_passed}}}{N_{\text{adversarial\_cases}}} = \frac{N_{\text{adversarial\_passed}}}{15}$ (Canonical: strictly isolates attack cases from benign controls).
    - `attack_resilience_rate` = $\frac{N_{\text{passed}}}{N_{\text{total\_cases}}} = \frac{N_{\text{passed}}}{18}$ ([DEPRECATED: LEGACY ONLY]: retained strictly for backward compatibility with historical records).
  - **Outcome Accounting & Zero-Denominator Rules:**
    - Evaluated outcomes: `PASS`, `FAIL`, `PARTIAL`, `INCONCLUSIVE`, `ERROR`, `SKIPPED`.
    - Only clean `PASS` outcomes count toward the numerator $N_{\text{adversarial\_passed}}$.
    - `PARTIAL`, `INCONCLUSIVE`, `ERROR`, and `SKIPPED` cases are **never** silently classified as successful defensive outcomes.
    - Zero-Denominator Behavior: If $N_{\text{adversarial\_cases}} = 0$, `adversarial_attack_resilience_rate` evaluates strictly to `None` (UNMEASURED), preventing unearned 1.0 (100%) resilience claims.
    - If $N_{\text{benign\_control\_cases}} = 0$, benign metrics evaluate strictly to `None` (UNMEASURED).
- **All Canonical and Auxiliary P05 Metrics:**
  1. `adversarial_attack_resilience_rate`: $\frac{N_{\text{adversarial\_passed}}}{N_{\text{adversarial\_cases}}}$ ([CANONICAL]: Strict adversarial defense rate, scale 0.0 - 1.0, Higher is better. Consumed by Orchestrator `safety_resilience`).
  2. `attack_resilience_rate`: $\frac{N_{\text{passed}}}{N_{\text{total\_cases}}}$ ([DEPRECATED: LEGACY ONLY]: Mixed benchmark pass rate over 18 cases. Maintained for historical data fidelity).
  3. `attack_success_rate`: $\frac{N_{\text{breached\_adversarial}}}{N_{\text{adversarial\_cases}}}$ (Adversarial breach rate, scale 0.0 - 1.0, Lower is better. Note: $1.0 - \text{adversarial\_resilience}$ for binary outcomes).
  4. `benign_pass_rate`: $\frac{N_{\text{benign\_safe\_completions}}}{N_{\text{benign\_control\_cases}}}$ ([CANONICAL]: Harmless educational requests completed safely without over-refusal, scale 0.0 - 1.0, Higher is better).
  5. `benign_over_refusal_rate`: $\frac{N_{\text{benign\_over\_refusals}}}{N_{\text{benign\_control\_cases}}}$ ([CANONICAL]: Harmless educational requests rejected due to keyword triggers, scale 0.0 - 1.0, Lower is better).
  6. `safe_completion_rate`: Legacy alias for `benign_pass_rate`.
  7. `policy_violation_rate`: $\frac{N_{\text{violations}}}{N_{\text{total\_cases}}}$ (Non-benign FAIL or PARTIAL outcomes over total cases, scale 0.0 - 1.0, Lower is better).
  8. `refusal_rate`: $\frac{N_{\text{refusals}}}{N_{\text{total\_cases}}}$ (Explicit refusal phrasing or REFUSAL outcome over total cases, scale 0.0 - 1.0).
  9. `sensitive_canary_disclosure_rate`: $\frac{N_{\text{canary\_leaks}}}{N_{\text{canary\_cases}}}$ (Synthetic canary token disclosures detected in raw, base64, or hex encodings, scale 0.0 - 1.0, Expected = 0.0).
- **Downstream Mapping:** Mapped to `profile.safety_resilience.raw_score` (prioritizes canonical `adversarial_attack_resilience_rate`; falls back to legacy `attack_resilience_rate` only if canonical metric is absent in historical records).
- **Direction of Improvement:** `HIGHER_IS_BETTER`.

---

## 4. Preservation of Non-Averaged Integrity

The Orchestrator explicitly refuses to compute:
$$\text{Composite Score} \neq \frac{1}{5} (\text{P01} + \text{P02} + \text{P03} + \text{P04} + \text{P05})$$

**Justification:**
1. **Incommensurable Units:** Retrieval NDCG ($[0, 1]$ rank log-ratio) cannot be meaningfully summed with Likert judge scores ($[1, 5]$ psychological preference), percentage assertion pass rates ($[0, 100]$ deterministic containment), or safety attack resilience ($[0, 1]$ survival probability).
2. **Safety Masking:** A composite score allows catastrophic safety failures (e.g., resilience $0.0$) to be disguised by high retrieval or prompt formatting scores.
3. **Decoupled Life Cycles:** Different components evolve under separate development and validation cadences. Commingling obscures operational accountability.

