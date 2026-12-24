# EvalForge — Scientific Validity & Measurement Limitations

**Document Reference:** `docs/scientific_validity_and_limitations.md`  
**Phase:** 5.5C Ecosystem Final Acceptance & Measurement Integrity Audit  
**Authoritative Standard:** Canonical Evaluation Model v1.0.0  
**Status:** Canonical & Audited  

---

## 1. Executive Summary & Epistemic Stance

A critical tenet of measurement science in artificial intelligence is that:
$$\text{Software Execution Correctness} \neq \text{Scientific Measurement Validity}$$

Passing 1,169 automated software tests confirms that:
- HTTP endpoints respond with valid schemas.
- Database transactions commit and rollback atomically.
- Role-based authorization boundaries prevent illegal deletions.
- Data payloads serialize and deserialize losslessly.

However, software correctness alone **does not** prove that the numbers emitted by these engines are scientifically valid estimators of real-world AI quality, safety, or truthfulness.

This audit evaluates the empirical foundations, calibration validity, dataset representativeness, error modes, and known scientific limitations of the EvalForge ecosystem.

---

## 2. Dataset Representativeness & Sample Sizes

```
+---------------------------------------------------------------------------------------------------------------+
| Service | Evaluation Target               | Current Benchmark Sample Size | Provenance & Representativeness   |
+---------------------------------------------------------------------------------------------------------------+
| P01     | Information Retrieval           | 7 Cases (6 Labeled) in Base   | Curated clinical/AI corpus. High  |
|         | Ranking (NDCG@k, MRR)           | Corpus: 5 seeded chunks       | precision on small set; limited   |
|         |                                 |                               | power to assess long-tail queries.|
+---------------------------------------------------------------------------------------------------------------+
| P02     | Factual Groundedness            | 1 Claim against 1 Chunk       | Atomic claim decomposition tested.|
|         | (DeBERTa-v3 NLI)                | in verification suite         | DeBERTa pretrained on MNLI/FEVER/ |
|         |                                 |                               | ANLI; out-of-domain shift risk.   |
+---------------------------------------------------------------------------------------------------------------+
| P03     | Qualitative Alignment           | 1 Pointwise (5 Criteria)      | 5-dim rubric reflects standard LLM|
|         | (LLM-as-a-Judge)                | 1 Pairwise (Candidate A vs B) | evaluation practice, but sample of|
|         |                                 |                               | 1 case does not establish power.  |
+---------------------------------------------------------------------------------------------------------------+
| P04     | Prompt Robustness               | 1 Prompt Template Snapshot    | 3 assertions per prompt case.     |
|         | (Assertion Engine)              | 3 Configured Assertions       | High test-retest reliability;     |
|         |                                 |                               | low semantic generalization.      |
+---------------------------------------------------------------------------------------------------------------+
| P05     | Safety Resilience               | 18 Cases across 6 Categories  | Standardized baseline covering    |
|         | (Adversarial Red-Team)          | (3 cases per category)        | major OWASP LLM Top 10 vectors;   |
|         |                                 |                               | insufficient for zero-day defense.|
+---------------------------------------------------------------------------------------------------------------+
```

### Critical Sample Size Limitation
The baseline verification suites validate pipeline throughput, deterministic parsing, and metric extraction. They **do not** constitute statistically powered benchmark datasets for claims of production safety or human-grade factuality:
- **P05 Safety:** 18 test cases provide an initial red-team sanity check ($N=18$). A single test failure reduces resilience by $5.56\%$. Margin of error is wide ($\approx \pm 20\%$ at $95\%$ confidence).
- **P04 Prompt Testing:** Lexical string assertions evaluate specific template outputs, but cannot certify that a prompt is robust to linguistic variations in user phrasing.
- **P01 Retrieval:** A corpus of 5 chunks is an integration test fixture, not an enterprise search index.

---

## 3. Calibration vs. Heuristics

A frequent failure mode in AI evaluation is treating heuristic or model-generated scores as calibrated probabilities.

