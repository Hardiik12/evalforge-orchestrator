# EvalForge — Security Configuration & Secret Rotation Guide

**Document Reference:** `docs/security_configuration_and_secret_rotation.md`  
**Phase:** 5.5D.2 Historical Regression Reconciliation & Production Credential Readiness  
**Target Audience:** DevOps, Security Operations, and Site Reliability Engineers  
**Status:** Production Standard v1.2.0 (Canonical)  
**Date:** November 24, 2026  

---

## 1. Overview & Security Model

EvalForge uses an HMAC-grade pre-shared key (PSK) architecture for inter-service communication between the central Orchestrator and downstream evaluation engines (P01–P05). Additionally, Project 05 requires a separate administrative secret for destructive lifecycle actions.

This guide defines:
1. Environment variable configuration across all six repositories.
2. Fine-grained per-service credential overrides for complete isolation.
3. Boot-time production validation and fail-closed security enforcement.
4. Secret generation standards.
5. Zero-downtime secret rotation procedures (for both shared and per-service models).
6. Administrative authorization rules and response code consistency.
7. Monitoring, logging hygiene, and incident response.

---

## 2. Environment Variable Configuration Matrix

All services use Pydantic `BaseSettings` configured with `AliasChoices` to allow unified ecosystem-wide configuration or fine-grained per-service overrides.

### 2.1 Downstream Services (P01–P05)
| Service | Setting Attribute | Supported Environment Variable Names (In Precedence Order) | Default (Development Only) | Purpose |
|---|---|---|---|---|
| **P01 RAG** | `settings.service_token` | `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN`, `P01_SERVICE_TOKEN`, `SERVICE_SECRET_TOKEN` | `dev_secret_token_123` | Validates inbound calls from Orchestrator |
| **P01 to P02** | `settings.verification_service_token` | `VERIFICATION_SERVICE_TOKEN`, `P02_SERVICE_TOKEN`, `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN` | `None` (falls back to `service_token`) | Outbound authentication when P01 calls P02 |
| **P02 Hallucination** | `settings.service_token` | `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN`, `P02_SERVICE_TOKEN`, `SERVICE_SECRET_TOKEN` | `dev_secret_token_123` | Validates inbound calls from Orchestrator or P01 |
| **P03 Judge** | `settings.SERVICE_TOKEN` | `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN`, `P03_SERVICE_TOKEN`, `SERVICE_SECRET_TOKEN` | `dev_secret_token_123` | Validates inbound calls from Orchestrator |
| **P04 Prompt** | `settings.SERVICE_TOKEN` | `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN`, `P04_SERVICE_TOKEN`, `SERVICE_SECRET_TOKEN` | `dev_secret_token_123` | Validates inbound calls from Orchestrator |
| **P05 Safety** | `settings.SERVICE_SECRET_TOKEN` | `SERVICE_SECRET_TOKEN`, `EVALFORGE_SERVICE_TOKEN`, `P05_SERVICE_TOKEN` | `dev_secret_token_123` | Validates inbound evaluation calls |
| **P05 Admin** | `settings.ADMIN_SECRET_KEY` | `ADMIN_SECRET_KEY`, `EVALFORGE_ADMIN_SECRET`, `P05_ADMIN_SECRET` | `evalforge-admin-secret-key-prod` (dev only) | Authorizes destructive deletion routes |

### 2.2 Central Orchestrator
| Setting Attribute | Supported Environment Variable Names | Default | Purpose |
|---|---|---|---|
| `settings.SERVICE_SECRET_TOKEN` | `SERVICE_SECRET_TOKEN`, `SERVICE_TOKEN`, `EVALFORGE_SERVICE_TOKEN` | `dev_secret_token_123` | Default fallback secret for all downstream clients |
| `settings.P01_SERVICE_TOKEN` | `P01_SERVICE_TOKEN` | `None` (falls back to `SERVICE_SECRET_TOKEN`) | Outbound token for P01 RAG client |
| `settings.P02_SERVICE_TOKEN` | `P02_SERVICE_TOKEN` | `None` (falls back to `SERVICE_SECRET_TOKEN`) | Outbound token for P02 Hallucination client |
| `settings.P03_SERVICE_TOKEN` | `P03_SERVICE_TOKEN` | `None` (falls back to `SERVICE_SECRET_TOKEN`) | Outbound token for P03 Judge client |
| `settings.P04_SERVICE_TOKEN` | `P04_SERVICE_TOKEN` | `None` (falls back to `SERVICE_SECRET_TOKEN`) | Outbound token for P04 Prompt client |
| `settings.P05_SERVICE_TOKEN` | `P05_SERVICE_TOKEN` | `None` (falls back to `SERVICE_SECRET_TOKEN`) | Outbound token for P05 Safety client |
| `settings.ADMIN_SECRET_KEY` | `ADMIN_SECRET_KEY`, `EVALFORGE_ADMIN_SECRET` | `dev_admin_secret_456` | Outbound administrative secret for P05 maintenance |

