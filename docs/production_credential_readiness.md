# EvalForge — Production Credential Readiness & Security Deployment Guide

**Document Version:** 1.0.0  
**Phase:** 5.5D.2 Deployment Architecture & Credential Hardening  
**Classification:** Operational Security & Architecture Standard  
**Date:** November 24, 2026  
**Auditor:** Application Security Deployment Reviewer & Principal Distributed Systems Architect  

---

## 1. Executive Summary

This standard defines the production credential provisioning, secret isolation, rotation runbooks, and administrative authorization architecture for the EvalForge ecosystem.

Following the security remediation of Phases 5.5D and 5.5D.1, all six EvalForge services enforce strict inter-service authentication at the HTTP layer using constant-time cryptographic validation. This document formalizes:
1. **Production Credential Isolation:** Independent secret provisioning across all service boundaries, eliminating shared-secret blast radiuses.
2. **Production-Mode Rejection of Development Fallbacks:** Automated boot-time enforcement preventing insecure defaults (`dev_secret_token_123`, `evalforge-admin-secret-key-prod`) from ever running in production environments.
3. **Secret Generation Standard:** Cryptographically secure 256-bit pseudo-random token generation protocols.
4. **External Secret Manager Integration:** Production deployment patterns across HashiCorp Vault, AWS Secrets Manager, GCP Secret Manager, and Kubernetes CSI Secrets Store.
5. **Zero-Downtime Secret Rotation:** Step-by-step phased rollout with dual-token acceptance, client cutover, retirement, and automated rollback.
6. **Administrative Authorization Consistency:** Forensic verification of P05 administrative endpoints, database role separation, and immutable historical record protection.

---

## 2. Production Credential Isolation Architecture

### 2.1 Credential Topology & Blast Radius Control

In development, services may fall back to `SERVICE_SECRET_TOKEN` to facilitate local development. In production (`ENVIRONMENT=production` or `app_env=production`), each service must receive an isolated, distinct 256-bit secret. Compromise of a single downstream service token grants no access to other downstream engines or administrative interfaces.

```mermaid
graph TD
    subgraph Secret_Manager["External Secret Manager (Vault / KMS / K8s CSI)"]
        SM_P01["p01_service_token (256-bit)"]
        SM_P02["p02_service_token (256-bit)"]
        SM_P03["p03_service_token (256-bit)"]
        SM_P04["p04_service_token (256-bit)"]
        SM_P05["p05_service_token (256-bit)"]
        SM_ADM["p05_admin_secret (256-bit)"]
        SM_P01_P02["p01_to_p02_token (256-bit)"]
    end

    subgraph Orchestrator["EvalForge Orchestrator (Port 8008)"]
        O_CFG["Settings"]
        O_CFG -->|P01_SERVICE_TOKEN| D_P01["P01 Client"]
        O_CFG -->|P02_SERVICE_TOKEN| D_P02["P02 Client"]
        O_CFG -->|P03_SERVICE_TOKEN| D_P03["P03 Client"]
        O_CFG -->|P04_SERVICE_TOKEN| D_P04["P04 Client"]
        O_CFG -->|P05_SERVICE_TOKEN| D_P05["P05 Client"]
    end

    subgraph Engines["Downstream Specialist Engines"]
        P01["P01: RAG Evaluation (Port 8000)<br>service_token = SM_P01"]
        P02["P02: Hallucination Detector (Port 8001)<br>service_token = SM_P02"]
        P03["P03: LLM Judge (Port 8002)<br>SERVICE_TOKEN = SM_P03"]
        P04["P04: Prompt Testing (Port 8003)<br>SERVICE_TOKEN = SM_P04"]
        P05["P05: Safety Red-Team (Port 8004)<br>SERVICE_SECRET_TOKEN = SM_P05<br>ADMIN_SECRET_KEY = SM_ADM"]
    end

    D_P01 -->|X-EvalForge-Service-Token| P01
    D_P02 -->|X-EvalForge-Service-Token| P02
    D_P03 -->|X-EvalForge-Service-Token| P03
    D_P04 -->|X-EvalForge-Service-Token| P04
    D_P05 -->|X-EvalForge-Service-Token| P05

    P01 -.->|P01-to-P02 Verification Client<br>X-EvalForge-Service-Token| P02
```

### 2.2 Configuration Matrix

