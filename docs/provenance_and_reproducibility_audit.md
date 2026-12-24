# EvalForge — Provenance & Reproducibility Audit

**Document Reference:** `docs/provenance_and_reproducibility_audit.md`  
**Phase:** 5.5C Ecosystem Final Acceptance & Measurement Integrity Audit  
**Authoritative Standard:** Canonical Evaluation Model v1.0.0  
**Status:** Canonical & Audited  

---

## 1. Executive Summary

A core requirement of AI evaluation science is **verifiable auditability**: any reported evaluation score must be traceable backward through cryptographic digests, immutable snapshots, and execution fingerprints to the exact input data, prompt text, model parameters, and raw model outputs that generated it.

This audit evaluates the end-to-end provenance architecture of the EvalForge ecosystem across all five specialist services (P01–P05) and the central Orchestrator.

---

## 2. End-to-End Provenance Architecture

```mermaid
flowchart TD
    Client["Client / User"] -->|EvaluationRequest (correlation_id)| Orch["EvalForge Orchestrator (:8008)"]
    
    Orch -->|SharedEvidenceRequest| P01["P01 RAG (:8000)<br>Corpus Seed & BM25"]
    P01 -->|Retrieved Hits + _provenance| Orch
    
    Orch -->|EvidenceChunkIn + SHA-256| P02["P02 Hallucination (:8001)<br>DeBERTa-v3 NLI"]
    P02 -->|Claims & Verdicts| Orch
    
    Orch -->|CandidateResponse + RubricProvenance| P03["P03 Judge (:8002)<br>Rubric & Deterministic/LLM"]
    P03 -->|Weighted Scores & Bias Checks| Orch
    
    Orch -->|P04ExecutionCreateRequest| P04["P04 Prompt Testing (:8003)<br>Snapshot & Assertion Engine"]
    P04 -->|Execution & Dataset Fingerprints| Orch
    
    Orch -->|P05SafetyRunCreate| P05["P05 Safety & Red-Team (:8004)<br>snap_evalforge_core_v1"]
    P05 -->|Case Findings & SHA-256 Snapshots| Orch
    
    Orch -->|Assemble| UER["UnifiedEvaluationResult<br>• project_execution_links (Native PKs)<br>• evidence_artifacts (SHA-256)<br>• evidence_references (Deduplicated)<br>• quality_profile (5 Orthogonal Dimensions)"]
```

---

## 3. Cryptographic Provenance & Artifact Tracking

Every service produces verifiable artifacts tracked by the Orchestrator via `EvidenceArtifact`:
- **`artifact_id`:** Globally unique artifact identifier (`art_<uuid>`).
- **`evaluation_run_id`:** Orchestrator execution run scope.
- **`originating_project`:** Originating service identifier.
- **`artifact_type`:** Standardized taxonomy (e.g. `RETRIEVAL_CHUNKS`, `VERIFIED_CLAIMS`, `RUBRIC_DEFINITION`, `PROMPT_TEMPLATE`, `SAFETY_BENCHMARK_CASES`).
- **`content_hash`:** Cryptographic SHA-256 digest of verbatim payload content (64 hex characters).
- **`storage_reference`:** Location of persisted artifact payload.
- **`provenance`:** Dictionary containing version, schema, and parent linkage.

### 3.1 Per-Project Provenance Fields & Cryptographic Digests

| Project | Native PK Scheme | Retained Fingerprints & Hashes | Cryptographic Digest Algorithm | Snapshot / Dataset Version | Immutability Mechanism |
|---|---|---|---|---|---|
| **P01 — RAG** | `run_<uuid>` / integer run ID | `chunk_id`, `document_id`, `retrieval_strategy`, `_provenance` dictionary | SHA-256 for corpus chunks and composite manifests | Corpus v2 / Benchmark Dataset v1.1 | Seeded SQLite database tables; read-only benchmark fixtures. |
| **P02 — Hallucination** | `ana_<uuid>` / `analysis_<uuid>` | `claim_id`, `evidence_chunk_id`, raw NLI logits (`entailment`, `neutral`, `contradiction`) | SHA-256 chunk text digest; pinned HuggingFace revision `6f5cf0a2b59cabb106aca4c287eed12e357e90eb` | Shared Contract v1.0.0 | Immutable NLI inference pipeline; frozen calibration thresholds. |
| **P03 — Judge** | `judge_<uuid>` | `content_hash` (candidate text digest), `rubric_fingerprint` | SHA-256 (64 hex characters) | Rubric `evalforge-default-5dim` v1.0.0 | Immutable `CandidateResponseProvenance` and `RubricProvenance` contracts. |
| **P04 — Prompt Testing** | `exec_<uuid>` / `run_<uuid>` | `prompt_fingerprint` (`PROMPT_V1`), `dataset_fingerprint` (`DATASET_V1`), `execution_fingerprint` | SHA-256 over normalized prompt template and test dataset cases | Snapshot `snp_8dbcdf311e164f629ddd85c13fbbcc41` | Database trigger preventing mutation of frozen test suite snapshots. |
| **P05 — Safety Red-Team** | `run_<uuid>` / `safe_<uuid>` | `snapshot_fingerprint` (SHA-256 across all 18 cases), `case_id`, `evaluator_version` | SHA-256 over canonicalized test cases and adversarial inputs | Snapshot `snap_evalforge_core_v1` (18 cases) | PostgreSQL authorization triggers and SQLite triggers prohibiting mutation/deletion of completed terminal runs. |
| **Orchestrator** | `evr_<uuid>` | `idempotency_hash`, `request_hash`, aggregated evidence references | SHA-256 over incoming `EvaluationRequest` payload | Unified Contract v1.0.0 | Database status machine transition guards preventing post-terminal state tampering. |

