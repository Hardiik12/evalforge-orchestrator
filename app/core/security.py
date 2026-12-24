"""Security utilities, token redaction, and HMAC inter-service verification."""

import hashlib
import hmac
import re
from typing import Any

# Sensitive token patterns (API keys, bearer tokens)
_SECRET_PATTERNS = [
    re.compile(r"sk-[a-zA-Z0-9]{20,64}"),
    re.compile(r"ghp_[a-zA-Z0-9]{36}"),
    re.compile(r"Bearer\s+[a-zA-Z0-9\-\._~\+\/]+=*", re.IGNORECASE),
    re.compile(r"password\s*[:=]\s*['\"][^'\"]+['\"]", re.IGNORECASE),
]


def redact_sensitive_string(text: str) -> str:
    """Mask known sensitive patterns from logs and persisted artifacts."""
    if not text:
        return text
    sanitized = text
    for pattern in _SECRET_PATTERNS:
        sanitized = pattern.sub("[REDACTED_SECRET]", sanitized)
    return sanitized


def redact_sensitive_payload(obj: Any) -> Any:
    """Recursively redact dictionary and list structures."""
    if isinstance(obj, str):
        return redact_sensitive_string(obj)
    if isinstance(obj, dict):
        return {k: redact_sensitive_payload(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_sensitive_payload(item) for item in obj]
    return obj


def compute_payload_hash(canonical_json_str: str) -> str:
    """Compute deterministic SHA-256 hash of canonical JSON string."""
    return hashlib.sha256(canonical_json_str.encode("utf-8")).hexdigest()


def verify_service_token(provided_token: str | None, expected_token: str) -> bool:
    """Constant-time token verification for inter-service communication."""
    if not provided_token or not expected_token:
        return False
    return hmac.compare_digest(provided_token, expected_token)

