# hyperping

[![PyPI version](https://img.shields.io/pypi/v/hyperping)](https://pypi.org/project/hyperping/)
[![Python versions](https://img.shields.io/pypi/pyversions/hyperping)](https://pypi.org/project/hyperping/#history)
[![CI](https://github.com/develeap/hyperping-python/actions/workflows/ci.yml/badge.svg)](https://github.com/develeap/hyperping-python/actions/workflows/ci.yml)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Checked with mypy](https://www.mypy-lang.org/static/mypy_badge.svg)](https://mypy-lang.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Python SDK for the [Hyperping](https://hyperping.io) uptime monitoring and incident management API.

> **Community SDK, not an official Hyperping product.** This package is
> maintained by [Develeap](https://develeap.com) and is not affiliated with,
> endorsed by, or supported by Hyperping.
> For official tooling and API documentation, see
> [hyperping.io](https://hyperping.io) and the
> [Hyperping GitHub organization](https://github.com/hyperping).

## Installation

Requires **Python 3.11+**.

```bash
pip install hyperping
# or
uv add hyperping
```

Optional extras:

| Extra | Install | Adds |
| --- | --- | --- |
| `cli` | `pip install "hyperping[cli]"` | the `hyperping` command-line tool |
| `mcp-server` | `pip install "hyperping[mcp-server]"` | an MCP server exposing Hyperping tools to AI clients |
| `otel` | `pip install "hyperping[otel]"` | OpenTelemetry tracing of SDK calls |

## Quick Start

```python
from hyperping import HyperpingClient, IncidentCreate, LocalizedText

with HyperpingClient(api_key="sk_...") as client:
    # List all monitors
    monitors = client.list_monitors()
    for m in monitors:
        print(f"{m.name}: {'down' if m.down else 'up'}")

    # Open an incident
    incident = client.create_incident(
        IncidentCreate(
            title=LocalizedText(en="Service degradation"),
            text=LocalizedText(en="Investigating elevated error rates"),
            statuspages=["sp_your_uuid"],
        )
    )

    # Resolve it
    client.resolve_incident(incident.uuid, "All systems operational")
```

## Async Client

An async-first client is available for use with `asyncio` and `anyio`-based frameworks:

```python
from hyperping import AsyncHyperpingClient


async def main():
    async with AsyncHyperpingClient(api_key="sk_...") as client:
        monitors = await client.list_monitors()
        for m in monitors:
            print(f"{m.name}: {'down' if m.down else 'up'}")

        outage = await client.acknowledge_outage("out_uuid", message="On it")
```

The async client supports all the same resources, retry behaviour, and circuit breaker as the sync client. Use `RetryConfig` and `CircuitBreakerConfig` in exactly the same way.

An async MCP client is also available:

```python
from hyperping import AsyncHyperpingMcpClient


async def main():
    async with AsyncHyperpingMcpClient(api_key="sk_...") as mcp:
        summary = await mcp.get_status_summary()
        members = await mcp.list_team_members()
        anomalies = await mcp.get_monitor_anomalies("mon_uuid")
```

## Authentication

Pass your API key directly or via environment variable:

```python
import os
from hyperping import HyperpingClient

# Constructor param
client = HyperpingClient(api_key="sk_...")

# From environment
client = HyperpingClient(api_key=os.environ["HYPERPING_API_KEY"])
```

## Resources

### Monitors

```python
monitors = client.list_monitors()
monitor = client.get_monitor("mon_uuid")
created = client.create_monitor(MonitorCreate(name="API", url="https://api.example.com"))
client.pause_monitor("mon_uuid")
client.resume_monitor("mon_uuid")
client.delete_monitor("mon_uuid")

# Reports
reports = client.get_all_reports(period="30d")
report = client.get_monitor_report("mon_uuid", period="7d")
```

### Incidents

```python
incidents = client.list_incidents()
incident = client.get_incident("inci_uuid")
created = client.create_incident(IncidentCreate(...))
client.add_incident_update("inci_uuid", AddIncidentUpdateRequest(...))
client.resolve_incident("inci_uuid", "Fixed")
client.delete_incident("inci_uuid")
```

### Maintenance Windows

```python
windows = client.list_maintenance()
window = client.get_maintenance("mw_uuid")
created = client.create_maintenance(MaintenanceCreate(...))
client.update_maintenance("mw_uuid", MaintenanceUpdate(name="New name"))
client.delete_maintenance("mw_uuid")

# Helpers
active = client.get_active_maintenance()
in_maint = client.is_monitor_in_maintenance("mon_uuid")
```

### Outages

```python
outages = client.list_outages()  # auto-fetches all pages
outages = client.list_outages(page=0)  # single page
client.acknowledge_outage("out_uuid", message="On it")
client.resolve_outage("out_uuid", message="Fixed")
client.escalate_outage("out_uuid")
```

### Status Pages

```python
pages = client.list_status_pages(search="prod")  # auto-fetches all pages
pages = client.list_status_pages(page=0)  # single page
page = client.get_status_page("sp_uuid")
created = client.create_status_page(StatusPageCreate(name="Prod", subdomain="prod-status"))
client.update_status_page("sp_uuid", StatusPageUpdate(name="Production Status"))
client.delete_status_page("sp_uuid")

# Subscribers
subs = client.list_subscribers("sp_uuid")  # auto-fetches all pages
sub = client.add_subscriber("sp_uuid", "user@example.com")
client.remove_subscriber("sp_uuid", sub.id)
```

### MCP Client (on-call, alerts, anomalies, integrations)

Some Hyperping features are only available via the MCP server (JSON-RPC 2.0),
not the REST API. Use `HyperpingMcpClient` for these:

```python
from hyperping import HyperpingMcpClient

with HyperpingMcpClient(api_key="sk_...") as mcp:
    # Status & reporting
    summary = mcp.get_status_summary()
    mtta = mcp.get_monitor_mtta("mon_uuid")
    mttr = mcp.get_monitor_mttr("mon_uuid")
    response_time = mcp.get_monitor_response_time("mon_uuid")

    # On-call & escalation
    schedules = mcp.list_on_call_schedules()
    policies = mcp.list_escalation_policies()
    members = mcp.list_team_members()

    # Observability
    anomalies = mcp.get_monitor_anomalies("mon_uuid")
    logs = mcp.get_monitor_http_logs("mon_uuid")
    alerts = mcp.list_recent_alerts()

    # Integrations
    integrations = mcp.list_integrations()

    # Outage timeline & monitor search
    timeline = mcp.get_outage_timeline("out_uuid")
    results = mcp.search_monitors_by_name("api")
```

The MCP client uses the same API key as `HyperpingClient`. All methods return
plain dicts/lists; use the exported Pydantic models (e.g., `OnCallSchedule`,
`EscalationPolicy`) for validation if needed.

### MCP rate limits and connection lifecycle

The Hyperping MCP server (`https://api.hyperping.io/v1/mcp`) is
[documented by Hyperping as stateless over HTTP](https://hyperping.com/mcp)
and rate-limits per API key. The publicly documented limit is 300 requests per
minute shared with the REST API
([rate-limit docs](https://hyperping.com/docs/monitoring/api-rate-limits)), but
the server also enforces a separate, undocumented cap on the `initialize`
handshake (observed around 5/minute). Because every new `HyperpingMcpClient`
instance must perform the MCP `initialize` handshake on its first call,
instantiating the client in a hot path or running several short-lived processes
against one key will trip this cap.

Operational guidance:

- **Create one `HyperpingMcpClient` per process and reuse it.** Do not instantiate
  it inside a loop. The first call performs the handshake; subsequent calls reuse
  it for the life of the client.
- **Catch `HyperpingRateLimitError` and honour `retry_after`.** Rate-limit signals
  arrive two ways: as HTTP 429 (with a standard `Retry-After` header) and as a
  JSON-RPC server error (`code: -32000`, HTTP 200) on `initialize`. Both surface as
  `HyperpingRateLimitError` with `retry_after` parsed from whichever signal was
  used. The `status_code` attribute is `429` or `200`, matching the underlying
  signal; cool-off short-circuits preserve the originating status code so callers
  can disambiguate the two buckets.
- **Use `ensure_initialized()` for startup health checks.** Calling it once on
  service boot lets you fail fast if the key is already at the `initialize` cap,
  instead of failing on the first business call.
- **Several workloads on one key collide on the `initialize` cap.** A weekly cron,
  a watchdog daemon, and a developer running the CLI cannot all warm up the same
  API key inside one minute. Use one long-lived process per workload, or separate
  API keys per workload if your plan allows.
- **After a rate-limit on `initialize`, the SDK latches a cool-off** so that
  subsequent `call_tool` invocations on the same client fail fast with
  `HyperpingRateLimitError` (no extra HTTP traffic) until `retry_after` elapses.
  This prevents accidentally burning more slots from the bucket. The latch is
  per-`HyperpingMcpClient` instance and per-process; it does not coordinate
  across separate Python processes sharing the same API key, so multi-process
  setups still need the workload-separation advice above.

```python
from hyperping import HyperpingMcpClient, HyperpingRateLimitError

mcp = HyperpingMcpClient(api_key="sk_...")
try:
    mcp.ensure_initialized()
except HyperpingRateLimitError as e:
    print(f"MCP cold-start rate-limited; retry in {e.retry_after}s")
    raise

summary = mcp.get_status_summary()
```

### Healthchecks

```python
checks = client.list_healthchecks()
check = client.get_healthcheck("hc_uuid")
created = client.create_healthcheck(HealthcheckCreate(name="Nightly Job", period=86400, grace=3600))
client.update_healthcheck("hc_uuid", HealthcheckUpdate(grace=7200))
client.pause_healthcheck("hc_uuid")
client.resume_healthcheck("hc_uuid")
client.delete_healthcheck("hc_uuid")
```

## Streaming Helpers

`AsyncHyperpingClient` can turn polling into async iterators. They run until
you stop iterating (`break`, cancel the task, or an unrecoverable error).

```python
from hyperping import AsyncHyperpingClient


async def watch():
    async with AsyncHyperpingClient(api_key="sk_...") as client:
        # One Alert per monitor up/down transition. The first poll only
        # records the baseline, so nothing is yielded for monitors that are
        # already down when you start.
        async for alert in client.stream_alerts(poll_interval=30.0):
            print(f"{alert.monitor_name} went {alert.type.value}")

        # Each new update of one incident, yielded once.
        async for update in client.stream_incident_updates("inci_uuid"):
            print(update.text)
```

`max_errors` (default 3) is how many consecutive failed poll cycles are
tolerated, with backoff, before the error is raised; `None` means never give
up. Authentication and rate-limit errors are always raised immediately. The
`Alert` model is provisional until Hyperping offers a dedicated alerts
endpoint.

## OpenTelemetry

With the `otel` extra installed, every REST call (sync and async) and every
MCP client call is wrapped in a span, using whatever tracer provider your
application configured. Without the extra the instrumentation is a no-op.

```python
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
trace.set_tracer_provider(provider)

from hyperping import HyperpingClient

with HyperpingClient(api_key="sk_...") as client:
    client.list_monitors()  # emits a "hyperping GET /v1/monitors" span
```

Spans carry `http.request.method`, `url.full`, `server.address` and
`hyperping.sdk.version` (MCP calls use `rpc.method` and `rpc.system`), and
record exceptions on failure.

## Command-Line Interface

`pip install "hyperping[cli]"` installs a `hyperping` command covering
monitors, incidents, status pages and tenant onboarding. The API key comes
from `--api-key` or the `HYPERPING_API_KEY` environment variable, and the
global `--json` flag switches output to JSON for scripting.

```bash
export HYPERPING_API_KEY=sk_...
hyperping --help
hyperping monitor list
hyperping --json monitor list
hyperping monitor pause mon_uuid
hyperping incident list
hyperping statuspage show sp_uuid
```

Run `hyperping <group> --help` for the commands of each group. (Before 1.9.0
the command was called `hyp`; see the changelog.)

## MCP server

`pip install 'hyperping[mcp-server]'` adds an MCP server that exposes Hyperping to
MCP clients (desktop assistants, IDE integrations, ...).

```bash
export HYPERPING_API_KEY=sk_...
python -m hyperping.mcp_server                    # read-only (default)
python -m hyperping.mcp_server --allow-writes     # + create/update/pause/resume/resolve/...
python -m hyperping.mcp_server --allow-writes --allow-destructive   # + delete_*, remove_subscriber, escalate_outage
```

### MCP server safety

- **Read-only by default.** Only `list_*`, `get_*`, `search_*` and `is_*` tools are
  registered until you pass `--allow-writes` (env `HYPERPING_MCP_ALLOW_WRITES=1`).
  Deletes, subscriber removal and `escalate_outage` also need `--allow-destructive`
  (env `HYPERPING_MCP_ALLOW_DESTRUCTIVE=1`), which requires `--allow-writes`.
  Env values are parsed strictly: `1`/`true`/`yes`/`on` enable, `0`/`false`/`no`/`off`
  (or unset/empty) disable, case-insensitive; anything else (for example `enable` or
  `ture`) aborts startup with an error instead of silently choosing a tier.
  `create_mcp_server(allow_writes=..., allow_destructive=...)` has the same
  switches, both `False` by default. Use `--tools monitors,incidents` to narrow
  the exposed groups further.
- **Tool annotations.** Every tool declares `readOnlyHint`, `destructiveHint`,
  `idempotentHint` and `openWorldHint` so clients can ask for confirmation before
  risky calls. Keep that confirmation on for write tools.
- **Secret redaction.** Before results reach the model, these are replaced with
  `[REDACTED]`: the values of monitor request headers (names are kept), a
  non-empty monitor `request_body`, the userinfo (`user:pass@`) and the values of
  secret-looking query parameters (token, secret, password, api key, ...) in any
  `*url` field, any string/list/object value under a key named like a token,
  secret, password, cookie, API key, authorization, credential, webhook, private
  key, DSN, bearer, `pwd`, `auth`/`oauth` (whole word, so `author` is kept) or
  session id, the whole healthcheck `ping_url` (the token in it is a capability
  URL: anyone holding it can send pings), and
  sensitive lines of probe-log header blobs. Not redacted: other URL parts,
  free text (names, messages, subscriber emails and similar contact data),
  and secrets stored under key names that do not match those patterns.
- **Untrusted output.** Monitor names, incident and outage messages, probe logs and
  other text in tool results are written by third parties and may contain
  instructions aimed at the model (prompt injection). Do not give an agent that
  reads untrusted data access to write or destructive tools unless you review each
  call, and prefer a dedicated, least-privilege API key.
- **Network transports.** `stdio` is the default. `--transport sse` and
  `--transport streamable-http` bind to `--host 127.0.0.1 --port 8080`. The server has
  no authentication of its own, so binding to anything but loopback is refused unless
  you pass `--allow-remote`; do that only behind an authenticating proxy or on a
  private network.
- **API key handling.** Prefer `HYPERPING_API_KEY` or `--api-key-file PATH`.
  `--api-key` still works but the key is visible to other users in the process
  list, and the server prints a warning.

### Client configuration and embedding

To register it with an MCP client
that uses the common `mcpServers` configuration format (add `--allow-writes` to `args` only if you want the client to be able to change things):

```json
{
  "mcpServers": {
    "hyperping": {
      "command": "python",
      "args": ["-m", "hyperping.mcp_server"],
      "env": { "HYPERPING_API_KEY": "sk_..." }
    }
  }
}
```

To embed it in your own program, pass either a sync or an async client:

```python
from hyperping import create_mcp_server

server = create_mcp_server(api_key="sk_...", tools=["monitors", "incidents"])
server.run()  # stdio by default; server.run(transport="sse") for SSE
```

## Error Handling

```python
from hyperping import (
    HyperpingAPIError,
    HyperpingAuthError,
    HyperpingNotFoundError,
    HyperpingRateLimitError,
    HyperpingValidationError,
)

try:
    monitor = client.get_monitor("mon_uuid")
except HyperpingNotFoundError:
    print("Monitor not found")
except HyperpingRateLimitError as e:
    print(f"Rate limited. Retry after {e.retry_after}s")
except HyperpingAuthError:
    print("Invalid API key")
except HyperpingAPIError as e:
    print(f"API error [{e.status_code}]: {e.message}")
    print(f"Request ID: {e.request_id}")
```

### Create succeeded but read-back failed

`create_incident` and `create_maintenance` (sync and async) get back only a
`uuid` from the API; the SDK then fetches the full object. If that second request
fails, the resource **already exists**, so the SDK raises
`HyperpingCreateUnconfirmedError` instead of the underlying error. It carries
`.uuid` and `.resource` (`"incident"` or `"maintenance"`), and `__cause__` is the
failure of the follow-up request. It subclasses `HyperpingAPIError`, so catch it
before the generic handler. Never create the resource again: look it up by
`uuid` (`get_incident` / `get_maintenance`) and update or resolve it.

<!-- runnable: create-unconfirmed -->
```python
from hyperping import (
    HyperpingAPIError,
    HyperpingClient,
    HyperpingCreateUnconfirmedError,
    IncidentCreate,
    IncidentType,
    LocalizedText,
)

client = HyperpingClient(api_key="sk_...")
try:
    client.create_incident(
        IncidentCreate(
            title=LocalizedText(en="API degraded"),
            text=LocalizedText(en="Investigating"),
            type=IncidentType.INCIDENT,
            statuspages=["sp_uuid"],
        )
    )
except HyperpingCreateUnconfirmedError as e:
    # The incident exists. Track it by uuid; do not create it again.
    unconfirmed_uuid, unconfirmed_resource = e.uuid, e.resource
except HyperpingAPIError as e:
    print(f"Create failed [{e.status_code}]: {e.message}")
```

## Retries and Circuit Breaker

The SDK retries automatically on transient errors (5xx, 429) with exponential backoff and jitter. A circuit breaker prevents cascading failures.

<!-- runnable: retry-config -->
```python
from hyperping import HyperpingClient
from hyperping.client import RetryConfig, CircuitBreakerConfig

client = HyperpingClient(
    api_key="sk_...",
    retry_config=RetryConfig(
        max_retries=3,
        initial_delay=1.0,
        max_delay=30.0,
        backoff_factor=2.0,
    ),
    circuit_breaker_config=CircuitBreakerConfig(
        failure_threshold=5,
        recovery_timeout=60.0,
    ),
)
```

### Retry semantics

- Retries apply to HTTP 429, 500, 502, 503 and 504 (`RetryConfig.retry_on_status`)
  and to transport errors (timeouts, connection failures).
- `GET`, `HEAD`, `OPTIONS`, `PUT` and `DELETE` are retried on every retryable failure.
- `POST` and `PATCH` (for example `create_monitor`) are retried only when the
  server provably did not process the request: a 429, or a failure before the
  request was sent (connect error, connect timeout, pool timeout). A 5xx or a
  read timeout is not retried, because the write may already have been
  committed and a retry could create a duplicate.
- On 429 the `Retry-After` header (seconds) sets the wait, capped at 300 seconds.
  Otherwise, and when the header is missing or not a number, the wait is
  exponential backoff with up to 25% jitter.
- Set `retry_non_idempotent=True` (default `False`) to retry `POST`/`PATCH` on
  every retryable failure. Only do this if duplicate writes are acceptable.

`HyperpingMcpClient` does not use `RetryConfig`, `retry_non_idempotent` or the
circuit breaker. Its own loop retries only HTTP 500/502/503/504 responses, twice
(3 attempts, fixed 1s then 2s wait, no jitter), for every tool call including
write tools such as `create_monitor`, so a retried write can duplicate. HTTP 429
and JSON-RPC `-32000` rate limits and transport errors are never retried; see
[MCP rate limits and connection lifecycle](#mcp-rate-limits-and-connection-lifecycle).

<!-- runnable: retry-non-idempotent -->
```python
from hyperping import HyperpingClient, MonitorCreate
from hyperping.client import RetryConfig

client = HyperpingClient(
    api_key="sk_...",
    retry_config=RetryConfig(max_retries=3, retry_non_idempotent=True),
)
client.create_monitor(MonitorCreate(name="API", url="https://api.example.com"))
```

### Pagination cap

List methods that auto-paginate (`list_outages`, `list_status_pages`,
`list_subscribers`) request at most `max_pages` pages (default 1000). If the API
still reports another page after that, `HyperpingAPIError` is raised instead of
silently returning truncated results. `max_pages` must be an integer >= 1.
Passing `page=` fetches a single page and is not affected.

<!-- runnable: max-pages -->
```python
from hyperping import HyperpingClient

client = HyperpingClient(api_key="sk_...", max_pages=50)
outages = client.list_outages()  # raises HyperpingAPIError past 50 pages
```

### Per-endpoint circuit breaker

By default a single shared circuit breaker covers every request. If one endpoint flakes, every other endpoint is also blocked. Enable `per_endpoint_circuit_breaker=True` to keep one breaker per *endpoint* so a failing endpoint does not punish healthy ones:

```python
client = HyperpingClient(
    api_key="sk_...",
    per_endpoint_circuit_breaker=True,
)

# Inspect state for an endpoint. The breaker key is canonicalised to the
# matching `Endpoint` prefix, so all sub-resource paths share a bucket:
from hyperping import CircuitState, Endpoint

state = client.circuit_breaker_state_for(str(Endpoint.MONITORS))
# /v1/monitors, /v1/monitors/mon_abc and /v1/monitors/mon_abc/reports all
# report the same state — they share the `/v1/monitors` breaker.
assert client.circuit_breaker_state_for(f"{Endpoint.MONITORS}/mon_abc") == state
assert state in {CircuitState.CLOSED, CircuitState.HALF_OPEN, CircuitState.OPEN}
```

If you need different bucketing (e.g. one breaker per resource UUID, or a single breaker per HTTP verb), pass a `breaker_key_fn`:

```python
def per_resource(path: str) -> str:
    # one breaker per literal request path
    return path.split("?", 1)[0]


client = HyperpingClient(
    api_key="sk_...",
    per_endpoint_circuit_breaker=True,
    breaker_key_fn=per_resource,
)
```

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `per_endpoint_circuit_breaker` | `bool` | `False` | When `True`, maintain a separate circuit breaker keyed by request endpoint instead of using one shared breaker. The same `circuit_breaker_config` applies to every per-endpoint breaker. The shared breaker remains accessible via `client.circuit_breaker`. |
| `breaker_key_fn` | `Callable[[str], str] \| None` | `None` | Override the default endpoint-prefix bucketing. Receives the request path and returns the breaker key. Default behaviour collapses every path under the matching `Endpoint` prefix so the breaker set stays bounded (one per `Endpoint`); a custom function takes responsibility for keeping the key set bounded. Ignored unless `per_endpoint_circuit_breaker=True`. |

State for any path is readable via `client.circuit_breaker_state_for(path)`. In the default (single-breaker) mode this returns the shared breaker's state for any path, so the call is always safe regardless of the flag. The same options and method are available on `AsyncHyperpingClient`.

## Type Safety

This package ships a `py.typed` marker (PEP 561) and is fully typed. Works out of the box with mypy and pyright.

### Tolerance to API changes

Response models are lenient so a monitor is not dropped because Hyperping
added a protocol or HTTP method this SDK version does not know yet. `Monitor.protocol` and
`Monitor.http_method` keep unknown values as plain strings (known values still
compare equal to `MonitorProtocol` / `HttpMethod` members), and a monitor with an
empty `name` is accepted. Request models (`MonitorCreate`, `MonitorUpdate`, ...)
stay strict and reject unknown enum values before anything is sent.

List endpoints still skip a record that fails validation for any other reason
(for example a missing required field), rather than failing the whole call. Each
skip is logged at `WARNING` on the `hyperping` logger together with a
`N of M ... records could not be parsed` summary. To observe skips in code, wrap
the call in `hyperping.observe_parse_skips`; the callback receives
`(raw_record, exception)` once per skipped record, for sync and async clients
alike:

```python
from hyperping import HyperpingClient, observe_parse_skips

skipped = []
with observe_parse_skips(lambda raw, exc: skipped.append(raw)):
    monitors = client.list_monitors()
```

The raw record can contain sensitive data, so do not log it verbatim.

## Contributing

See [CONTRIBUTING.md](https://github.com/develeap/hyperping-python/blob/main/CONTRIBUTING.md).

## License

MIT — see [LICENSE](https://github.com/develeap/hyperping-python/blob/main/LICENSE).

## Maintained by

[Develeap](https://develeap.com)
