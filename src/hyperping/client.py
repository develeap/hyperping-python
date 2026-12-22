"""Hyperping API client with retry logic and error handling.

This module provides the main :class:`HyperpingClient` class along with
configuration dataclasses for retry behavior.

Circuit-breaker types (``CircuitBreaker``, ``CircuitBreakerConfig``,
``CircuitState``, ``DEFAULT_CIRCUIT_BREAKER_CONFIG``) are defined in
:mod:`hyperping._circuit_breaker` and re-exported here for backward compat.
"""

import logging
import random
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx2 as httpx
from pydantic import SecretStr

from hyperping._circuit_breaker import (
    DEFAULT_CIRCUIT_BREAKER_CONFIG,
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitState,
)
from hyperping._healthchecks_mixin import HealthchecksMixin
from hyperping._incidents_mixin import IncidentsMixin
from hyperping._internals import (
    DEFAULT_USER_AGENT,
    RETRY_AFTER_MAX,
    may_retry,
    sanitize_for_log,
    validate_base_url,
)
from hyperping._maintenance_mixin import MaintenanceMixin
from hyperping._monitors_mixin import MonitorsMixin
from hyperping._otel import get_tracer, record_error, start_request_span
from hyperping._outages_mixin import OutagesMixin
from hyperping._statuspages_mixin import StatusPagesMixin
from hyperping._utils import DEFAULT_MAX_PAGES
from hyperping.endpoints import API_BASE, Endpoint
from hyperping.exceptions import (
    HyperpingAPIError,
    HyperpingAuthError,
    HyperpingNotFoundError,
    HyperpingRateLimitError,
    HyperpingValidationError,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetryConfig:
    """Configuration for retry behavior.

    ``retry_non_idempotent`` is an explicit opt-in. By default POST/PATCH are
    only retried when the request provably never reached the server (connect
    errors) or was rejected before processing (429), so a timeout or 5xx after
    a server-side commit cannot create duplicate monitors or incidents.
    """

    max_retries: int = 3
    initial_delay: float = 1.0
    max_delay: float = 30.0
    backoff_factor: float = 2.0
    retry_on_status: tuple[int, ...] = (429, 500, 502, 503, 504)
    retry_non_idempotent: bool = False


DEFAULT_RETRY_CONFIG = RetryConfig()
# Upper bound on the per-endpoint breaker dict. A pathological breaker_key_fn
# (UUIDs, full query strings, etc.) would otherwise let this dict grow without
# bound and leak memory in long-running processes; once the cap is reached
# the least-recently-used key is evicted.
_ENDPOINT_BREAKERS_MAX = 1024
# intentionally internal; not in __all__; exported from _circuit_breaker counterpart
# DEFAULT_CIRCUIT_BREAKER_CONFIG is exported from _circuit_breaker (M7)


class HyperpingClient(
    MonitorsMixin,
    IncidentsMixin,
    MaintenanceMixin,
    OutagesMixin,
    StatusPagesMixin,
    HealthchecksMixin,
):
    """Client for interacting with Hyperping API.

    Handles authentication, retry logic, and error mapping.

    Example:
        >>> client = HyperpingClient(api_key="sk_xxx")
        >>> monitors = client.list_monitors()
        >>> for m in monitors:
        ...     print(f"{m.name}: {'down' if m.down else 'up'}")
    """

    DEFAULT_BASE_URL = API_BASE  # https://api.hyperping.io
    DEFAULT_TIMEOUT = 30.0

    def __init__(
        self,
        api_key: str | SecretStr,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        retry_config: RetryConfig | None = None,
        circuit_breaker_config: CircuitBreakerConfig | None = None,
        user_agent: str | None = None,
        per_endpoint_circuit_breaker: bool = False,
        breaker_key_fn: Callable[[str], str] | None = None,
        allow_insecure: bool = False,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> None:
        """Initialize the Hyperping API client.

        Args:
            api_key: Hyperping API key (starts with ``sk_``). Accepts a plain
                string or a :class:`pydantic.SecretStr`.
            base_url: Override the default API base URL
                (``https://api.hyperping.io``).
            timeout: HTTP request timeout in seconds.
            retry_config: Retry behaviour configuration. Pass ``None`` for
                defaults (3 retries, exponential backoff).
            circuit_breaker_config: Circuit breaker configuration. Pass ``None``
                for defaults (5-failure threshold, 60 s recovery). When
                ``per_endpoint_circuit_breaker`` is ``True`` this same config
                is applied to every per-path breaker.
            user_agent: Custom ``User-Agent`` header value. Defaults to
                ``hyperping-python/<version>``.
            per_endpoint_circuit_breaker: When ``True``, maintain an independent
                breaker per *endpoint* so a single flaky endpoint does not
                block traffic to healthy ones. By default the breaker key is
                the matching :class:`~hyperping.endpoints.Endpoint` prefix:
                ``/v1/monitors``, ``/v1/monitors/{uuid}`` and
                ``/v1/monitors/{uuid}/anything`` all share one breaker keyed
                on ``/v1/monitors``. This keeps the breaker set bounded
                (one per Endpoint) instead of growing per resource UUID.
                Default ``False`` preserves the original single-shared-breaker
                behaviour.
            breaker_key_fn: Override the default endpoint-prefix bucketing.
                Receives the request path (with query/fragment intact) and
                must return the breaker key. Use this if you want different
                granularity (e.g. one breaker per resource UUID, or a single
                breaker for all monitor sub-paths). Ignored unless
                ``per_endpoint_circuit_breaker`` is ``True``. *Caller is
                responsible for keeping the key set bounded.*
            max_pages: Maximum pages fetched by auto-paginating list methods
                before :class:`HyperpingAPIError` is raised (guards against an
                API that never stops reporting ``hasNextPage``).
        """
        raw_key = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not raw_key or not raw_key.strip():
            raise ValueError("api_key must be a non-empty string")
        self._api_key = SecretStr(raw_key) if isinstance(api_key, str) else api_key
        self.base_url = validate_base_url(
            base_url or self.DEFAULT_BASE_URL,
            allow_insecure=allow_insecure,
        )
        if not isinstance(max_pages, int) or isinstance(max_pages, bool) or max_pages < 1:
            raise ValueError("max_pages must be an integer >= 1")
        self.max_pages = max_pages
        self.timeout = timeout
        self.retry_config = retry_config or DEFAULT_RETRY_CONFIG
        self._circuit_breaker_config = circuit_breaker_config
        self._circuit_breaker = CircuitBreaker(circuit_breaker_config)
        self._per_endpoint_circuit_breaker = per_endpoint_circuit_breaker
        self._breaker_key_fn = breaker_key_fn
        self._endpoint_breakers: OrderedDict[str, CircuitBreaker] = OrderedDict()
        self._endpoint_breakers_lock = threading.Lock()

        self._client = httpx.Client(
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {self._api_key.get_secret_value()}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": user_agent or DEFAULT_USER_AGENT,
            },
            timeout=self.timeout,
        )
        self._tracer = get_tracer()

    def __repr__(self) -> str:
        return f"HyperpingClient(base_url={self.base_url!r})"

    def close(self) -> None:
        """Close the HTTP client."""
        self._client.close()

    def __enter__(self) -> "HyperpingClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    @property
    def circuit_breaker(self) -> CircuitBreaker:
        """Access the (shared) circuit breaker state (for monitoring).

        In per-endpoint mode this returns the original shared breaker, kept
        for backward compatibility; the per-path breakers are exposed via
        :meth:`circuit_breaker_state_for`.
        """
        return self._circuit_breaker

    def _resolve_breaker_key(self, path: str) -> str:
        """Map a request path to its circuit-breaker key.

        Default bucketing strips query/fragment and collapses the path under
        the longest matching :class:`Endpoint` prefix, so every sub-resource
        under an endpoint shares the parent's breaker. When the caller passes
        a custom ``breaker_key_fn`` it wins outright.
        """
        if self._breaker_key_fn is not None:
            return self._breaker_key_fn(path)
        pure = urlsplit(path).path
        for ep in Endpoint:
            ep_value = ep.value
            if pure == ep_value or pure.startswith(ep_value + "/"):
                return ep_value
        return pure

    def _breaker_for(self, path: str) -> CircuitBreaker:
        """Return the breaker that governs ``path``.

        In default mode this is always the shared breaker; in per-endpoint
        mode each canonical key gets its own :class:`CircuitBreaker` lazily.
        """
        if not self._per_endpoint_circuit_breaker:
            return self._circuit_breaker
        key = self._resolve_breaker_key(path)
        # threading.Lock here (not asyncio.Lock) is intentional: it lets the
        # same per-endpoint logic serve both the sync and async clients
        # without forcing an `async` accessor, and it correctly serialises
        # access if the async client is driven from multiple OS threads
        # (e.g. via run_in_executor).
        with self._endpoint_breakers_lock:
            breaker = self._endpoint_breakers.get(key)
            if breaker is None:
                breaker = CircuitBreaker(self._circuit_breaker_config)
                self._endpoint_breakers[key] = breaker
                # Evict the least-recently-used breaker once the cap is hit
                # so a pathological breaker_key_fn cannot leak memory.
                while len(self._endpoint_breakers) > _ENDPOINT_BREAKERS_MAX:
                    self._endpoint_breakers.popitem(last=False)
            else:
                # Touch the key to keep LRU ordering meaningful.
                self._endpoint_breakers.move_to_end(key)
            return breaker

    def circuit_breaker_state_for(self, path: str) -> CircuitState:
        """Return the circuit state of the breaker governing ``path``.

        In per-endpoint mode the path is canonicalised the same way as during
        a request (default endpoint-prefix bucketing, or ``breaker_key_fn``
        if set); untouched buckets report :attr:`CircuitState.CLOSED` without
        allocating a breaker. In the default single-breaker mode the shared
        breaker's state is returned for any path, so this method is always
        safe to call regardless of the flag.
        """
        if not self._per_endpoint_circuit_breaker:
            return self._circuit_breaker.state
        key = self._resolve_breaker_key(path)
        with self._endpoint_breakers_lock:
            breaker = self._endpoint_breakers.get(key)
        return breaker.state if breaker is not None else CircuitState.CLOSED

    def _circuit_open_message(self, breaker: CircuitBreaker, path: str) -> str:
        """Build the error message raised when a request is rejected by an OPEN breaker."""
        if self._per_endpoint_circuit_breaker:
            key = self._resolve_breaker_key(path)
            return (
                f"Circuit breaker OPEN for {key!r} - API calls to this endpoint suspended. "
                f"Consecutive failures: {breaker.failure_count}. "
                f"Will recover after {breaker.recovery_timeout}s."
            )
        return (
            f"Circuit breaker OPEN - API calls suspended. "
            f"Consecutive failures: {breaker.failure_count}. "
            f"Will recover after {breaker.recovery_timeout}s."
        )

    # ==================== Error Handling ====================

    def _parse_error_body(self, response: httpx.Response) -> dict[str, Any]:
        """Parse the JSON body from an error response.

        Falls back to a plain-text envelope when the body is not valid JSON.
        Note: the returned dict may be attached to exception objects and
        forwarded to caller observability stacks. For :class:`HyperpingAuthError`
        specifically, ``response_body`` is omitted to prevent credential leakage
        through tracing/logging pipelines (H10).
        """
        try:
            return response.json()  # type: ignore[no-any-return]
        except (ValueError, httpx.DecodingError):  # H9: narrow bare except
            return {"error": response.text or "Unknown error"}

    def _parse_retry_after(self, response: httpx.Response) -> int | None:
        """Extract and parse the ``Retry-After`` header value.

        Only the *delta-seconds* form of the header (RFC 7231 section 7.1.3)
        is parsed. The *HTTP-date* form is intentionally not supported here:
        the Hyperping API has never emitted it, and rolling our own
        ``parsedate_to_datetime`` call would add an attack surface (untrusted
        date strings) for no observed benefit. A future server that starts
        emitting HTTP-date will fall through to the exponential-backoff path
        rather than crashing the client.

        Returns:
            Integer seconds, or ``None`` if the header is absent or not a
            valid integer delta.
        """
        retry_after = response.headers.get("Retry-After")
        if not retry_after:
            return None
        try:
            return int(retry_after)
        except ValueError:
            return None

    def _handle_response_error(self, response: httpx.Response) -> None:
        """Map HTTP errors to typed exceptions.

        Extracts ``x-request-id`` from response headers when present and
        attaches it to the raised exception for diagnostic context.

        Args:
            response: The HTTP response with a 4xx or 5xx status code.

        Raises:
            HyperpingAuthError: On 401 or 403.
            HyperpingNotFoundError: On 404.
            HyperpingRateLimitError: On 429.
            HyperpingValidationError: On 400 or 422.
            HyperpingAPIError: On all other error status codes.
        """
        status = response.status_code
        request_id = response.headers.get("x-request-id")
        body = self._parse_error_body(response)
        error_msg = body.get("error") or body.get("message") or f"HTTP {status}"

        if status in (401, 403):
            # H10: omit response_body for auth errors to prevent credential leakage
            raise HyperpingAuthError(
                message=f"Authentication failed: {error_msg}",
                status_code=status,
                response_body=None,
                request_id=request_id,
            )
        if status == 404:
            raise HyperpingNotFoundError(
                message=f"Resource not found: {error_msg}",
                status_code=status,
                response_body=body,
                request_id=request_id,
            )
        if status == 429:
            raise HyperpingRateLimitError(
                message=f"Rate limit exceeded: {error_msg}",
                status_code=status,
                response_body=body,
                retry_after=self._parse_retry_after(response),
                request_id=request_id,
            )
        if status in (400, 422):
            raise HyperpingValidationError(
                message=f"Validation error: {error_msg}",
                status_code=status,
                response_body=body,
                validation_errors=body.get("details") or body.get("errors"),
                request_id=request_id,
            )
        raise HyperpingAPIError(
            message=f"API error: {error_msg}",
            status_code=status,
            response_body=body,
            request_id=request_id,
        )

    # ==================== Request Helpers ====================

    def _compute_sleep_time(
        self,
        response: httpx.Response,
        delay: float,
    ) -> float:
        """Compute how long to sleep before retrying a failed request (C2).

        For 429 responses the server-provided ``Retry-After`` value is used
        (capped at :data:`RETRY_AFTER_MAX`). For all other retryable statuses,
        exponential backoff with ±25% jitter is applied.

        Args:
            response: The HTTP response that triggered the retry.
            delay: Current base delay from the exponential backoff ladder.

        Returns:
            Seconds to sleep before the next attempt.
        """
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(float(retry_after), RETRY_AFTER_MAX)
                except (ValueError, OverflowError):
                    # RFC 7231 allows HTTP-date strings in Retry-After;
                    # fall through to exponential backoff if unparseable.
                    pass
        return delay + random.uniform(0, delay * 0.25)

    def _should_retry(self, method: str, status_code: int, attempt: int) -> bool:
        """Return True if this method/status/attempt combination warrants a retry.

        Args:
            method: HTTP method of the request (writes are retried only when safe).
            status_code: HTTP status code of the current response.
            attempt: Zero-based attempt index (0 = first attempt).

        Returns:
            ``True`` when the status is retryable, retries remain and repeating
            the request cannot duplicate a write.
        """
        return (
            status_code in self.retry_config.retry_on_status
            and attempt < self.retry_config.max_retries
            and may_retry(method, status_code, None, self.retry_config.retry_non_idempotent)
        )

    def _execute_single_attempt(
        self,
        method: str,
        path: str,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any] | list[dict[str, Any]] | httpx.Response:
        """Execute a single HTTP request attempt.

        Returns the parsed response on success, or the raw Response object when
        the status code indicates a retryable or non-retryable error (caller
        decides whether to retry).

        Raises:
            httpx.TimeoutException: On request timeout.
            httpx.RequestError: On connection/transport errors.
        """
        logger.debug(
            "API request: %s %s (attempt)",
            method,
            path,
            extra={
                "json": sanitize_for_log(json),  # M15: redact sensitive fields
                "params": sanitize_for_log(params),
            },
        )

        response = self._client.request(method=method, url=path, json=json, params=params)

        if response.status_code >= 400:
            return response

        breaker = self._breaker_for(path)
        if response.status_code == 204:
            breaker.record_success()
            return {}
        try:
            body = response.json()
        except ValueError as exc:
            # A 2xx that is not JSON (e.g. an HTML gateway page) is an upstream fault.
            breaker.record_failure()
            raise HyperpingAPIError(
                "Invalid JSON in API response", status_code=response.status_code
            ) from exc
        breaker.record_success()
        return body  # type: ignore[no-any-return]

    def _request(
        self,
        method: str,
        path: str,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any] | list[dict[str, Any]]:  # H1: accurate return type
        """Make an HTTP request with retry logic.

        Args:
            method: HTTP method (GET, POST, PUT, DELETE)
            path: API path (e.g., Endpoint.MONITORS)
            json: Request body as dict
            params: Query parameters

        Returns:
            Response body as dict or list (list endpoints return arrays)

        Raises:
            HyperpingAPIError: On API errors after retries exhausted
        """
        with start_request_span(self._tracer, method, path, self.base_url) as span:
            breaker = self._breaker_for(path)
            if not breaker.call_allowed():
                raise HyperpingAPIError(self._circuit_open_message(breaker, path))
            try:
                return self._send_with_retries(method, path, json, params, breaker, span)
            finally:
                # An aborted trial call (cancellation, unexpected error) must not
                # leave the breaker HALF_OPEN with its only slot taken.
                breaker.release_trial()

    def _send_with_retries(
        self,
        method: str,
        path: str,
        json: dict[str, Any] | None,
        params: dict[str, Any] | None,
        breaker: CircuitBreaker,
        span: Any,
    ) -> dict[str, Any] | list[dict[str, Any]]:
        """Run the retry loop for one admitted request."""
        last_exception: Exception | None = None
        delay = self.retry_config.initial_delay
        max_attempts = self.retry_config.max_retries + 1

        for attempt in range(max_attempts):
            try:
                result = self._execute_single_attempt(method, path, json, params)

                if not isinstance(result, httpx.Response):
                    return result

                response = result
                if self._should_retry(method, response.status_code, attempt):
                    sleep_time = self._compute_sleep_time(response, delay)
                    logger.warning(
                        "Retrying after %.2fs due to %d (attempt %d/%d)",
                        sleep_time,
                        response.status_code,
                        attempt + 1,
                        max_attempts,
                    )
                    time.sleep(sleep_time)
                    delay = min(
                        delay * self.retry_config.backoff_factor,
                        self.retry_config.max_delay,
                    )
                    continue

                # Only server errors trip the breaker; any other response proves
                # the upstream is reachable (this also closes a HALF_OPEN trial).
                if response.status_code >= 500:
                    breaker.record_failure()
                else:
                    breaker.record_success()
                try:
                    self._handle_response_error(response)
                except HyperpingAPIError as exc:
                    record_error(span, exc)
                    raise

            except (httpx.TimeoutException, httpx.RequestError) as e:
                last_exception = e
                if attempt < self.retry_config.max_retries and may_retry(
                    method, None, e, self.retry_config.retry_non_idempotent
                ):
                    label = "timeout" if isinstance(e, httpx.TimeoutException) else str(e)
                    sleep_time = delay + random.uniform(0, delay * 0.25)
                    logger.warning(
                        "Request %s, retrying after %.2fs (attempt %d/%d)",
                        label,
                        sleep_time,
                        attempt + 1,
                        max_attempts,
                    )
                    time.sleep(sleep_time)
                    delay = min(
                        delay * self.retry_config.backoff_factor,
                        self.retry_config.max_delay,
                    )
                    continue
                breaker.record_failure()
                if isinstance(e, httpx.TimeoutException):
                    api_exc = HyperpingAPIError(f"Request timeout after {max_attempts} attempts")
                    record_error(span, api_exc)
                    raise api_exc from e
                api_exc = HyperpingAPIError(f"Request failed: {e}")
                record_error(span, api_exc)
                raise api_exc from e

        # Should not reach here, but just in case
        raise HyperpingAPIError(  # pragma: no cover
            "Request failed after all retries"
        ) from last_exception

    # ==================== Health Check ====================

    def ping(self) -> bool:
        """Test API connectivity and authentication.

        Makes a lightweight call to the monitors list endpoint to verify
        that the API key is valid and the Hyperping API is reachable.

        Note: This fetches the full monitor list and discards the result.
        If a dedicated ``/health`` endpoint becomes available in the Hyperping
        API it should be preferred here to reduce unnecessary data transfer (M8).

        Returns:
            True if connection successful

        Raises:
            HyperpingAuthError: If authentication fails
            HyperpingAPIError: If connection fails
        """
        try:
            self.list_monitors()
            return True
        except HyperpingAuthError:
            raise
        except (HyperpingAPIError, httpx.RequestError, httpx.TimeoutException) as e:
            raise HyperpingAPIError(f"API connectivity test failed: {e}") from e


# Re-export circuit-breaker types for backward compatibility (M16)
__all__ = [
    "RetryConfig",
    "DEFAULT_RETRY_CONFIG",
    "CircuitState",
    "CircuitBreakerConfig",
    "DEFAULT_CIRCUIT_BREAKER_CONFIG",
    "CircuitBreaker",
    "HyperpingClient",
]