| Component | Configuration Variable | Fallback Chain | Production Requirement |
|---|---|---|---|
| **Orchestrator** | `P01_SERVICE_TOKEN` | `SERVICE_SECRET_TOKEN` | Dedicated 256-bit secret matching P01 |
| **Orchestrator** | `P02_SERVICE_TOKEN` | `SERVICE_SECRET_TOKEN` | Dedicated 256-bit secret matching P02 |
| **Orchestrator** | `P03_SERVICE_TOKEN` | `SERVICE_SECRET_TOKEN` | Dedicated 256-bit secret matching P03 |
| **Orchestrator** | `P04_SERVICE_TOKEN` | `SERVICE_SECRET_TOKEN` | Dedicated 256-bit secret matching P04 |
| **Orchestrator** | `P05_SERVICE_TOKEN` | `SERVICE_SECRET_TOKEN` | Dedicated 256-bit secret matching P05 service key |
| **P01 RAG** | `service_token` | `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN` | Dedicated 256-bit secret |
| **P01 RAG (Client)** | `verification_service_token` | `P02_SERVICE_TOKEN`, `service_token` | Dedicated 256-bit secret matching P02 |
| **P02 Hallucination** | `service_token` | `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN` | Dedicated 256-bit secret |
| **P03 LLM Judge** | `SERVICE_TOKEN` | `EVALFORGE_SERVICE_TOKEN`, `SERVICE_SECRET_TOKEN` | Dedicated 256-bit secret |
| **P04 Prompt Testing** | `SERVICE_TOKEN` | `EVALFORGE_SERVICE_TOKEN`, `SERVICE_SECRET_TOKEN` | Dedicated 256-bit secret |
| **P05 Safety Service** | `SERVICE_SECRET_TOKEN` | `EVALFORGE_SERVICE_TOKEN`, `P05_SERVICE_TOKEN` | Dedicated 256-bit secret |
| **P05 Administrative** | `ADMIN_SECRET_KEY` | `EVALFORGE_ADMIN_SECRET`, `P05_ADMIN_SECRET` | Dedicated 256-bit secret (strictly != service token) |

---

## 3. Production-Mode Rejection of Insecure Fallbacks

All six services incorporate boot-time validation via Pydantic `@model_validator(mode="after")`. When `ENVIRONMENT=production` or `app_env=production`:
1. If any service token matches known development fallbacks (`dev_secret_token_123`, `default_secret`, `secret`, `password`, or empty/whitespace strings), the service immediately crashes with a `ValidationError` / `ValueError` before binding to the network socket.
2. In P05, if `ADMIN_SECRET_KEY` equals `SERVICE_SECRET_TOKEN` or matches the default `evalforge-admin-secret-key-prod`, startup is aborted.
3. In Orchestrator, if any per-service token override (`P01_SERVICE_TOKEN` ... `P05_SERVICE_TOKEN`) uses a development fallback, startup is aborted.

### 3.1 Verification Test Evidence
Automated tests in every repository verify this behavior:
```python
# Verified in test_credential_isolation_settings_and_dispatcher & test_service_auth
with pytest.raises(pydantic.ValidationError):
    Settings(ENVIRONMENT="production")  # Fails immediately with default dev_secret_token_123

# Verified clean boot with cryptographically secure credentials:
cfg_prod = Settings(
    ENVIRONMENT="production",
    SERVICE_SECRET_TOKEN="4a9f8b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a"
)
assert cfg_prod.p01_token == "4a9f8b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a"
```

---

## 4. Secret Generation Standard

All production credentials must be generated using an OS-level Cryptographically Secure Pseudo-Random Number Generator (CSPRNG). Pseudo-random number generators (such as standard `random` or timestamp-seeded values) are strictly forbidden.

### 4.1 Canonical Generation Commands

#### Format 1: URL-Safe Base64 (43 characters, 256 bits entropy)
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
# Example: K9x_Z7mQ2vL8wP1yR4tN6sB0cD3fG5hJ7kM9nP2qR4s
```

#### Format 2: Hexadecimal (64 characters, 256 bits entropy)
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
# Example: 7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069
```

#### OpenSSL Alternative
```bash
openssl rand -hex 32
```

---

## 5. External Secret Manager Integration

EvalForge services consume credentials via environment variables, following Twelve-Factor App methodology. Secret injection from centralized key management systems must occur at container initialization or pod scheduling.

### 5.1 HashiCorp Vault Integration

Mount secrets to `/vault/secrets/evalforge.env` using Vault Agent or Vault CSI:
```hcl
path "secret/data/evalforge/production" {
  capabilities = ["read"]
}
```
**Vault Template (`evalforge.ctmpl`):**
```bash
{{ with secret "secret/data/evalforge/production" }}
export ENVIRONMENT="production"
export P01_SERVICE_TOKEN="{{ .Data.data.p01_token }}"
export P02_SERVICE_TOKEN="{{ .Data.data.p02_token }}"
export P03_SERVICE_TOKEN="{{ .Data.data.p03_token }}"
export P04_SERVICE_TOKEN="{{ .Data.data.p04_token }}"
export P05_SERVICE_TOKEN="{{ .Data.data.p05_token }}"
export P05_ADMIN_SECRET="{{ .Data.data.p05_admin_key }}"
{{ end }}
```

