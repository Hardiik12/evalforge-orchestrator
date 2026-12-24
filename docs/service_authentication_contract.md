# EvalForge — Service Authentication Contract

**Document Reference:** `docs/service_authentication_contract.md`  
**Phase:** 5.5D Five-Service Authentication Enforcement & Security Hardening  
**Target Repositories:** All 6 EvalForge Repositories (P01, P02, P03, P04, P05, Orchestrator)  
**Status:** Approved Standard v1.0.0  

---

## 1. Specification Overview

The EvalForge ecosystem comprises five independent evaluation engines coordinated by a central orchestrator. To guarantee zero-trust service boundary integrity without sacrificing loose coupling or language/framework autonomy, all inter-service HTTP requests adhere to this canonical Service Authentication Contract.

---

## 2. Header Specification

Clients transmitting evaluation requests or administrative commands MUST supply the configured service authentication token via one of two supported headers:

### 2.1 Primary Header: `X-EvalForge-Service-Token`
```http
X-EvalForge-Service-Token: <token_string>
```

### 2.2 Standard Header: `Authorization: Bearer <token_string>`
```http
Authorization: Bearer <token_string>
```

### 2.3 Evaluation Order & Resolution
Downstream services check the incoming headers in the following priority:
1. `X-EvalForge-Service-Token` (if present and non-empty, evaluated directly).
2. `Authorization: Bearer <token>` (if `X-EvalForge-Service-Token` is absent, parsed for standard `Bearer ` scheme).
3. If neither header is present, authentication fails immediately.

---

## 3. HTTP Status Codes & Responses

Downstream services MUST return exact status codes and headers in compliance with the following protocol:

| Condition | HTTP Status | Response Header | Body Detail |
|---|:---:|---|---|
| Missing token header | `401 Unauthorized` | `WWW-Authenticate: Bearer` | `{"detail": "Authentication required: missing service authentication token"}` |
| Invalid / mismatch token | `401 Unauthorized` | `WWW-Authenticate: Bearer` | `{"detail": "Invalid service authentication token"}` |
| Malformed Bearer header | `401 Unauthorized` | `WWW-Authenticate: Bearer` | `{"detail": "Invalid Authorization header format. Expected 'Bearer <token>'"}` |
| Insufficient role / Admin boundary violation | `403 Forbidden` | — | `{"detail": "Forbidden: administrative privileges required"}` |
| Service token unset / empty on server | `500 Internal Server Error` | — | `{"detail": "Service authentication misconfigured: service token not set"}` |
| Valid token | `200 OK` / `201 Created` | — | Expected endpoint payload |

---

## 4. Cryptographic Validation Standard

All service token comparisons MUST use constant-time comparison to protect against timing analysis attacks:

```python
import secrets

def is_valid_token(provided_token: str, expected_token: str) -> bool:
    if not provided_token or not expected_token:
        return False
    return secrets.compare_digest(provided_token, expected_token)
```

Direct string equality (`==`) or prefix slicing is strictly prohibited.

---

## 5. Fail-Closed Security Policy

In accordance with fail-closed security design principles:
1. If the server-side environment variable is empty, unset, or whitespace-only, the service dependency MUST raise `HTTPException(500, detail="Service authentication misconfigured: service token not set")`.
2. Under no circumstance may an unconfigured or misconfigured service fall back to an open, unauthenticated state.
3. Tokens MUST NEVER be logged in application logs, database traces, or exception messages.

---

## 6. Public Route Whitelist

Operational liveness and readiness probes MUST remain accessible without credentials to prevent Kubernetes or Docker health monitors from triggering false restarts:

- `GET /health`
- `GET /ready`
- `GET /api/v1/health`
- `GET /api/v1/ready`

All other endpoints (including all POST, PUT, DELETE, and business GET endpoints) MUST be protected by the `verify_service_token` dependency.

---

## 7. Administrative Boundary Separation

Where a service exposes destructive administrative capabilities (such as P05's `DELETE /api/v1/evaluations/{id}`), an ordinary service token MUST NOT grant administrative execution:
- Ordinary service tokens presented on administrative routes return `HTTP 403 Forbidden`.
- Administrative requests MUST supply `X-EvalForge-Admin-Secret` along with audit headers `X-Actor` and `X-Reason`.
- Administrative actions are recorded in an append-only audit ledger (`safety_admin_audit_logs`).

