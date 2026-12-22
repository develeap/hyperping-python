"""Hyperping API client.

A Python client for the `Hyperping <https://hyperping.io>`_ monitoring API,
providing typed models, automatic retries with exponential backoff, and a
circuit breaker for fault tolerance.

Quick start::

    from hyperping import HyperpingClient

    with HyperpingClient(api_key="sk_...") as client:
        monitors = client.list_monitors()
        for m in monitors:
            print(f"{m.name}: {'down' if m.down else 'up'}")
"""

from hyperping._async_client import AsyncHyperpingClient
from hyperping._async_mcp_client import AsyncHyperpingMcpClient
from hyperping._incidents_mixin import MAX_STATUSPAGES_PER_INCIDENT
from hyperping._maintenance_mixin import MAX_STATUSPAGES_PER_MAINTENANCE
from hyperping._utils import observe_parse_skips
from hyperping._version import __version__
from hyperping.client import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitState,
    HyperpingClient,
    RetryConfig,
)
from hyperping.endpoints import (
    API_BASE,
    MCP_URL,
    APIVersion,
    Endpoint,
)
from hyperping.exceptions import (
    HyperpingAPIError,
    HyperpingAuthError,
    HyperpingCreateUnconfirmedError,
    HyperpingNotFoundError,
    HyperpingPartialBatchError,
    HyperpingRateLimitError,
    HyperpingValidationError,
)
from hyperping.mcp_client import HyperpingMcpClient
from hyperping.models import (
    DEFAULT_REGIONS,
    AddIncidentUpdateRequest,
    Alert,
    AlertHistory,
    AlertType,
    DnsRecordType,
    EscalationPolicy,
    EscalationStep,
    Healthcheck,
    HealthcheckCreate,
    HealthcheckUpdate,
    HttpMethod,
    Incident,
    IncidentCreate,
    IncidentType,
    IncidentUpdate,
    IncidentUpdateRequest,
    IncidentUpdateType,
    Integration,
    LocalizedText,
    Maintenance,
    MaintenanceCreate,
    MaintenanceUpdate,
    Monitor,
    MonitorAnomaly,
    MonitorBase,
    MonitorCreate,
    MonitorFrequency,
    MonitorListResponse,
    MonitorMetricsSummary,
    MonitorProtocol,
    MonitorReport,
    MonitorTimeout,
    MonitorUpdate,
    MttaReport,
    MttrReport,
    NotificationOption,
    OnCallSchedule,
    Outage,
    OutageAction,
    OutageDetail,
    OutageStats,
    OutageTimeline,
    OutageTimelineEvent,
    ProbeLog,
    ProbeLogResponse,
    Region,
    ReportPeriod,
    RequestHeader,
    ResponseTimeReport,
    StatusPage,
    StatusPageCreate,
    StatusPageSubscriber,
    StatusPageUpdate,
    StatusSummary,
    TeamMember,
    TimeGroup,
)

