# AIMonitor Architecture

## High-level design

AIMonitor is built as a modular monitoring framework for MCP workflows, with
a clear separation between native instrumentation and user-facing event export.

The repository is organized into:

- `src/aimonitor/core/`: event model, registry, and trace primitives
- `src/aimonitor/sdk/`: public health APIs and native instrumentation under `sdk/native/`
- `src/aimonitor/exporters/`: output adapters for console, file, SQLite, Webhook/HTTP, Prometheus, OpenTelemetry, and Kafka
- `src/aimonitor/configs/`: settings model and environment handling
- `tests/`: unit and integration tests

Public imports use the `aimonitor` namespace, for example
`aimonitor.core.registry` and `aimonitor.exporters.base`.

## Core components

### `core.registry`

The `ExporterRegistry` collects exporters and manages background workers that process event batches.
It supports multiple exporter implementations and handles exporter failure without breaking the main workflow.
The module-level `registry` is the SDK's default instance; constructing
`ExporterRegistry()` creates an independent registry. Each instance is bound to
one event loop, so applications using multiple loops concurrently should create
and route events to a separate instance for each loop.

### `sdk.native`

The native SDK exposes `monitor` and decorators such as `monitor_tool`. It wraps
tool execution and produces monitoring signals through the shared registry. It also:

- records execution time
- redact sensitive fields
- sets tool status
- sends events to the registry

### `core.event`

`MCPToolsCallEvent` is the shared event model with fields such as:

- `tool_name`
- `args`
- `timestamp`
- `delta`
- `status`
- `error`
- `metadata`
- `result`

## Exporters

Exporters are responsible for persisting or forwarding captured events.

### `FileExporter`

Writes JSONL lines to disk and performs rotation if needed.

### `SQLiteExporter`

Persists events in SQLite tables, useful for local debugging and simple storage.

### `PrometheusExporter`

Exposes `MetricEvent` signals as Prometheus counters, gauges, or histograms. It does not export raw `MCPToolsCallEvent`, log, or span payloads; if one of those signals needs to produce a Prometheus observation, instrumentation should emit a corresponding `MetricEvent`.

Each metric name has one stable metric type and label-name set for the lifetime of the exporter. Counter events increment by their value and reject negative increments; gauge events set the current value; histogram events observe the value.

See [built-in exporters](./exporters.md) for the purpose, supported signals, and delivery model of each native exporter.

### `OpenTelemetryExporter`

Exports enabled AIMonitor signals over OTLP/HTTP using private OpenTelemetry providers.
It represents `MCPToolsCallEvent` and nested `SpanEvent` values as correlated spans,
records `MetricEvent` values with counters, histograms, or gauges, and exports
`LogEvent` values as OTel log records. It must not replace application-global
OpenTelemetry providers. Sensitive event fields such as `args`, `result`, and
metadata are not exported by default.

## Registry health and event export

The `ExporterRegistry` owns the authoritative health snapshot for registered
exporters and aggregate SDK readiness. The public liveness and readiness helpers
in `aimonitor.sdk` read process state and this snapshot. There is no separate
internal telemetry API or provider for health transitions.

User-facing signals use the same registry for delivery to configured exporters.
The OpenTelemetry exporter is an ordinary event exporter and does not own or
replace registry health state. AIMonitor does not expose a generic query API for
traces or metrics stored in an external backend; backend queries must use that
backend's own client or HTTP API.

## Configuration

Settings are managed by `AIMonitorSettings` in `configs/config.py` and can be loaded from:

- environment variables
- `.env` files
- YAML or JSON configuration files

The settings class also validates URLs and optional feature flags.

## Testing

The repository includes unit and integration tests under `tests/`.
The CI workflow runs unit tests on every pull request to `main`.

## How to extend

To add an exporter, implement `export()` and register it in
`core.registry`. `exporters.base.ProtocolExporter` is the minimal contract.
Inherit from `BaseExporter` when health checks and recovery management are
needed; only those exporters appear in readiness snapshots.
