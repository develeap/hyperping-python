# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.0.0] - 2026-12-22

### Breaking changes / upgrade notes

- **POST and PATCH are no longer retried on timeouts or 5xx responses by
  default.** Only connect errors (the request was never sent) and 429 are
  retried; GET, HEAD, OPTIONS, PUT and DELETE keep the old behaviour. This
  prevents duplicate incidents and monitors after a lost response. Restore the
  old behaviour with `retry_non_idempotent=True` on the client.
- **`Monitor.protocol` and `Monitor.http_method` are typed `Enum | str`** on
  responses, so unknown values from the API are kept instead of dropping the
  monitor. Code that narrows these fields with an `Enum`-only type annotation
  needs to handle `str` too.
- `create_incident()` and `create_maintenance()` can raise the new
  `HyperpingCreateUnconfirmedError` (a `HyperpingAPIError` subclass) when the
  object was created but could not be read back.
- **The HTTP layer moved from `httpx` to `httpx2` (>=2.4,<3.0)** (#38). The
  public client API is unchanged, but code that depended on the old library
  must change:
  - `httpx` is no longer a dependency of this package. Exceptions from the
    transport (timeouts, connection errors) are still wrapped in
    `HyperpingAPIError`, but the wrapped exception on `__cause__` is now an
    `httpx2` exception, so `isinstance(exc.__cause__, httpx.TimeoutException)`
    no longer matches. Import `httpx2` instead.
  - Tests that mock the SDK with `respx` need `respx>=0.22` and must register
    the `httpcore2` classes with respx's `HTTPCoreMocker` (see
    `tests/unit/conftest.py`); a plain `@respx.mock` no longer intercepts the
    SDK's requests.