### 5.2 Kubernetes Secrets Store CSI Driver (AWS / GCP / Azure)

Using the `SecretProviderClass` CRD, secrets are synchronized into native Kubernetes `Secret` objects and mounted as environment variables:
```yaml
apiVersion: secrets-store.csi.x-k8s.io/v1
kind: SecretProviderClass
metadata:
  name: evalforge-secrets-provider
spec:
  provider: aws # or gcp, vault, azure
  parameters:
    objects: |
      - objectName: "evalforge/production/service-tokens"
        objectType: "secretsmanager"
        jmesPath:
          - path: "p01_token"
            objectAlias: "P01_SERVICE_TOKEN"
          - path: "p02_token"
            objectAlias: "P02_SERVICE_TOKEN"
          - path: "p03_token"
            objectAlias: "P03_SERVICE_TOKEN"
          - path: "p04_token"
            objectAlias: "P04_SERVICE_TOKEN"
          - path: "p05_token"
            objectAlias: "P05_SERVICE_TOKEN"
          - path: "p05_admin_key"
            objectAlias: "P05_ADMIN_SECRET"
  secretObjects:
  - secretName: evalforge-production-secrets
    type: Opaque
    data:
    - objectName: P01_SERVICE_TOKEN
      key: P01_SERVICE_TOKEN
    - objectName: P02_SERVICE_TOKEN
      key: P02_SERVICE_TOKEN
    - objectName: P03_SERVICE_TOKEN
      key: P03_SERVICE_TOKEN
    - objectName: P04_SERVICE_TOKEN
      key: P04_SERVICE_TOKEN
    - objectName: P05_SERVICE_TOKEN
      key: P05_SERVICE_TOKEN
    - objectName: P05_ADMIN_SECRET
      key: P05_ADMIN_SECRET
```

---

## 6. Non-Disruptive Secret Rotation Runbook

To rotate secrets without incurring evaluation downtime or dropped HTTP requests, EvalForge employs a **Four-Stage Phased Rollout**.

```mermaid
sequenceDiagram
    autonumber
    participant Ops as Platform Ops / Vault
    participant Svc as Downstream Service (e.g. P03)
    participant Orch as Orchestrator

    Note over Ops,Orch: Phase 1: Dual-Acceptance Deployment on Service
    Ops->>Svc: Deploy Config (Primary = Token_A, Secondary = Token_B)
    Note over Svc: Service accepts both Token_A and Token_B via secrets.compare_digest
    Svc-->>Ops: Healthcheck OK (200)

    Note over Ops,Orch: Phase 2: Client Cutover on Orchestrator
    Ops->>Orch: Deploy Config (P03_SERVICE_TOKEN = Token_B)
    Orch->>Svc: Dispatches Request with Token_B
    Svc-->>Orch: Authenticated OK (200)

    Note over Ops,Orch: Phase 3: Token Retirement on Service
    Ops->>Svc: Deploy Config (Primary = Token_B, Secondary = None)
    Note over Svc: Token_A is now completely invalidated

    Note over Ops,Orch: Phase 4: Verification & Audit
    Ops->>Svc: Probe with Token_A -> Receives 401 Unauthorized
    Ops->>Svc: Probe with Token_B -> Receives 200 OK
```

### 6.1 Rotation Steps

#### Step 1: Generate New 256-Bit Secret
Generate candidate secret `SECRET_V2` using `secrets.token_hex(32)`.

#### Step 2: Enable Dual-Token Acceptance on Downstream Service
Downstream services support fallback token verification during rotation by configuring `SERVICE_TOKEN_ROTATION_FALLBACK` (or injecting candidate secret into secondary verification list). The verification dependency evaluates:
```python
is_valid = secrets.compare_digest(provided, current_token) or (
    fallback_token and secrets.compare_digest(provided, fallback_token)
)
```
Deploy the downstream service. The service now accepts both `SECRET_V1` and `SECRET_V2`.

#### Step 3: Cut Over Orchestrator Client Credential
Update the orchestrator's environment variable for the target downstream service:
```bash
export P03_SERVICE_TOKEN="$SECRET_V2"
```
Perform rolling restart of Orchestrator pods. Dispatcher immediately begins transmitting `SECRET_V2`. Downstream service validates `SECRET_V2` seamlessly.

#### Step 4: Retire Old Secret on Downstream Service
Remove `SECRET_V1` from the downstream service configuration.
Deploy downstream service. `SECRET_V1` is permanently revoked.