__all__ = [
    # Version
    "__version__",
    # Clients
    "AsyncHyperpingClient",
    "AsyncHyperpingMcpClient",
    "HyperpingClient",
    "HyperpingMcpClient",
    # Observability
    "observe_parse_skips",
    # MCP server
    "create_mcp_server",
    # MCP
    "MCP_URL",
    # Configuration
    "RetryConfig",
    "CircuitBreakerConfig",
    "CircuitBreaker",
    "CircuitState",
    # Endpoints — public types only (H5)
    "API_BASE",
    "Endpoint",
    "APIVersion",
    # Exceptions
    "HyperpingAPIError",
    "HyperpingCreateUnconfirmedError",
    "HyperpingPartialBatchError",
    "HyperpingAuthError",
    "HyperpingNotFoundError",
    "HyperpingRateLimitError",
    "HyperpingValidationError",
    # Alert models (PY-10: provisional, reconcile when alerts endpoint ships)
    "Alert",
    "AlertType",
    # Monitor enums
    "HttpMethod",
    "MonitorFrequency",
    "MonitorTimeout",
    "Region",
    "MonitorProtocol",
    "DnsRecordType",
    "DEFAULT_REGIONS",
    # Monitors
    "MonitorBase",
    "Monitor",
    "MonitorCreate",
    "MonitorUpdate",
    "MonitorReport",
    "MonitorListResponse",
    "RequestHeader",
    # Incidents
    "AddIncidentUpdateRequest",
    "Incident",
    "IncidentCreate",
    "IncidentType",
    "IncidentUpdate",
    "IncidentUpdateRequest",
    "IncidentUpdateType",
    "LocalizedText",
    # Deprecated aliases (accessible via __getattr__, removed in v0.3.0)
    "IncidentStatus",
    "IncidentUpdateCreate",
    # Maintenance
    "MAX_STATUSPAGES_PER_INCIDENT",
    "MAX_STATUSPAGES_PER_MAINTENANCE",
    "Maintenance",
    "MaintenanceCreate",
    "MaintenanceUpdate",
    "NotificationOption",
    # Reports
    "ReportPeriod",
    "OutageDetail",
    "OutageStats",
    # Outages
    "Outage",
    "OutageAction",
    "OutageTimeline",
    "OutageTimelineEvent",
    # Observability
    "MonitorAnomaly",
    "ProbeLog",
    "ProbeLogResponse",
    # On-call
    "OnCallSchedule",
    "EscalationStep",
    "EscalationPolicy",
    "TeamMember",
    # Integrations
    "Integration",
    # Reporting
    "StatusSummary",
    "TimeGroup",
    "ResponseTimeReport",
    "AlertHistory",
    "MonitorMetricsSummary",
    "MttrReport",
    "MttaReport",
    # Healthchecks
    "Healthcheck",
    "HealthcheckCreate",
    "HealthcheckUpdate",
    # Status Pages
    "StatusPage",
    "StatusPageCreate",
    "StatusPageUpdate",
    "StatusPageSubscriber",
]


def __getattr__(name: str) -> object:
    """Provide deprecated symbols with DeprecationWarning on access (H5, L3).

    ``HYPERPING_API_BASE`` and ``API_PATHS`` — legacy endpoint constants.
    ``IncidentStatus`` and ``IncidentUpdateCreate`` — legacy type aliases.

    All four will be removed in v0.3.0.

    ``create_mcp_server`` is loaded lazily to avoid importing the optional
    ``mcp`` package at top-level import time.
    """
    if name == "create_mcp_server":
        from hyperping.mcp_server import create_mcp_server

        return create_mcp_server

    import warnings

    if name == "HYPERPING_API_BASE":
        warnings.warn(
            "HYPERPING_API_BASE is deprecated and will be removed in v0.3.0. Use API_BASE instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return API_BASE

    if name == "API_PATHS":
        warnings.warn(
            "API_PATHS is deprecated and will be removed in v0.3.0. Use the Endpoint enum instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        from hyperping import endpoints as _ep

        return _ep.API_PATHS

    if name == "IncidentStatus":
        warnings.warn(
            "IncidentStatus is deprecated and will be removed in v0.3.0. "
            "Use IncidentUpdateType instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return IncidentUpdateType

    if name == "IncidentUpdateCreate":
        warnings.warn(
            "IncidentUpdateCreate is deprecated and will be removed in v0.3.0. "
            "Use AddIncidentUpdateRequest instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return AddIncidentUpdateRequest

    # Symbols removed from __all__ (H5) but still accessible for backward compat
    _endpoint_helpers = {
        "EndpointConfig",
        "ENDPOINTS",
        "get_endpoint_url",
        "get_version_for_endpoint",
    }
    if name in _endpoint_helpers:
        from hyperping import endpoints as _ep

        return getattr(_ep, name)

    if name == "APIErrorResponse":
        from hyperping.models._monitor_models import APIErrorResponse  # noqa: N813

        return APIErrorResponse

    raise AttributeError(f"module 'hyperping' has no attribute {name!r}")