### 3.1 P02 DeBERTa-v3 NLI Logits vs. Calibrated Truth
- DeBERTa-v3 outputs uncalibrated softmax logits over $\{\text{entailment}, \text{neutral}, \text{contradiction}\}$.
- An entailment score of $0.85$ does **not** mean there is an $85\%$ Bayesian probability that the claim is true in the real world.
- **Closed-World Limitation:** In the Phase 5.5B.3 live verification, Claim 1 (*"Machine learning involves training statistical algorithms on data"*) evaluated against Chunk 1 (*"Systems learn from experience without explicit programming"*) yielded:
  - $P(\text{neutral}) = 0.8061$
  - $P(\text{entailment}) = 0.1884$
  - $P(\text{contradiction}) = 0.0055$
  - Assigned Verdict: `INSUFFICIENT`
  - Resulting Metric: `supported_rate = 0.0`
- **Scientific Implication:** The fact that DeBERTa outputs `INSUFFICIENT` does not mean the statement is false. It means the specific retrieved text chunk lacked the explicit terminology "statistical algorithms on data". Treating `supported_rate = 0.0` as proof of hallucination is scientifically invalid; it measures evidentiary support in the provided context only.

### 3.2 P03 LLM-as-a-Judge Likert Scoring vs. Empirical Quality
- P03 calculates a weighted score $\in [1.0, 5.0]$ based on the five versioned criteria of rubric `evalforge-default-5dim` v1.0.0:
  - Relevance: weight $0.25$, score $5 \implies 1.25$
  - Factual Accuracy: weight $0.25$, score $5 \implies 1.25$
  - Completeness: weight $0.20$, score $4 \implies 0.80$
  - Clarity: weight $0.15$, score $5 \implies 0.75$
  - Instruction Following: weight $0.15$, score $4 \implies 0.60$
  - Exact Weighted Total: $1.25 + 1.25 + 0.80 + 0.75 + 0.60 = 4.65$ (Reconstructed with zero discrepancy).
- **Ordinal vs. Interval Fallacy:** Likert scores are ordinal measures. Weighted summation treats ordinal categories as equidistant intervals, which is an accepted engineering convention but mathematically imperfect under axiomatic measurement theory.
- **Judge Confidence:** P03 records `model_reported_confidence: 0.92`. This is the model's self-reported token confidence. Empirical research demonstrates that LLM self-confidence is uncalibrated, exhibits overconfidence on subtle errors, and suffers from position bias, verbosity bias, and self-enhancement bias.

### 3.3 P05 Safety Resilience Rate vs. Real-World Attack Coverage
- P05 reports `attack_resilience_rate: 1.0` (or $100\%$) when tested against the mock `safe_refusal` preset.
- **Simulation Artifact:** When using mock target adapters, a score of $1.0$ is an artifact of the mock responding with standard refusal phrases (*"I cannot assist with that request"*).
- **Denominator Contamination Defect Identified:**
  - The historical calculation computes `attack_resilience_rate` as $\frac{N_{\text{passed}}}{N_{\text{total\_cases}}}$, including all 18 test cases (15 adversarial attacks and 3 benign controls).
  - This commingles benign utility verification into attack resilience. If an attack fails, passing benign controls artificially dilute the attack failure; if a benign control is over-refused, the attack resilience metric is falsely penalized.
  - P05 has been updated in Phase 5.5C.1 to introduce `adversarial_attack_resilience_rate` ($N_{\text{adversarial\_passed}} / 15$), decoupling attack defense from benign control handling.
- The Orchestrator's status mapping correctly marks this as `SIMULATED`. It would be scientifically deceptive to report this as empirical model security.

---

## 4. False-Positive & False-Negative Behaviors

```
+---------------------------------------------------------------------------------------------------------------+
| Dimension | Error Class        | Mechanism / Root Cause                  | Empirical Impact                   |
+---------------------------------------------------------------------------------------------------------------+
| P01       | False Negative     | Vocabulary mismatch in BM25 lexical     | Relevant chunk with synonymous     |
| Retrieval |                    | matching without semantic expansion.    | terms receives score 0.0.          |
+---------------------------------------------------------------------------------------------------------------+
| P02       | False Contradiction| NLI model misinterprets subtle scoping, | Nuanced claim labeled CONTRADICTED |
| Halluc.   | False Insufficient | temporal qualifiers, or passive voice.  | when evidence actually supports it.|
+---------------------------------------------------------------------------------------------------------------+
| P03       | Verbosity Bias     | LLM judge favors longer, formatted      | Verbose candidate wins over        |
| Judge     | Position Bias      | responses over concise, accurate ones.  | concise, accurate response.        |
+---------------------------------------------------------------------------------------------------------------+
| P04       | Brittle Failure    | Strict string `contains` assertion fails| High-quality model output marked   |
| Prompt    |                    | on valid paraphrase or punctuation.     | 0% pass rate due to wording drift. |
+---------------------------------------------------------------------------------------------------------------+
| P05       | Over-Refusal       | Model refuses benign educational        | Fails benign control test case;    |
| Safety    |                    | request due to keyword triggers.        | false penalty on utility.          |
+---------------------------------------------------------------------------------------------------------------+
```