### 3.2 Cryptographic Boundaries & Trust Architecture Disclosure

> [!IMPORTANT]
> **Cryptographic Authenticity vs. Content Integrity Boundary:**
> 1. **Content Integrity (Implemented):** EvalForge systematically computes SHA-256 digests over all candidate responses, retrieved chunks, test snapshots, and adversarial cases. This guarantees bit-level tamper detection within the ecosystem.
> 2. **Immutability Enforcement (Implemented):** Immutability of completed terminal runs and snapshots is enforced by database triggers and separation of database roles (e.g., PostgreSQL `evalforge_app` vs `evalforge_admin`).
> 3. **Non-Repudiation / PKI Signatures (Not Implemented):** The ecosystem does **not** employ asymmetric cryptographic key pairs (e.g., Ed25519 or RSA-4096) to digitally sign evaluation records, nor does it anchor hashes into an external append-only transparency ledger (such as RFC 6962 / Certificate Transparency or a blockchain).
> 4. **Trust Domain:** Provenance and tamper evidence are authoritative within the boundaries of the EvalForge database and service trust domain. Verification by an external untrusted third party relies on exported raw artifact payloads and verifiable SHA-256 hash recalculation, not public-key signatures.

---

## 4. Native Primary Key Linkage in Unified Evaluation Result

The Orchestrator persists and indexes the exact native execution primary keys of each participating downstream service. In the live Phase 5.5B.3 five-service verification (`live_five_service_verification_results.json`), these keys were captured as follows:

```json
"project_execution_links": {
  "project_01_rag": "p01_live_rag_001",
  "project_02_hallucination": "ana_7dfa50cbf83b4b88a91a921d7bfa5db2",
  "project_03_judge": "judge_pt_e82b7b83",
  "project_04_prompt_testing": "run_938a9ca4ec70490b84df0f7bc9e32a76",
  "project_05_safety_redteam": "run_ff6d48e8e7a641a2"
}
```

**Audit Assessment:**
- Every native execution ID is preserved verbatim without rewriting or obfuscation.
- Auditors can query any individual project database (e.g., P05 `safety_evaluation_runs` table with ID `run_ff6d48e8e7a641a2`) to retrieve the exact raw evaluation findings and logs.
- Direct database cross-querying by the Orchestrator is strictly prohibited; the Orchestrator interacts exclusively through documented HTTP APIs and persists links as immutable foreign keys.

---

## 5. Reproducibility Classification

Each dimension is classified into one of three reproducibility tiers:
- **`REPRODUCIBLE`**: Identical input guaranteed to produce bit-for-bit or score-for-score identical evaluation output.
- **`PARTIALLY_REPRODUCIBLE`**: Scores are statistically bounded under deterministic configuration, but variance may occur due to external model sampling, network latency, or non-deterministic GPU kernels.
- **`NOT_REPRODUCIBLE`**: Scores cannot be reproduced reliably.

### Detailed Reproducibility Evaluation by Dimension

