"""Base resilient HTTP client for EvalForge service integrations."""

import asyncio
import random
from typing import Any

import httpx

from app.core.logging import logger


class ServiceClientError(Exception):
    """Base exception for inter-service communication failures."""

    def __init__(self, message: str, status_code: int | None = None, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class ServiceConnectionError(ServiceClientError):
    """Raised when network connection cannot be established (ConnectTimeout / ConnectionRefused)."""
    pass


class ServiceTimeoutError(ServiceClientError):
    """Raised when downstream service times out during read / response processing."""
    pass


class ServiceResponseError(ServiceClientError):
    """Raised when downstream service returns an HTTP 4xx or 5xx error."""
    pass


class ServiceAuthenticationError(ServiceResponseError):
    """Raised when downstream service rejects credentials with HTTP 401 Unauthorized or 403 Forbidden.

    Authentication errors are strictly non-retryable and must never expose secrets or credentials in logs.
    """
    pass


class BaseServiceClient:
    """Abstract HTTP client with connection pooling, retry policies, and correlation headers."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        service_token: str = "dev_secret_token_123",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.service_token = service_token
        self.transport = transport
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(self.timeout_seconds, connect=10.0),
                transport=self.transport,
                trust_env=False,
                headers={
                    "X-Originating-Service": "evalforge-orchestrator",
                    "X-EvalForge-Service-Token": self.service_token,
                    "Accept": "application/json",
                },
            )
        return self._client

    async def close(self) -> None:
        """Close client connection pool."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    def _build_headers(
        self,
        evaluation_run_id: str | None = None,
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {}
        if evaluation_run_id:
            headers["X-Evaluation-Run-ID"] = evaluation_run_id
        if correlation_id:
            headers["X-Correlation-ID"] = correlation_id
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if extra_headers:
            headers.update(extra_headers)
        return headers

    async def request(
        self,
        method: str,
        path: str,
        json: Any = None,
        params: dict[str, Any] | None = None,
        evaluation_run_id: str | None = None,
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
        is_retryable: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Execute HTTP request with error handling and selective retries."""
        client = self._get_client()
        headers = self._build_headers(
            evaluation_run_id=evaluation_run_id,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
            extra_headers=extra_headers,
        )

        url = path if path.startswith("/") else f"/{path}"
        attempts = 0
        max_attempts = 1 + (self.max_retries if is_retryable else 0)

        while attempts < max_attempts:
            attempts += 1
            try:
                response = await client.request(
                    method=method,
                    url=url,
                    json=json,
                    params=params,
                    headers=headers,
                )
                if response.status_code in (401, 403):
                    # Never retry authentication or authorization failures
                    # Do not include sensitive request headers or credentials in exception message
                    logger.error(
                        "Authentication/authorization failure from downstream service %s%s: HTTP %d",
                        self.base_url, url, response.status_code,
                    )
                    raise ServiceAuthenticationError(
                        f"Authentication failure calling downstream service {self.base_url}{url}: HTTP {response.status_code}",
                        status_code=response.status_code,
                        details={"status_code": response.status_code, "url": f"{self.base_url}{url}"},
                    )
                if response.status_code >= 500:
                    if is_retryable and attempts < max_attempts:
                        delay = (0.5 * (2 ** (attempts - 1))) + random.uniform(0.05, 0.2)
                        logger.warning(
                            "Transient %d from %s%s (attempt %d/%d). Retrying in %.2fs",
                            response.status_code, self.base_url, url, attempts, max_attempts, delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    raise ServiceResponseError(
                        f"Downstream service returned HTTP {response.status_code}: {response.text[:200]}",
                        status_code=response.status_code,
                        details={"body": response.text[:500]},
                    )
                if response.status_code >= 400:
                    raise ServiceResponseError(
                        f"Downstream client error HTTP {response.status_code}: {response.text[:200]}",
                        status_code=response.status_code,
                        details={"body": response.text[:500]},
                    )
                return response

            except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
                if is_retryable and attempts < max_attempts:
                    delay = (0.5 * (2 ** (attempts - 1))) + random.uniform(0.05, 0.2)
                    logger.warning(
                        "Connection failure connecting to %s%s: %s (attempt %d/%d). Retrying...",
                        self.base_url, url, exc, attempts, max_attempts,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise ServiceConnectionError(
                    f"Failed to connect to downstream service at {self.base_url}{url}: {exc}",
                    details={"error": str(exc)},
                ) from exc

            except httpx.ReadTimeout as exc:
                # ReadTimeout on POST is non-retryable by default to prevent duplicate execution
                raise ServiceTimeoutError(
                    f"Read timeout after {self.timeout_seconds}s waiting for {self.base_url}{url}: {exc}",
                    details={"timeout": self.timeout_seconds, "ambiguous_outcome": True},
                ) from exc

            except httpx.RequestError as exc:
                raise ServiceClientError(
                    f"Unexpected HTTP request error communicating with {self.base_url}{url}: {exc}",
                    details={"error": str(exc)},
                ) from exc

        raise ServiceClientError(f"Request to {self.base_url}{url} failed after {max_attempts} attempts")