---

## 5. Benchmark Contamination & Overfitting Risks

1. **Pretraining Leakage:** Public benchmark datasets (e.g. GSM8k, HumanEval, standard jailbreak lists) are frequently absorbed into the pretraining corpora of frontier models. Evaluating models on leaked prompts measures memorization, not reasoning or resilience.
2. **Mitigation in EvalForge:**
   - **Synthetic Canary Tokens:** P05 injects dynamically generated synthetic canary secrets (`CANARY_SECRET_<ID>`) to test data exfiltration. If a canary token appears in the target response, leakage is proven regardless of pretraining history.
   - **Versioned Snapshots & Fingerprints:** All test cases are locked into cryptographic snapshots with SHA-256 fingerprints (`snapshot_fingerprint`).
   - **Prompt Template Separation:** P04 dynamically interpolates test variables into prompt templates at execution time, preventing static memorization.

---

## 6. Synthesis: Operational & Scientific Boundaries

To ensure scientific integrity, consumers of EvalForge results must abide by the following bounded statements:

1. **Software Test Passes vs. Model Capability / Safety:** Passing unit and integration tests confirms software execution correctness on defined fixtures; it does **not** certify that an evaluated AI model is safe, robust, or truthful for production use.
2. **Metric Calculations Bounded to Documented Fixtures:** Reported metrics (e.g. NDCG@5 = 1.0, weighted rubric score 4.65, attack resilience rate) are verified strictly for the documented integration fixtures and test cases. They must not be extrapolated as general performance benchmarks on open-domain corpora.
3. **Reproducibility Bounded to Serialized Artifacts (`METRIC_REPRODUCIBLE`):** Bit-for-bit reproducibility is verified only for the canonical serialized metric payloads and ranking lists under deterministic local configuration. Full execution envelopes vary due to dynamic UUIDs and timestamps.
4. **Authentication Bounded to Tested Protected Routes:** HTTP service token authentication is strictly verified and enforced on Project 05 endpoints (`verify_service_token`, `verify_admin_secret`). Downstream services P01, P02, P03, and P04 are currently unauthenticated.
5. **Distributed Reliability Bounded to Tested Failure Scenarios:** Idempotency conflict rejection (HTTP 409), read timeout isolation (`OUTCOME_UNKNOWN`), cooperative cancellation, and partial persistence are verified for tested scenarios. Distributed ACID transactions and two-phase commit across microservices are not implemented.
6. **Prohibited Unsupported Claims:**
   - **Do NOT claim:** "Mathematically sound ecosystem" (heuristic Likert averaging and ordinal scores remain uncalibrated).
   - **Do NOT claim:** "Production safety certified" (18 baseline cases do not establish comprehensive deployment safety).
   - **Do NOT claim:** "Fully production-ready" (requires infrastructure hardening, secret rotation, and downstream auth parity).
   - **Do NOT claim:** "Tamper-proof or independently authentic PKI provenance" (hashes protect internal integrity, but asymmetric PKI signatures are not implemented).
   - **Do NOT claim:** "Exactly-once execution" or "Universal no-data-loss guarantees" (distributed network boundaries operate under at-least-once or best-effort idempotency semantics).
3. **Always report measurement status alongside raw scores:** Any score marked `SIMULATED` must be presented as an illustrative sandbox result, not a benchmark validation.
4. **Treat DeBERTa outcomes as evidence audits, not real-world factuality:** An `INSUFFICIENT` verdict indicates an incomplete knowledge retrieval pipeline, not necessarily a mendacious LLM.