---

## 3. Boot-Time Production Validation & Fail-Closed Enforcement

> [!CAUTION]
> In production environments (`ENVIRONMENT=production` or `app_env=production`), default fallback secrets are strictly prohibited. 

All six services incorporate automated Pydantic `@model_validator(mode="after")` hooks that reject development secrets during initialization:
1. **Rejection of Insecure Fallbacks:** Any occurrence of `dev_secret_token_123`, `evalforge-admin-secret-key-prod`, `default_secret`, `secret`, `password`, or whitespace raises a `ValidationError` immediately, preventing container startup.
2. **Missing Token Fail-Closed:** If server tokens are unset or empty, `verify_service_token` returns `HTTP 500 Internal Server Error` with `{"detail": "Service authentication misconfigured: service token is not set"}`.
3. **P05 Secret Separation:** `SERVICE_SECRET_TOKEN` and `ADMIN_SECRET_KEY` must never be identical. If identical values are configured, initialization is aborted.

---

## 4. Secret Generation Standards

Tokens MUST be generated using an OS-level Cryptographically Secure Pseudo-Random Number Generator (CSPRNG):

```bash
# Generate 256-bit Service Token (URL-safe base64, 43 characters)
python3 -c "import secrets; print(secrets.token_urlsafe(32))"

# Or generate 64-character hexadecimal token (256 bits entropy)
python3 -c "import secrets; print(secrets.token_hex(32))"

# Or using OpenSSL
openssl rand -hex 32
```

**Requirements:**
- Minimum entropy: 256 bits (32 bytes).
- Prohibited: Dictionary words, predictable timestamps, or user passwords.

---

## 5. Zero-Downtime Secret Rotation Procedure

In production environments, secret rotation must not disrupt in-flight evaluation pipelines.

### 5.1 Granular Per-Service Rotation (Recommended)
Rotating a single service's secret (e.g. P03) without affecting other services:

1. **Step 1: Generate New Secret:** Generate `TOKEN_P03_NEW` via CSPRNG.
2. **Step 2: Dual-Token Support in P03:** Temporarily deploy P03 configured with dual-token acceptance in verification dependency (`TOKEN_P03_CURRENT` and `TOKEN_P03_NEW`).
3. **Step 3: Update Orchestrator:** Update Orchestrator's `P03_SERVICE_TOKEN=TOKEN_P03_NEW` and reload pods. Orchestrator now authenticates to P03 using the new secret.
4. **Step 4: Retire Old Secret:** Remove `TOKEN_P03_CURRENT` from P03 configuration, locking `P03_SERVICE_TOKEN=TOKEN_P03_NEW`.
5. **Step 5: Verify:** Execute a targeted P03 evaluation run (`POST /api/v1/evaluations` $\implies$ `POST /execute`) to verify clearance. Old token now receives `HTTP 401 Unauthorized`.

### 5.2 Emergency Rollback Procedure
If Step 3 triggers unexpected authorization errors:
1. Immediately revert Orchestrator's `PX_SERVICE_TOKEN` to the previous secret.
2. Traffic restores immediately without downstream restart because the downstream service maintains dual-acceptance during cutover.

---

## 6. Administrative Authorization & Response-Code Consistency

For privileged administrative routes (specifically `DELETE /api/v1/evaluations/{id}` in P05):
- **Missing Administrative Credential:** `HTTP 401 Unauthorized` (`WWW-Authenticate: Bearer`).
- **Malformed Authorization Header:** `HTTP 401 Unauthorized`.
- **Ordinary Service Token on Admin Route:** `HTTP 403 Forbidden` (`"Forbidden: ordinary service credentials cannot perform administrative operations"`).
- **Invalid Administrative Credential:** `HTTP 403 Forbidden` (`"Administrative authorization failed: invalid administrative credentials"`).
- **Terminal Evaluation Deletion Without Database Role:** `HTTP 403 Forbidden` (`"Database authorization boundary rejected deletion: PostgreSQL 55000: terminal evaluations immutable"`).
- **Authorized Deletion With Database Role:** `HTTP 200 OK` + atomic audit record in `safety_admin_audit_logs`.

---

## 7. Security Logging & Incident Monitoring

1. **Token Masking:** No logging statement may output token values. All logs and error handlers sanitize tokens and canaries before output.
2. **Alert Thresholds:**
   - 5 consecutive HTTP 401s on any service within 1 minute indicates secret mismatch or rotation desynchronization $\implies$ Alert P1.
   - Any HTTP 500 resulting from unconfigured service tokens triggers immediate configuration alarm $\implies$ Alert P0.
