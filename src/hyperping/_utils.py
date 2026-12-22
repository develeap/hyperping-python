"""Internal utilities shared across mixin modules.

Not part of the public API.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, TypeVar

from pydantic import ValidationError

from hyperping.exceptions import HyperpingAPIError, HyperpingCreateUnconfirmedError

T = TypeVar("T")

# Allowed characters for Hyperping resource IDs (H8)
_RESOURCE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]+$")

logger = logging.getLogger(__name__)

# Upper bound on pages fetched by auto-pagination; guards against an API that
# keeps answering ``hasNextPage: true`` forever.
DEFAULT_MAX_PAGES = 1000

SkipCallback = Callable[[Any, Exception], None]

_skip_hook: ContextVar[SkipCallback | None] = ContextVar("hyperping_skip_hook", default=None)


@contextmanager
def observe_parse_skips(callback: SkipCallback) -> Iterator[None]:
    """Observe list records the SDK skipped because they failed validation.

    Within the ``with`` block, every client call made from the current thread or
    asyncio task (sync and async clients, pagination, streaming) invokes
    ``callback(raw_record, exception)`` once per skipped record. The hook is
    scoped with a context variable, so it does not leak across tasks or threads.

    The raw record can contain sensitive data (subscriber emails, auth
    headers); do not log it verbatim. An exception raised by the callback
    propagates to the caller of the client method (useful to fail fast in tests).

    Example::

        with observe_parse_skips(lambda raw, exc: metrics.incr("hyperping.skipped")):
            monitors = client.list_monitors()
    """
    token = _skip_hook.set(callback)
    try:
        yield
    finally:
        _skip_hook.reset(token)


def expect_dict(response: Any, context: str = "API response") -> dict[str, Any]:
    """Assert that a response is a dict, raising a clear SDK error otherwise.

    Used by single-resource endpoints where the Hyperping API is expected to
    return a JSON object (not a list).  Unlike a bare ``assert``, this check
    survives ``python -O`` and produces a meaningful error message.

    Args:
        response: Raw value returned by ``_request``.
        context: Human-readable label for the error message.

    Returns:
        The same dict, now narrowed for the type checker.

    Raises:
        HyperpingAPIError: If *response* is not a dict.
    """
    if not isinstance(response, dict):
        raise HyperpingAPIError(f"Expected dict from {context}, got {type(response).__name__}")
    return response


def parse_model(model_cls: type[T], response: Any, context: str) -> T:
    """Validate a single-resource response into *model_cls*, raising SDK errors only.

    Args:
        model_cls: Pydantic model class to validate against.
        response: Raw value returned by ``_request``.
        context: Human-readable label for the error message.

    Returns:
        The validated model instance.

    Raises:
        HyperpingAPIError: If the response is not an object or does not match
            the model. The original error is chained as ``__cause__``; its
            offending values are deliberately kept out of the message.
    """
    data = expect_dict(response, context)
    try:
        return model_cls.model_validate(data)  # type: ignore[attr-defined,no-any-return]
    except ValidationError as exc:
        locations = [".".join(str(p) for p in err.get("loc", ())) for err in exc.errors()]
        raise HyperpingAPIError(f"Invalid {context} response: fields {locations}") from exc


def validate_id(value: str, name: str = "id") -> str:
    """Assert that a resource ID contains only safe characters.

    Prevents path-traversal attacks by rejecting IDs that contain ``/``,
    ``..``, or other special characters before they are interpolated into
    URL paths.

    Args:
        value: The resource ID to validate.
        name: Human-readable parameter name for error messages.

    Returns:
        The original value if valid.

    Raises:
        ValueError: If the ID contains unsafe characters.
    """
    if not value or not _RESOURCE_ID_RE.match(value):
        raise ValueError(
            f"Invalid {name} {value!r}: must contain only letters, digits, hyphens, and underscores"
        )
    return value


def ensure_list(value: Any, label: str) -> list[Any]:
    """Return *value* as a list, treating ``None`` as empty.

    Raises:
        HyperpingAPIError: If *value* is neither ``None`` nor a list.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise HyperpingAPIError(f"Expected list for {label}, got {type(value).__name__}")
    return value


def unwrap_list(response: Any, key: str) -> list[Any]:
    """Normalise the three list-response shapes the Hyperping API uses.

    Hyperping endpoints return list data in one of:
    - A bare JSON array: ``[{...}, ...]``
    - A dict with a named key: ``{"monitors": [...]}``
    - A dict with a generic ``"data"`` key: ``{"data": [...]}``

    Args:
        response: Raw value returned by ``_request``.
        key: The dict key to look for when the response is a dict.

    Returns:
        The list of raw item dicts.

    Raises:
        HyperpingAPIError: If the selected value is neither a list nor null.
    """
    if isinstance(response, list):
        return response
    if isinstance(response, dict):
        if key in response:
            return ensure_list(response[key], key)
        return ensure_list(response.get("data"), "data")
    return []


