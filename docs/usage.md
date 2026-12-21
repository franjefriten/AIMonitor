# AIMonitor Usage Guide

## Overview

AIMonitor is an async-first observability toolkit for MCP workflows. It tracks tool execution, captures events, and exports them through file, SQLite, Prometheus, Redis, Kafka, and OpenTelemetry exporters.

## Installation

Install the package from PyPI or GitHub:

```bash
pip install ai-monitor-sdk
```

Optional integrations:

```bash
pip install "ai-monitor-sdk[opentelemetry,sqlite,prometheus,kafka]"
```

Optional LLM provider SDKs for automatic response inspection:

```bash
pip install "ai-monitor-sdk[openai]"
pip install "ai-monitor-sdk[anthropic]"
# Or install both:
pip install "ai-monitor-sdk[openai,anthropic]"
```

These provider SDKs are not required dependencies of AIMonitor. Install the
extra for each SDK whose response objects you want AIMonitor to inspect.

## Async bootstrap

The runtime entry point is now the async bootstrap:

```python
from aimonitor.bootstrap import initialize_monitor

async def main():
    settings = await initialize_monitor("config.yaml")
    print(settings.exporters.kafka.enabled, settings.exporters.prometheus.enabled)
```

This loads YAML/JSON config and registers only enabled exporters.

## Configuration

AIMonitor supports environment variables, `.env` files, and runtime YAML/JSON files.

### Environment variables

```bash
AIMONITOR__APP__ENV_CODE=DEV
AIMONITOR__TRACKING__TRACK_METRICS=true
AIMONITOR__TRACKING__TRACK_MCPTOOLS=true
AIMONITOR__TRACKING__TRACK_LOGS=true
AIMONITOR__TRACKING__TRACK_SPANS=true
AIMONITOR__HEALTH__HEALTHCHECK_ENABLED=true
AIMONITOR__HEALTH__HEALTHCHECK_INTERVAL=60
AIMONITOR__EXPORTERS__PROMETHEUS__URL=http://localhost:9000
AIMONITOR__EXPORTERS__SQLITE__URI=./aimonitor.sqlite
AIMONITOR__EXPORTERS__FILE__PATH=./logs
AIMONITOR__EXPORTERS__OTEL__ENABLED=true
AIMONITOR__EXPORTERS__OTEL__SERVICE_NAME=my-service
AIMONITOR__EXPORTERS__OTEL__SPAN_PREFIX=mcp.tool
```

## Basic usage

### Instrumenting a tool

```python
from aimonitor.sdk.native import monitor_tool

@monitor_tool
async def fetch_data(user_id: str, limit: int = 10):
    return {"user_id": user_id, "records": []}

result = await fetch_data("user123", limit=20)
```

When the relevant tracking options are enabled, the decorator records:

- tool name
- arguments
- execution time
- status
- returned payload or error

`tracking.enabled` is the master switch for the public observability APIs.
Each signal also requires its own opt-in flag. In particular,
`tracking.track_spans` controls synchronous and asynchronous spans separately
from `tracking.track_mcptools`; it defaults to `false`.

## LLM usage tracking

The native API records token usage without wrapping or replacing a provider
client. It supports direct recording, synchronous and asynchronous calls, and
asynchronous streams.

LLM usage and outbound tool-call events are opt-in and independently controlled:

```yaml
tracking:
  enabled: true
  track_tokens: true
  track_tool_calls: true
```

Both flags default to `false`. `track_tokens` controls the entire LLM call
event, including its status and latency, not just its token counts.
`tracking.enabled: false` disables both types.
`track_mcptools` controls MCP tool execution events separately. If only
`track_tool_calls` is enabled, each tool event retains its `llm_call_id`, but
the corresponding LLM event is not exported.

### Record usage directly

Use `record_llm_call` when the application already has usage data:

```python
from aimonitor.sdk.native import monitor

event = await monitor.record_llm_call(
    provider="openai",
    model="gpt-4.1",
    operation="response",
    input_tokens=120,
    output_tokens=45,
    total_tokens=165,
)
```

Token counts can be `None` when unavailable. AIMonitor calculates
`total_tokens` from input and output counts when both are known and the provider
did not report a total. The method returns `None` and does not dispatch when
`tracking.enabled` or `tracking.track_tokens` is disabled.

### Record a provider call

Use the asynchronous or synchronous context manager around the provider call,
then pass its response to `record_usage`:

```python
async with monitor.allm_call(
    provider="openai",
    model="gpt-4.1",
    operation="response",
) as call:
    response = await openai_client.responses.create(...)
    call.record_usage(response)
```

```python
with monitor.llm_call(
    provider="anthropic",
    model="claude-sonnet",
    operation="messages",
) as call:
    response = anthropic_client.messages.create(...)
    call.record_usage(response)
```

When the response is a recognized SDK type, AIMonitor can infer the provider,
operation, and model. Explicit context values take precedence and are useful
when a request fails before it produces a response. `record_usage` returns
`False` for an unrecognized response; the call itself remains usable and the
context still records its outcome.

The context measures latency and dispatches one event when it exits normally or
with an exception. Normal exit sets `success`; an escaping exception sets
`failure` and is re-raised. Set `capture_exceptions=True` to suppress an
ordinary exception after recording it. Use `call.set_status(...)` or
`call.register_error()` to record an application-level outcome.

### Record a stream

Pass chunks to `record_stream_chunk` while consuming the provider stream:

```python
async with monitor.allm_stream(
    provider="openai",
    model="gpt-4.1",
    operation="chat_completion",
) as call:
    async for chunk in stream:
        call.record_stream_chunk(chunk)
```