- The `cli` extra no longer asks for `typer[all]` (#73); it is plain
  `typer>=0.13,<1.0`. `typer` no longer ships an `all` extra and `uv` warned
  about it on every resolve. The lower bounds of `typer` (0.12 to 0.13),
  `respx` (0.21 to 0.22), `pytest-cov` and `pytest-asyncio` (0.23 to 1.4)
  were raised to the oldest versions the code and test suite actually work
  with; they were previously untested and wrong.

### Added

- **Async streaming helpers** on `AsyncHyperpingClient` (#39, #40, #42, #45):
  `stream_alerts()` yields an `Alert` on each monitor up/down transition and
  `stream_incident_updates(incident_uuid)` yields each new `IncidentUpdate`
  once. Both poll (`poll_interval`, default 30 s) and tolerate transient
  poll-cycle failures via `max_errors` (default 3); auth and rate-limit errors
  always re-raise immediately. `Alert` and `AlertType` are exported from the
  package root. The `Alert` model is provisional until Hyperping ships a
  dedicated alerts endpoint.
- **OpenTelemetry instrumentation** (#39, #40), enabled by the new `otel`
  extra (`pip install hyperping[otel]`). REST calls (sync and async) and MCP
  JSON-RPC calls are wrapped in spans (`hyperping <METHOD> <path>` and
  `hyperping.mcp tools/call`) carrying `http.request.method`, `url.full`,
  `server.address`, `rpc.method` and `hyperping.sdk.version`; errors are
  recorded on the span. Without `opentelemetry-api` installed it is a no-op.
- **MCP server** (#43, #46, #72), enabled by the new `mcp-server` extra
  (`mcp>=1.27,<3`). `hyperping.create_mcp_server()` builds an MCP server with
  Hyperping tools in seven groups (monitors, incidents, maintenance, outages,
  statuspages, healthchecks, observability) and accepts sync or async
  clients. It can also be started with `python -m hyperping.mcp_server`
  (`--api-key` or `HYPERPING_API_KEY`, `--transport stdio|sse`, `--port`,
  `--tools`, `--name`).
- **MCP server safety** (#75): the server is **read-only by default** (33
  tools). `--allow-writes` (env `HYPERPING_MCP_ALLOW_WRITES`) adds the write
  tools and `--allow-destructive` (env `HYPERPING_MCP_ALLOW_DESTRUCTIVE`,
  requires `--allow-writes`) adds deletes, `remove_subscriber` and
  `escalate_outage`; `create_mcp_server(allow_writes=..., allow_destructive=...)`
  mirrors the flags. Every tool carries MCP annotations (`readOnlyHint`,
  `destructiveHint`, `idempotentHint`, `openWorldHint`). Results are redacted
  (monitor request header values, token/secret/password/API-key style keys).
  `--host` (default `127.0.0.1`) and `--port` now apply to `sse` and the newly
  supported `streamable-http` transport; non-loopback hosts need
  `--allow-remote` (env `HYPERPING_MCP_ALLOW_REMOTE`). `--api-key-file` added;
  `--api-key` warns that it is visible in process listings.
- Python 3.14 and 3.15 are tested in CI and listed in the classifiers (#77).
- `mcp` 2.x support (#72): `mcp` 2 renamed `FastMCP` to `MCPServer`; a small
  compatibility shim (`hyperping.mcp_server._compat`) picks whichever the
  installed SDK provides, so `mcp` 1.x keeps working. The public API of
  `create_mcp_server` is unchanged. A `mcp-v1-compat` CI job keeps the 1.x
  path covered.
- CI job `lowest-direct` that tests the oldest dependency versions the declared
  bounds allow, and a release guard (`scripts/check_release_tag.py`) in the
  publish workflow (see Changed).
- `hyperping.observe_parse_skips(callback)` context manager: observe list
  records skipped because they failed validation (sync and async clients).
- README documents `max_pages` and `retry_non_idempotent` with the retry rules; OTel spans are covered by tests for non-JSON 2xx responses.

### Changed

- `Monitor.protocol` and `Monitor.http_method` are now typed `Enum | str` on
  responses so unknown values from the API are kept instead of dropping the
  monitor.
- The package description now states that this is an unofficial community SDK.
- CLI (#77): every command reports SDK errors as a message with exit code 1
  (`monitor list` and `incident list` used to show a traceback); an invalid
  `incident create --type` is a usage error (exit 2); `hyperping --version`
  prints `hyperping <version>` (was `hyp <version>`). The package version is
  single-sourced from `src/hyperping/_version.py`.
- Release workflow: publishing now requires that the pushed tag equals
  `v<version>` from `pyproject.toml` and that the tagged commit is reachable
  from `main`, and installs with `uv sync --locked`. Trusted publishing (OIDC)
  and the `pypi`/`testpypi` environments are unchanged.
- Dependabot now uses the `uv` ecosystem so version bounds and `uv.lock`
  are updated together, instead of `pip`, which could not see `uv.lock`.
- Refreshed `uv.lock` (#61, #68): clears advisories on `anyio`, `certifi`,
  `opentelemetry-api` and in dev tooling; development now runs against `mcp`
  2.4 and `mypy` 2.5 (#69). `mcp` was briefly capped below 2 (#70) until the
  server was ported (#72).
- GitHub Actions pins refreshed by Dependabot (`actions/checkout` 7,
  `astral-sh/setup-uv` 10, `attest-build-provenance`, `upload-artifact`,
  `download-artifact`, `gh-action-pypi-publish`).
- CI now runs `ruff format --check .` and lints `scripts/` too. The README
  examples for retries, pagination and `HyperpingCreateUnconfirmedError` are
  executed by `tests/unit/test_readme_examples.py`; the README documents the
  MCP client's separate retry rules and the create-then-read-back error.

### Fixed

- `create_incident()` and `create_maintenance()` (sync and async) now raise the
  new `HyperpingCreateUnconfirmedError`, carrying the created `uuid`, when the
  create succeeded but the follow-up fetch failed, instead of a generic error
  that looked like a failed create. Callers can look the object up instead of
  creating a duplicate. It subclasses `HyperpingAPIError`.
- MCP server: redaction also covers auth/oauth, bearer, pwd, dsn, session id keys and healthcheck `ping_url`; `HYPERPING_MCP_ALLOW_*` env values are strict (unrecognised value aborts startup); `register_tools` rejects a non-`ToolRegistrar`.
- **Client resilience.** Retries no longer replay non-idempotent requests
  (POST/PATCH) on 5xx responses or read timeouts by default; opt back in with
  `retry_non_idempotent=True`. The circuit breaker recovers from HALF_OPEN
  correctly and counts non-JSON 2xx responses as failures. Unexpected response
  shapes (including null or non-list list fields) and validation failures raise
  `HyperpingAPIError` instead of `TypeError`/`ValidationError`. Auto-pagination
  is capped by the new `max_pages` option (default 1000) and raises
  `HyperpingAPIError` instead of looping forever.
- A monitor with an unknown `protocol` / `http_method` or an empty `name` is no
  longer silently dropped from list results.
- `hyperping` without the `cli` extra prints `pip install 'hyperping[cli]'` and
  exits 1 instead of a `ModuleNotFoundError` traceback (#77).

## [1.9.0] - 2026-07-14

Corrective minor release. It renames the bundled console script (breaking) and
retroactively documents breaking changes that shipped mislabeled in 1.8.0/1.8.1
(see Upgrade Notes). If you pinned `~=1.8.0` or `~=1.8.1` you already received
those breaking changes silently; this entry explains them.

### BREAKING

- **The bundled console script is renamed `hyp` → `hyperping`.** 1.8.1 introduced
  a `hyp` entry point for the SDK's CLI. `hyp` is the long-standing command of the
  separate `hyperping-automation` tool; when both are installed the SDK's script
  silently shadowed it (last-writer-wins on `bin/hyp`), breaking that tool's
  commands and exposing the SDK's unguarded write commands under a familiar name.
  Invoke the SDK CLI as `hyperping …` now. (Removing/renaming a console script is
  a breaking change; it is the reason this is 1.9.0, not 1.8.2.)

### Fixed

- **`create_maintenance_windows` / `create_incidents` now surface partial failures.**
  If a later chunk fails after earlier objects were created, they raise
  `HyperpingPartialBatchError` carrying the already-created objects (`.created`,
  `.completed`, `.total`) instead of discarding them, so callers can record or
  clean up rather than orphaning windows/incidents silently.

### Added

- **`create_incidents()`** (sync + async): splits a broadcast incident's status
  pages into chunks of at most `MAX_STATUSPAGES_PER_INCIDENT` (51), mirroring
  `create_maintenance_windows`. `create_incident()` now raises
  `HyperpingValidationError` above the cap instead of silently failing to persist.
  NOTE: the 51 cap for incidents is assumed identical to maintenance (same
  status-page attachment path) and has not been independently measured against
  the live API.
- **`HyperpingPartialBatchError`** and **`MAX_STATUSPAGES_PER_INCIDENT`** exported
  from the package root.

### Upgrade Notes (breaking changes that shipped mislabeled in 1.8.0 / 1.8.1)

These are not new in 1.9.0; they are documented here because 1.8.0/1.8.1 changed
them without an upgrade note, which is why consumers were caught out:

- **1.8.0** reconciled the `Integration`, `EscalationPolicy`, and `TeamMember`
  models against the production API: `Integration.active` was **removed** and the
  integration-type field key is now **`channel`** (was `type`); a new
  `EscalationStep` shape was introduced. Any code reading `Integration.active` or
  sending `type=` breaks.
- **1.8.1** added the `hyp` console script (renamed here) and the status-page /
  maintenance fixes; it was released as a patch despite the CLI addition.

Guidance: pin `hyperping>=1.9.0,<2` and, if you consume the CLI, use `hyperping`.

## [1.8.1] - 2026-07-14

### Fixed

- **`list_status_pages()` returned an empty list against the live v2 API.** The
  `StatusPage` model required a `subdomain` field, but the API returns the hosted
  subdomain under the key `hostedsubdomain` (and omits it entirely for custom-domain
  pages). Every record failed validation and was silently skipped. `subdomain` is now
  optional and aliased to `hostedsubdomain`; `hostname` and `url` are also parsed.

### Added

- **`create_maintenance()` now guards against the silent status-page overflow.**
  Hyperping's v1 maintenance-windows API accepts a create with more than 51 status
  pages (returns a uuid) but never persists the window. `create_maintenance` now raises
  `HyperpingValidationError` when `statuspages` exceeds `MAX_STATUSPAGES_PER_MAINTENANCE`
  (51), instead of returning a phantom window. Split larger sets across multiple windows.
- **`create_maintenance_windows()`** (sync + async): convenience helper that splits a
  large `statuspages` list into consecutive windows of at most 51 pages, so callers can
  cover more pages than one window allows. Each window carries the full monitor set (the
  API requires at least one monitor per window). `MAX_STATUSPAGES_PER_MAINTENANCE` is
  exported for callers that chunk themselves (e.g. a broadcast-to-all-tenants command).

## [1.8.0] - 2026-05-31

This is a security-focused release. It closes several credential-leak and validation gaps surfaced by an independent audit. One change is breaking for local-development workflows; see Upgrade Notes below.

### Security

- `validate_base_url` is now applied at every constructor that accepts a `base_url` or `mcp_url`: both the sync and async REST clients, both MCP transports, and the high-level MCP clients. The validator rejects non-`https` URLs by default, rejects URLs that carry userinfo (`user:pass@host` or bare `user@host`), and rejects URLs with a query string or fragment. The `Authorization: Bearer` header therefore cannot reach an attacker-controlled host through a misconfigured base URL.
- `HyperpingAPIError.response_body` is now recursively redacted at construction time. Sensitive keys (authorization, tokens, cookies, set-cookie, request headers, request body, emails, webhooks) are replaced with `[REDACTED]`. Free-form string values are scrubbed for `Bearer <token>` and `sk_<token>` shapes. The recursion is bounded to prevent `RecursionError` from pathological payloads. Applies to all subclasses, including `HyperpingRateLimitError`.
- `HyperpingAPIError` formatted messages now strip C0 control bytes (preserving `\t` and `\n`) and cap at 256 characters, so a server-supplied error string carrying ANSI escapes or a 1 KB blob cannot poison terminal output or downstream log pipelines.
- The MCP transport no longer captures the first 500 bytes of server response as `response_body["raw"]` on rate-limit (429), generic HTTP error, or JSON-parse failure paths. Subscriber emails or webhook URLs that the server may echo cannot leak through that channel.
- `_utils.parse_list` no longer logs the full `pydantic.ValidationError` string on per-item parse failures (Pydantic v2 includes the offending input by default). It now logs only the exception class and field locations.
- The `breaker_key_fn` callback is now used through an LRU-bounded map. A custom callback that returns unbounded unique strings can no longer leak memory in long-running processes: the per-endpoint breaker map is capped at 1024 entries and evicts oldest on overflow. Applies to both sync and async clients.

### Added

- `allow_insecure: bool = False` keyword argument on every constructor that accepts a `base_url` or `mcp_url`. When set to `True`, `http://` URLs are permitted and an `InsecureTransportWarning` is emitted. Provided for local-development workflows; not recommended for production.
- `InsecureTransportWarning` warning class exported from `hyperping`.

### Changed

- `_parse_retry_after` documents that it intentionally supports only the delta-seconds form of the `Retry-After` header. HTTP-date values fall through to exponential backoff rather than raising. Trade-off is documented in the docstring; no behavioral change for callers passing the integer form.

### Upgrade Notes

If your code instantiates `HyperpingClient` (or any MCP client) against a `http://localhost` URL for local development or against a mock server, the constructor will now raise `ValueError`. Pass `allow_insecure=True` to opt in, and expect an `InsecureTransportWarning` at runtime:

```python
from hyperping import HyperpingClient

client = HyperpingClient(
    api_key="sk_test_xxx",
    base_url="http://localhost:8000",
    allow_insecure=True,
)
```

Production callers using `https://api.hyperping.io` are unaffected.

URLs that previously carried embedded credentials (`https://user:pass@api.example.com`) or a trailing query string / fragment will now also raise at construction time. Refactor to pass credentials through `api_key` and to keep query strings out of the base URL.

## [1.7.0] - 2026-05-21

### Added

- `ensure_initialized()` on `HyperpingMcpClient` and `AsyncHyperpingMcpClient` for
  startup health checks. Performs the MCP handshake now if it hasn't happened yet
  and raises `HyperpingRateLimitError` if the server's `initialize` cap is hit.
- New "MCP rate limits and connection lifecycle" section in README documenting
  Hyperping's stateless MCP server, the undocumented `initialize` cap, and the
  recommended client lifetime per process.

### Fixed

- MCP rate-limit errors that the server returns as HTTP 200 with JSON-RPC
  `error.code = -32000` (notably the `initialize` per-minute cap) are now
  classified as `HyperpingRateLimitError` with `retry_after` parsed from the
  message, instead of a generic `HyperpingAPIError`. Existing HTTP 429 handling is
  unchanged.
- After a rate-limit on `initialize`, the MCP transport latches a cool-off so
  subsequent `call_tool` invocations short-circuit with `HyperpingRateLimitError`
  until the advertised `retry_after` elapses, instead of issuing further HTTP
  requests that would burn more slots from the bucket.
- TOCTOU race in lazy `initialize` where two concurrent first calls on the same
  `HyperpingMcpClient` could each POST `initialize`. The handshake is now
  performed under a dedicated lock with a double-checked flag, including a
  lockless fast path so post-handshake `call_tool` does not contend on it.
- Cool-off short-circuit now preserves the originating status code (200 for
  JSON-RPC `-32000`, 429 for HTTP 429) so callers can distinguish buckets, and
  `retry_after` uses `math.ceil` to avoid over-reporting by one second.
- JSON-RPC rate-limit signals returned on the `notifications/initialized` leg
  are now classified as `HyperpingRateLimitError` (previously they were
  silently treated as a successful notification).
- Rate-limit detection requires the message to contain `"rate limit exceeded"`
  (the observed phrasing) to avoid false positives on unrelated server messages
  that happen to mention `"rate limit"`. The `Retry-After` parser now also
  accepts `Retry-After:` and `retry after N seconds` variants.

## [1.6.0] - 2026-05-06

### Added

- Per-endpoint circuit breaker option (`per_endpoint_circuit_breaker: bool = False`) on
  `HyperpingClient` and `AsyncHyperpingClient`. When enabled, each `Endpoint` gets its own
  breaker state so a single flaky endpoint no longer blocks traffic to healthy ones.
  Sub-resource paths (e.g. `/v1/monitors/{uuid}`, `/v1/monitors/{uuid}/reports`) are
  bucketed under their parent `Endpoint` prefix so the breaker set stays bounded; pass a
  custom `breaker_key_fn` to change that. The OPEN-state error message now identifies
  which endpoint tripped. State for a given path is readable via
  `client.circuit_breaker_state_for(path)` in either mode. Default behaviour is
  unchanged. See README for details.

## [1.5.0] - 2026-04-20

### Added

- **`AsyncHyperpingMcpClient`** -- full async counterpart to `HyperpingMcpClient`. All 16
  MCP methods available via `await`. Uses `httpx.AsyncClient`, `asyncio.Lock`, and async
  retry with `asyncio.sleep`. Exported from `hyperping` top-level.
- **Typed MCP returns** -- all 16 MCP client methods now return Pydantic models instead of
  raw `dict[str, Any]`. Models verified against the live API.
- **New models**: `TimeGroup`, `ResponseTimeReport`, `AlertHistory`, `MonitorMetricsSummary`,
  `MttrReport`, `MttaReport`, `ProbeLogResponse`, `TeamMember`, `OutageMonitorSummary`.
- **MCP error handling parity** -- both sync and async transports now map HTTP 404, 429,
  400/422 to the same exception types as the REST client (`HyperpingNotFoundError`,
  `HyperpingRateLimitError`, `HyperpingValidationError`).
- **MCP retry logic** -- automatic retry with exponential backoff on transient server
  errors (500, 502, 503, 504) up to `max_retries` times (default 2).
- **Thread safety** -- `threading.Lock` (sync) and `asyncio.Lock` (async) protect the
  request ID counter and initialization flag.
- **83 new tests** covering async MCP transport, client coverage, sync transport error
  paths, async maintenance/outages, and protocol base classes. Overall coverage: 96%.

### Changed

- **Forward-compatible models** -- all 28 response models changed from `extra="ignore"` to
  `extra="allow"`. New API fields are preserved instead of silently dropped.
- **Typed sub-objects** -- `OutageTimeline.outage` is now typed `Outage` (was `dict`),
  `.monitor` is `OutageMonitorSummary` (was `dict`).

## [1.4.1] - 2026-04-20

### Fixed

- HTTP 403 from MCP server now correctly raises `HyperpingAuthError` (was
  `HyperpingAPIError`). The Hyperping MCP server returns 403 for invalid API keys;
  the transport only handled 401. Now matches REST client behavior.
- `MCP_URL` defined in single location (`endpoints.py`); removed duplicate in
  `_mcp_transport.py`.
- MCP handshake version string uses `__version__` instead of hardcoded `"1.4.0"`.

## [1.4.0] - 2026-04-19

### Added

- **`HyperpingMcpClient`** -- new client for Hyperping MCP server features not available
  via the REST API. Uses JSON-RPC 2.0 over HTTP at `/v1/mcp` with the same Bearer token
  API key. Provides 16 typed methods: `get_status_summary`, `get_monitor_response_time`,
  `get_monitor_mtta`, `get_monitor_mttr`, `get_monitor_anomalies`, `get_monitor_http_logs`,
  `list_recent_alerts`, `list_on_call_schedules`, `get_on_call_schedule`,
  `list_escalation_policies`, `get_escalation_policy`, `list_team_members`,
  `list_integrations`, `get_integration`, `get_outage_timeline`, `search_monitors_by_name`.
- **`McpTransport`** -- low-level JSON-RPC 2.0 transport with auto-initialization handshake,
  double-parse response extraction, and error mapping to existing SDK exception types.
- **`MCP_URL`** constant exported from `hyperping` top-level.
- **Sync outage methods** -- `create_outage`, `delete_outage`, `get_outage`,
  `unacknowledge_outage` added to `OutagesMixin` (were only in async client).
- **Verification script** -- `scripts/verify_endpoints.py` for testing endpoints against
  the live API.

### Changed

- **Maintenance update** uses `model_dump(include=...)` instead of hard-coded field list.
- **Incident update error handling** -- `add_incident_update` now provides context when
  the POST succeeds but the follow-up GET fails.

### Removed

- **Speculative REST methods** -- 12 methods that called nonexistent REST endpoints
  (on-call, alerts, anomalies, integrations, probe logs, response time, MTTA, status
  summary, outage timeline, monitor search) removed from `HyperpingClient` and
  `AsyncHyperpingClient`. These features are MCP-only; use `HyperpingMcpClient` instead.
- **8 speculative mixin files** (sync + async) deleted.
- **8 speculative Endpoint enum entries** removed from `endpoints.py`.

### Fixed

- HTTP 403 from MCP server now correctly raises `HyperpingAuthError` (was
  `HyperpingAPIError`). Matches REST client behavior.
- `MCP_URL` defined in single location (`endpoints.py`), not duplicated.
- MCP handshake version uses `__version__` instead of hardcoded string.
- `pytest` bumped to 9.0.3 (CVE-2025-71176).

## [1.3.0] - 2026-04-18 [YANKED]

v1.3.0 added 18 speculative REST methods for MCP-discovered features (reporting,
observability, on-call, integrations). All 12 endpoint paths were guessed from MCP
tool names and **none of them work via the REST API** (verified: 10x 404, 2x 401).
These features are only accessible through the MCP server (JSON-RPC 2.0). Superseded
by v1.4.0 which replaces the broken REST methods with a proper `HyperpingMcpClient`.

## [1.2.1] - 2026-04-17

### Fixed

- Bump `pytest` to 9.0.3 (CVE-2025-71176).

## [1.2.0] - 2026-04-17

### Added

- **Sync outage methods** -- `create_outage`, `delete_outage`, `get_outage`,
  `unacknowledge_outage` added to `OutagesMixin` for feature parity with async client.

### Changed

- **Maintenance update** uses `model_dump(include=...)` instead of hard-coded field
  enumeration for robustness.
- **Incident update error handling** -- `add_incident_update` now provides context when
  the POST succeeds but the follow-up GET fails.

## [1.1.0] - 2026-04-09

### Added

- **`AsyncHyperpingClient`** — full async counterpart to `HyperpingClient`. All resources
  (monitors, incidents, maintenance, outages, status pages, healthchecks) are available via
  `await`. Retry logic uses `asyncio.sleep`; circuit breaker and `RetryConfig` are shared with
  the sync client. Exported from `hyperping` top-level.
- **`HealthchecksMixin`** — full CRUD for push-based cron/heartbeat monitoring:
  `list_healthchecks`, `get_healthcheck`, `create_healthcheck`, `update_healthcheck`,
  `delete_healthcheck`, `pause_healthcheck`, `resume_healthcheck`. `Healthcheck`,
  `HealthcheckCreate`, `HealthcheckUpdate` models exported from `hyperping`.
- **Pagination** on `list_outages`, `list_status_pages`, `list_subscribers`. Pass
  `page=None` (default) to auto-fetch all pages via `hasNextPage`; pass an explicit
  `int` to retrieve a single page. `status` and `outage_type` filter params added to
  `list_outages`.
- **Typed `OutageAction`** return type for `acknowledge_outage`, `resolve_outage`,
  `escalate_outage`, `unacknowledge_outage` (was `dict[str, Any]`).
- **`_internals.py`** — shared `RETRY_AFTER_MAX`, `DEFAULT_USER_AGENT`, `sanitize_for_log`
  used by both sync and async clients (eliminates private cross-module imports).
- **`_monitor_constants.py`** — shared `VALID_PERIODS`, `MONITOR_WRITABLE_FIELDS`
  constants used by both sync and async monitor mixins.
- **`collect_all_pages` / `collect_all_pages_async`** helpers in `_utils.py` for
  transparent multi-page result aggregation.

## [1.0.1] - 2026-04-05

### Fixed

- Fix version string in `pyproject.toml` (was out of sync with `_version.py`).
- Fix package metadata: incorrect email address in project config.

## [1.0.0] - 2026-04-05

First stable release. The public API is production-ready and covered by semver
guarantees going forward.

### Added

- **Typed `Outage` model** with `extra="ignore"`, `frozen=True`. `list_outages()`
  now returns `list[Outage]` instead of raw dicts.
- **`_validate_id()` guard** on all resource ID parameters before URL interpolation,
  preventing path-traversal attacks.
- **`_parse_list()` / `_unwrap_list()` helpers** in `_utils.py`, eliminating ~65 lines
  of duplicated parse-and-skip logic across all five mixins.
- **`_ClientProtocol` base class** in `_protocols.py`, replacing 5 duplicate
  `_request` stubs with a single source of truth.
- **`expect_dict()` helper** for safe response type narrowing (replaces bare `assert`
  calls that would vanish under `python -O`).
- **`LocalizedText.get(lang, default)`** accessor method.
- **DNS cross-field validation** on `MonitorCreate` via `@model_validator(mode="after")`.
- **`period` parameter** typed as `Literal["1h","24h","7d","30d","90d"]` with
  `ValueError` guard on `get_all_reports()` / `get_monitor_report()`.
- **Client-side email validation** in `add_subscriber()`.
- **API key validation** at `HyperpingClient` init (rejects empty/whitespace keys).
- **`DeprecationWarning`** for legacy aliases `IncidentStatus`, `IncidentUpdateCreate`,
  `HYPERPING_API_BASE`, `API_PATHS` (removal planned for v2.0.0).
- **SLSA build provenance** attestation in the publish workflow.
- **Dependabot** configuration for weekly GitHub Actions and pip dependency updates.
- **`pip-audit`** added to dev dependencies for reproducible vulnerability scanning.
- **`.env` / `.env.*` / `.env.local`** added to `.gitignore`.
- Missing test coverage: `update_incident`, `update_monitor`, `pause_monitor`,
  `resume_monitor`, `get_all_reports`, `get_monitor_report`.

### Changed

- **`models.py` split** into `models/` subpackage (`_monitor_models.py`,
  `_incident_models.py`, `_maintenance_models.py`, `_statuspage_models.py`,
  `_outage_models.py`). All imports from `hyperping.models` remain unchanged.
- **`CircuitBreaker`** extracted to `_circuit_breaker.py`; re-exported from
  `client.py` for backward compatibility.
- **`_request()` return type** corrected to `dict[str, Any] | list[dict[str, Any]]`.
- **`_request()` helpers** extracted: `_compute_sleep_time()`, `_should_retry()`,
  `_parse_error_body()`, `_parse_retry_after()`.
- **`CircuitBreaker.state`** return type changed from `str` to `CircuitState`.
- **`CircuitBreaker.state` / `failure_count`** reads now acquire the lock (thread safety).
- **`_remap_legacy_fields` / `Monitor.__init__`** no longer mutate input dicts.
- **`_MONITOR_WRITABLE_FIELDS`** moved from class variable to module-level `frozenset`.
- **`_incidents_mixin.py`** uses canonical `IncidentUpdateType` / `AddIncidentUpdateRequest`
  instead of legacy aliases.
- **All mixin list methods** use `_parse_list()` / `_unwrap_list()` with `%`-style
  logging (no f-strings in logger calls).
- **`conftest.py` fixture** converted to `yield`-based to close the HTTP client after
  each test.
- **All test files** migrated from `HYPERPING_API_BASE + API_PATHS[...]` to
  `API_BASE + Endpoint.*`.
- **Dependency bounds** narrowed: `httpx>=0.27,<1.0`, `pydantic>=2.0,<3.0`.
- **All GitHub Actions** pinned to full 40-char commit SHAs.
- **Sdist** trimmed: excludes `.github/`, `uv.lock`, `BACKLOG.md`.

### Fixed

- **Bare `except Exception`** in `_parse_error_body` narrowed to
  `(ValueError, httpx.DecodingError)`.
- **`HyperpingAuthError`** now omits `response_body` to prevent credential leakage
  through observability stacks.
- **Circuit breaker error message** references `recovery_timeout` (was incorrectly
  using `retry_config.initial_delay`).
- **`Retry-After` header parsing** guarded with `try/except` to handle RFC 7231
  HTTP-date values without crashing the retry loop.
- **Debug logs** sanitize sensitive fields (`request_headers`, `request_body`)
  via `_sanitize_for_log()`.
- **Parse failure logs** no longer include raw API response data (could contain
  subscriber emails or custom auth headers).
- **Shadow `from datetime import datetime as dt`** inside `Maintenance.is_active()`
  removed; uses module-level import.
- **`params if params else None`** simplified to `params or None`.
- **Internal symbols** (`EndpointConfig`, `ENDPOINTS`, `get_endpoint_url`,
  `get_version_for_endpoint`, `API_PATHS`, `HYPERPING_API_BASE`) removed from
  `__all__`; still accessible via `__getattr__` for backward compatibility.
- **`APIErrorResponse`** removed from `__all__` (intentionally internal).
- **Publish workflow audit step** is now blocking (no `continue-on-error`).
- **CI permissions** set to `contents: read` (least privilege).

### Security

- All resource IDs validated against `^[a-zA-Z0-9_-]+$` before URL interpolation.
- Auth error responses omit `response_body` to prevent token leakage.
- Debug logs redact sensitive field values.
- GitHub Actions pinned to commit SHAs (supply chain hardening).
- SLSA provenance attestation on all published artifacts.
- Dependency vulnerability audit gates the publish pipeline.
- OIDC trusted publishing (no stored PyPI tokens).

## [0.1.0] - 2026-03-31

### Added

- Initial release of the `hyperping` Python SDK.
- `HyperpingClient` with full support for Monitors, Incidents, Maintenance Windows, Outages, and Status Pages.
- Automatic retry with exponential backoff and jitter on transient errors (5xx, 429).
- Circuit breaker pattern to prevent cascading failures.
- Typed Pydantic v2 models for all API resources.
- `py.typed` marker for PEP 561 compliance.
- CI matrix across Python 3.11, 3.12, 3.13.
- OIDC trusted publisher workflow for PyPI releases (no stored secrets).