def parse_list(
    raw_items: list[Any],
    model_cls: type[T],
    label: str,
    *,
    on_skip: SkipCallback | None = None,
) -> list[T]:
    """Validate a list of raw dicts into typed Pydantic model instances.

    Items that fail validation are skipped, never raised, so that a single
    malformed record does not break a full-list response. Every skip is logged
    at WARNING with a total count; pass ``on_skip`` to observe them
    programmatically (metrics, alerting, fail-fast in tests). When ``on_skip``
    is not given, the hook installed by :func:`observe_parse_skips` (if any) is
    used.

    Args:
        raw_items: List of raw dicts from the API.
        model_cls: Pydantic model class to validate against.
        label: Human-readable resource name for log messages (e.g., "monitor").
        on_skip: Optional callback invoked as ``on_skip(raw_item, exc)`` for
            each record that could not be parsed. The raw record may hold
            sensitive data, so do not log it verbatim. Exceptions it raises
            propagate to the caller (after the skip has been logged).

    Returns:
        List of successfully validated model instances.
    """
    hook = on_skip if on_skip is not None else _skip_hook.get()
    results: list[T] = []
    skipped = 0
    for item in raw_items:
        try:
            results.append(model_cls.model_validate(item))  # type: ignore[attr-defined]
        except (ValueError, ValidationError) as exc:
            skipped += 1
            # Log a structural summary only. Pydantic's full ValidationError
            # string includes the offending input value, which can echo
            # sensitive data (subscriber emails, custom auth headers, etc.).
            if isinstance(exc, ValidationError):
                locations = [".".join(str(p) for p in err.get("loc", ())) for err in exc.errors()]
                logger.warning(
                    "Failed to parse %s data: %s at %s",
                    label,
                    type(exc).__name__,
                    locations,
                )
            else:
                logger.warning(
                    "Failed to parse %s data: %s",
                    label,
                    type(exc).__name__,
                )
            if hook is not None:
                hook(item, exc)

    if skipped:
        logger.warning(
            "%d of %d %s records could not be parsed and were skipped",
            skipped,
            len(raw_items),
            label,
        )

    return results


def _page_cap_message(label: str, max_pages: int) -> str:
    return (
        f"Pagination of {label} exceeded max_pages={max_pages} while the API still "
        "reports more pages; raise max_pages if this volume is expected"
    )


def collect_all_pages(
    request_fn: Callable[..., dict[str, Any] | list[dict[str, Any]]],
    endpoint: str,
    items_key: str,
    base_params: dict[str, Any] | None,
    model_cls: type[T],
    label: str,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> list[T]:
    """Auto-paginate a Hyperping endpoint until ``hasNextPage`` is false.

    Collects all pages for endpoints that use the ``page`` (0-indexed) query
    parameter and return ``{"hasNextPage": bool, "<items_key>": [...]}`` in
    their response envelope.

    Args:
        request_fn: The ``_request`` method of the client (callable).
        endpoint: API path to GET (e.g., ``Endpoint.OUTAGES``).
        items_key: JSON key that holds the list (e.g., ``"outages"``).
        base_params: Additional query params (filters, search). Must not
            contain a ``page`` key; that is managed by this function.
        model_cls: Pydantic model class to validate items against.
        label: Human-readable resource name for log messages.
        max_pages: Maximum number of pages to request. Pagination also stops
            at the first empty page.

    Returns:
        Combined list of all items across all pages.

    Raises:
        HyperpingAPIError: If *max_pages* pages were fetched and the API still
            reports another page (results would otherwise be silently truncated).
    """
    all_items: list[T] = []
    current_page = 0
    params = dict(base_params or {})
    while current_page < max_pages:
        params["page"] = current_page
        data = request_fn("GET", endpoint, params=params)
        if isinstance(data, dict):
            raw = ensure_list(data.get(items_key), items_key)
            all_items.extend(parse_list(raw, model_cls, label))
            if not raw or not data.get("hasNextPage", False):
                break
        elif isinstance(data, list):
            all_items.extend(parse_list(data, model_cls, label))
            break
        else:
            break
        current_page += 1
    else:
        raise HyperpingAPIError(_page_cap_message(label, max_pages))
    return all_items


async def collect_all_pages_async(
    request_fn: Callable[..., Any],
    endpoint: str,
    items_key: str,
    base_params: dict[str, Any] | None,
    model_cls: type[T],
    label: str,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> list[T]:
    """Async counterpart of :func:`collect_all_pages` for ``AsyncHyperpingClient``.

    Identical logic but ``await``s each page request, suitable for use inside
    async mixin methods.

    Args:
        request_fn: The async ``_request`` method of the client.
        endpoint: API path to GET.
        items_key: JSON key that holds the list.
        base_params: Additional query params. Must not contain a ``page`` key.
        model_cls: Pydantic model class to validate items against.
        label: Human-readable resource name for log messages.
        max_pages: Maximum number of pages to request (see
            :func:`collect_all_pages`).

    Returns:
        Combined list of all items across all pages.

    Raises:
        HyperpingAPIError: If the page cap is hit while more pages are reported.
    """
    all_items: list[T] = []
    current_page = 0
    params = dict(base_params or {})
    while current_page < max_pages:
        params["page"] = current_page
        data = await request_fn("GET", endpoint, params=params)
        if isinstance(data, dict):
            raw = ensure_list(data.get(items_key), items_key)
            all_items.extend(parse_list(raw, model_cls, label))
            if not raw or not data.get("hasNextPage", False):
                break
        elif isinstance(data, list):
            all_items.extend(parse_list(data, model_cls, label))
            break
        else:
            break
        current_page += 1
    else:
        raise HyperpingAPIError(_page_cap_message(label, max_pages))
    return all_items


def create_unconfirmed(
    resource: str, uuid: str, exc: HyperpingAPIError
) -> HyperpingCreateUnconfirmedError:
    """Build the error for a create that succeeded but could not be read back.

    The caller must ``raise ... from exc`` so the underlying failure stays chained.
    """
    return HyperpingCreateUnconfirmedError(
        f"The {resource} was created (uuid {uuid}) but fetching it failed: {exc.message}. "
        f"Do not create it again; look it up by uuid.",
        uuid=uuid,
        resource=resource,
        status_code=exc.status_code,
        request_id=exc.request_id,
    )