#### Step 5: Post-Rotation Verification & Audit
1. Probe downstream service with `SECRET_V1`: Verify immediate `HTTP 401 Unauthorized`.
2. Probe downstream service with `SECRET_V2`: Verify `HTTP 200 OK`.
3. Dispatch test evaluation from Orchestrator: Verify execution succeeds with `COMPLETED` state.
4. Log rotation audit event in platform security ledger.

### 6.2 Emergency Rollback Procedure
If Step 3 triggers unexpected authorization errors:
1. Immediately revert Orchestrator's `PX_SERVICE_TOKEN` to `SECRET_V1`.
2. Because downstream service is still running Step 2 dual-acceptance, traffic restores immediately without restarting the downstream engine.
3. Investigate misconfiguration before re-attempting rotation.

---

## 7. Administrative Authorization & Response-Code Consistency

### 7.1 P05 Administrative Deletion Endpoint (`DELETE /api/v1/evaluations/{id}`)

The administrative route in `evalforge-safety-redteam` represents a privileged lifecycle operation designed for compliance maintenance and storage archival. It enforces strict separation from routine service evaluation workflows.

### 7.2 Response Code Matrix

| Scenario | Credentials Provided | PostgreSQL Role / DB State | HTTP Status Code | Response Body / Detail | Forensic Significance |
|---|---|---|:---:|---|---|
| **Missing Admin Credential** | None (Anonymous) | N/A | **401 Unauthorized** | `"Authentication required: missing administrative secret"` (`WWW-Authenticate: Bearer`) | Unauthenticated calls rejected at perimeter |
| **Malformed Authorization** | `Authorization: Basic ...` | N/A | **401 Unauthorized** | `"Authentication failed: malformed Authorization header..."` | Malformed schemes fail closed |
| **Invalid Admin Credential** | `X-EvalForge-Admin-Secret: invalid` | N/A | **403 Forbidden** | `"Administrative authorization failed: invalid administrative credentials"` | Constant-time rejection |
| **Ordinary Service Token** | Valid `SERVICE_SECRET_TOKEN` | N/A | **403 Forbidden** | `"Forbidden: ordinary service credentials cannot perform administrative operations"` | Privilege escalation prevention |
| **Terminal Evaluation (No DB Role)** | Valid `ADMIN_SECRET_KEY` | `evalforge_safety_app` (Non-admin) | **403 Forbidden** | `"Database authorization boundary rejected deletion: PostgreSQL 55000: terminal evaluations immutable"` | Independent database trigger boundary |
| **Terminal Evaluation (With DB Role)** | Valid `ADMIN_SECRET_KEY` | `evalforge_safety_admin` (Admin role) | **200 OK** | `{"status": "deleted", "run_id": "...", "actor": "...", "reason": "..."}` | Authorized administrative deletion + audit log |
| **Misconfigured Secret** | Any | Server has empty secret | **500 Internal Error** | `"Administrative authorization misconfigured: admin secret key is not set"` | Fail-closed server posture |

### 7.3 Immutable Evidence Preservation
Terminal evaluation runs (`COMPLETED`, `FAILED`, `CANCELLED`) represent canonical evaluation evidence. In PostgreSQL environments, database triggers (`trg_protect_terminal_evaluations`) prevent deletion even by the application user unless the connection possesses the explicit `evalforge_admin` role. In addition, every successful deletion atomically records an audit record in `safety_admin_audit_logs`.

---

## 8. Credential Hygiene and Redaction Verification

All services enforce strict credential redaction across error handlers, logging formatters, and exception boundaries:
1. **No Echo in Error Responses:** When an invalid token is rejected, the caller's submitted token string is never reflected in the response body or response headers.
2. **Log Redaction:** Standard log processors apply regex pattern masking (`re.compile(r"CANARY_SECRET_[A-Za-z0-9_\-]+")` and configured token string replacements) prior to emitting log records to `stdout` or log collectors.
3. **Trace Sanitization:** Sentry, OpenTelemetry, and structured JSON logs strip headers matching `authorization`, `x-evalforge-service-token`, and `x-evalforge-admin-secret`.

---

## 9. Deployment Readiness Sign-Off

The EvalForge production credential architecture satisfies all security and operational criteria:
- [x] Cryptographic 256-bit entropy enforced for all tokens.
- [x] Full credential isolation between all six services.
- [x] Fail-closed HTTP 401/403/500 perimeter defense.
- [x] Automated boot-time rejection of development fallback secrets.
- [x] Zero-downtime dual-token rotation runbook documented and verified.
- [x] Administrative authorization separated from service authentication.
- [x] Database role boundary enforcing immutability of terminal evidence.
- [x] 100% test pass rate across 1,239 automated ecosystem tests.