A stream produces one `LLMStreamingEvent` when token tracking is enabled, not
one event per chunk. AIMonitor
merges reported usage as chunks arrive and dispatches the final event on context
exit. Tool calls are assembled from response chunks and emitted as one
`ToolEvent` per requested tool when tool-call tracking is enabled and the context
exits. Providers that report
usage only in a final chunk or response are handled without summing intermediate
deltas. If a stream fails after usage was received, the final failure event
retains that partial usage. The streaming event has a generated `trace_id`;
non-streaming events do not.

### Response inspection and privacy

Install the matching optional extra to enable type-based inspection of OpenAI
Chat Completions, Responses and Embeddings, or Anthropic Messages responses and
streams. The SDK response type identifies the provider/API family; it does not
reveal which cloud service served the request. Without a recognized response
type, record counts directly with `record_llm_call`.

AIMonitor records normalized usage and selected response metadata. It does not
capture prompts, completions, credentials, or raw response objects. Sensitive
keys in supplied metadata and tool arguments are redacted using the configured
sensitive-key settings. When tool-call tracking is enabled, a separate
`ToolEvent` is emitted for each tool request observed in a provider response.

For the full event fields and provider response-shape matrix, see the
[Token Consumption API Contract](../reports/token-consumption-api-report.md).

### Registering exporters

```python
from aimonitor.exporters.file import FileExporter
from aimonitor.core.registry import registry

exporter = FileExporter(base_uri="./logs")
await exporter.connect()
registry.register(exporter)
```

## Available exporters

### FileExporter

```python
from aimonitor.exporters.file import FileExporter

exporter = FileExporter(base_uri="./monitoring_logs")
await exporter.connect()
registry.register(exporter)
```

### SQLiteExporter

```python
from aimonitor.exporters.sqlite import SQLiteExporter

exporter = SQLiteExporter(dsn="./aimonitor.sqlite")
await exporter.connect()
registry.register(exporter)
```

### PrometheusExporter

```python
from aimonitor.exporters.prometheus import PrometheusExporter

exporter = PrometheusExporter(address="http://0.0.0.0:9000")
await exporter.connect()
registry.register(exporter)
```

### KafkaExporter

```python
from aimonitor.core.event import SignalType
from aimonitor.exporters.kafka import KafkaExporter

exporter = KafkaExporter(
    kafka_configs={
        "bootstrap.servers": "localhost:9092",
        "acks": "all",
    },
    max_workers=12,
    batch_size=2048,
    buffer_timeout=1.0,
    topics={
        SignalType.MCPTOOL: "aimonitor.mcp_tools",
        SignalType.TOOL_CALL: "aimonitor.tool_calls",
        SignalType.LLM_CALL: "aimonitor.llm_calls",
        SignalType.LLM_STREAMING_CALL: "aimonitor.llm_streams",
        SignalType.METRIC: "aimonitor.metrics",
        SignalType.SPAN: "aimonitor.spans",
        SignalType.LOG: "aimonitor.logs",
    },
)
await exporter.connect()
registry.register(exporter)
```

The preferred configuration path is via `AIMonitorSettings` and `initialize_monitor` so the values are loaded from the model instead of being hand-built at runtime. Kafka topics are explicit configuration and are no longer hardcoded by the library.

## YAML example

```yaml
app:
  env: DEV

tracking:
  enabled: true
  track_metrics: true
  track_mcptools: true
  track_logs: true
  track_spans: true
  track_tokens: true
  track_tool_calls: true

health:
  healthcheck_enabled: true
  healthcheck_interval: 60

exporters:
  kafka:
    enabled: true
    bootstrap_servers: "localhost:9092"
    topics:
      event: "aimonitor.mcp_tools"
      tool_call: "aimonitor.tool_calls"
      llm_call: "aimonitor.llm_calls"
      llm_streaming_call: "aimonitor.llm_streams"
      metric: "aimonitor.metrics"
      span: "aimonitor.spans"
      log: "aimonitor.logs"
    producer:
      acks: "all"
      retries: 3
      linger_ms: 5
      compression: "none"
      batch_size: 2048
      max_workers: 12

  prometheus:
    enabled: true
    url: "http://localhost:9000"

  file:
    enabled: true
    path: "./logs"
```

Load it like this:

```python
from aimonitor.configs.config import get_settings

settings = get_settings()
await settings.load_from_yaml("config.yaml")
```

## Sensitive data protection

Sensitive values are automatically redacted:

- password
- token
- api_key
- secret
- apikey
- access_token
- client_secret
- private_key
- credentials

Custom additions:

```bash
AIMONITOR__SECURITY__SENSITIVE_KEYS=password,token,my_custom_field
```

## Error handling

```python
@monitor_tool
async def risky_operation():
    try:
        raise ValueError("Something went wrong")
    except ValueError:
        raise
```

Errors are captured in the emitted event payload with status and error details.

## Graceful shutdown

```python
from aimonitor.core.registry import registry

async def main():
    try:
        pass
    finally:
        await registry.shutdown()
```

## Complete example

```python
import asyncio
from aimonitor.bootstrap import initialize_monitor
from aimonitor.sdk.native import monitor_tool

@monitor_tool
async def process_request(request_id: str, api_key: str):
    await asyncio.sleep(0.1)
    return {"status": "processed", "request_id": request_id}

async def main():
    await initialize_monitor("config.yaml")

    for i in range(10):
        await process_request(f"req_{i}", "secret_key_123")

await main()
```

## Notes

- The bootstrap flow is async by design.
- Exporters register only when enabled in config.
- Kafka producer tuning is driven by the settings model, including `max_workers` and `batch_size`.

## Next steps

- Review [Configuration Guide](configuration.md)
- Check [Architecture](architecture.md)
- See [Examples](examples.md)
