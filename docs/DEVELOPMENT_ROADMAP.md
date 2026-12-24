# Development Roadmap — P06 EvalForge Orchestrator

**Classification:** **Functional backend prototype (NOT production-ready; missing inbound auth)**

## 1. Current Verified Capabilities
- Decoupled 5-dimension aggregation (`retrieval_quality`, `factual_groundedness`, `qualitative_rubric_alignment`, `prompt_robustness_and_determinism`, `safety_resilience`), explicit measurement statuses, `Idempotency-Key` protection, durable dispatch schema, 3 Alembic migrations, outbound per-service credentials, and `116/116` unit/mock tests passing.

## 2. Missing Functionality & Critical Gaps
- **Missing inbound authentication** on `/api/v1/evaluations` (`HTTP 200` returned without token).
- **Wildcard CORS (`*`) with `allow_credentials=True`.**
- **`prod_secret_token_123` fallback** in `docker-compose.yml` bypasses `config.py`'s `insecure_defaults` list.
- **No frontend UI** in P06 itself (P03 and P04 have standalone dashboards; platform dashboard does not yet exist).
- **No live multi-service E2E or PostgreSQL concurrency verification in this pass** (`35` tests skipped).
- **No non-root container user, pinned lockfile, TLS, rate limiting, or Prometheus/OTel metrics.**

## 3. Improvements by Area
- **Security (P0):** Enforce inbound authentication (`verify_service_token` / OIDC JWT) across `/api/v1/evaluations*`, tighten CORS, reject `prod_secret_token_123` and `<16`-char secrets in production, and require mandatory secrets in `docker-compose.yml` (`${VAR:?required}`).
- **Architecture:** Add a unified contract package (or JSON Schema codegen) so P01–P06 stop duplicating `shared_contract.py` / `shared_evidence.py`; add durable background dispatcher worker process.
- **Observability:** Propagate W3C TraceContext / `X-Request-ID` end-to-end across P01–P05, add OpenTelemetry spans and Prometheus metrics.
- **Performance & Scalability:** Parallel DAG step fan-out with per-service circuit breakers and bulkheads on PostgreSQL.
- **Deployment:** Private GitHub repo, CI with Postgres service container, Kubernetes/Helm manifests or hardened Compose with mTLS/internal network segmentation.

## 4. Real-World Use Cases & Target Users
- AI platform teams wanting one durable control plane coordinating retrieval, groundedness, rubric quality, prompt regression, and safety audits in CI/CD without scalar score commingling.

## 5. Next Three Milestones
1. **Close P0 security blockers:** Add inbound auth on `/api/v1/evaluations*`, lock down CORS, eliminate `prod_secret_token_123` fallback, and harden `Dockerfile` (non-root + lockfile).
2. **Automate full 6-service Docker Compose smoke test in CI** (after fixing P02 healthcheck and confirming P01–P06 images build).
3. **Add shared versioned contract schema package + unified OTel tracing + platform UI** linking P01–P05 drill-downs.