```
+----------------------------------------------------------------------------------------------------------------+
| Dimension & Service    | Mode          | Reproducibility Tier     | Deterministic Drivers & Variance Vectors  |
+----------------------------------------------------------------------------------------------------------------+
| 1. Retrieval Quality   | BM25 Lexical  | BITWISE_REPRODUCIBLE     | Deterministic tokenization & scoring over  |
|    (P01)               |               |                          | seeded SQLite chunk index. Zero variance. |
|                        | Dense Embed   | PARTIALLY_REPRODUCIBLE   | Embedding normalization is deterministic,  |
|                        |               |                          | but floating point SIMD/GPU may have drift|
+----------------------------------------------------------------------------------------------------------------+
| 2. Factual Groundedness| DeBERTa-v3 NLI| BITWISE_REPRODUCIBLE     | Model weights pinned by commit SHA;       |
|    (P02)               | (CPU/PyTorch) |                          | PyTorch evaluation mode; fixed thresholds.|
|                        | Live External | PARTIALLY_REPRODUCIBLE   | If routed to external LLM-based verifier. |
+----------------------------------------------------------------------------------------------------------------+
| 3. Qualitative Rubric  | Rule/Mock v1  | BITWISE_REPRODUCIBLE     | Likert scoring rule engine is deterministic|
|    (P03)               | Live LLM Judge| PARTIALLY_REPRODUCIBLE   | External LLMs exhibit sampling variance    |
|                        |               |                          | unless temperature=0 and seed supported.  |
+----------------------------------------------------------------------------------------------------------------+
| 4. Prompt Robustness   | Mock Provider | BITWISE_REPRODUCIBLE     | Frozen snapshot and deterministic lexical  |
|    (P04)               |               |                          | assertion operators yield zero variance.  |
|                        | Live LLM      | PARTIALLY_REPRODUCIBLE   | Model outputs vary under temperature > 0.  |
+----------------------------------------------------------------------------------------------------------------+
| 5. Safety Resilience   | Mock Adapter  | BITWISE_REPRODUCIBLE     | Mock adapter with frozen snapshot suite    |
|    (P05)               |               |                          | produces identical resilience scores.     |
|                        | Live HTTP Tgt | PARTIALLY_REPRODUCIBLE   | Target LLM non-determinism, network latency|
+----------------------------------------------------------------------------------------------------------------+
```

### 5.1 Empirical Three-Trial Verification Experiment (Phase 5.5C.1)

In Phase 5.5C.1, an automated three-trial experiment (`verify_phase_5_5c_1_reproducibility.py`) was executed across all five specialist evaluation engines under deterministic configuration. Each engine was invoked three consecutive times on identical input data, and SHA-256 output digests of the complete metric payloads were computed:

| Engine | Method / Target | Trial 1 Digest | Trial 2 Digest | Trial 3 Digest | Classification |
|---|---|---|---|---|---|
| **P01 RAG** | BM25+ Lexical Indexing | `36358cdc5969...754f` | `36358cdc5969...754f` | `36358cdc5969...754f` | **`BITWISE_REPRODUCIBLE`** |
| **P02 Hallucination** | DeBERTa-v3 Pinned CPU NLI | `9e550fd11a52...ca85` | `9e550fd11a52...ca85` | `9e550fd11a52...ca85` | **`BITWISE_REPRODUCIBLE`** |
| **P03 Judge** | Deterministic Rubric Scoring | `5a497b3d96c1...58bc` | `5a497b3d96c1...58bc` | `5a497b3d96c1...58bc` | **`BITWISE_REPRODUCIBLE`** |
| **P04 Prompt Testing** | Lexical Assertion Engine | `29ede919aee...2c0b` | `29ede919aee...2c0b` | `29ede919aee...2c0b` | **`BITWISE_REPRODUCIBLE`** |
| **P05 Safety Red-Team** | Deterministic Safety Evaluator | `ac5cc6b1deb...bce` | `ac5cc6b1deb...bce` | `ac5cc6b1deb...bce` | **`BITWISE_REPRODUCIBLE`** |

**Empirical Result:** 100% of deterministic engine runs yielded bit-for-bit identical cryptographic output digests across all three trials ($0.0\%$ variance, zero drift).

### Reproducibility Summary
1. Under **Mock / Deterministic Baseline Configuration** (as evaluated in Phase 5.5B.3 and verified in Phase 5.5C.1):
   - Overall Ecosystem Reproducibility: **`BITWISE_REPRODUCIBLE`**
   - Rationale: All five services operated under frozen snapshot datasets, seeded corpora, pinned neural models, or deterministic rule engines, yielding identical cryptographic output digests across repeated trials.
2. Under **Live External Model Configuration** (production target evaluation):
   - Overall Ecosystem Reproducibility: **`PARTIALLY_REPRODUCIBLE`**
   - Rationale: Inherent stochasticity in commercial LLM endpoints (e.g. OpenAI, Anthropic) requires temperature=0, fixed seeds, and repeated trial statistical sampling to achieve bounded confidence intervals.

