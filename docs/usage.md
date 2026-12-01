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
<<<<<<< Updated upstream
AIMONITOR__APP__ENV_CODE=DEV
AIMONITOR__TRACKING__TRACK_METRICS=true
AIMONITOR__TRACKING__TRACK_EVENTS=true
AIMONITOR__TRACKING__TRACK_LOGS=true
AIMONITOR__TELEMETRY__INNER_TELEMETRY=false
AIMONITOR__TELEMETRY__HEALTHCHECK_ENABLED=true
AIMONITOR__TELEMETRY__HEALTHCHECK_INTERVAL=60
AIMONITOR__EXPORTERS__PROMETHEUS__URL=http://localhost:9000
AIMONITOR__EXPORTERS__SQLITE__URI=./aimonitor.sqlite
AIMONITOR__EXPORTERS__FILE__PATH=./logs
AIMONITOR__EXPORTERS__OTEL__ENABLED=true
AIMONITOR__EXPORTERS__OTEL__SERVICE_NAME=my-service
AIMONITOR__EXPORTERS__OTEL__SPAN_PREFIX=mcp.tool
=======
AIMONITOR_ENV=ENV
AIMONITOR_TRACK_METRICS=true
AIMONITOR_TRACK_EVENTS=true
AIMONITOR_TRACK_LOGS=true
AIMONITOR_HEALTHCHECK_ENABLED=true
AIMONITOR_HEALTHCHECK_INTERVAL=60
AIMONITOR_PROMETHEUS_URL=http://localhost:9000
AIMONITOR_SQLITE_URI=./aimonitor.sqlite
AIMONITOR_FILE_EXPORTER_LOGS=./logs
AIMONITOR_OTEL_MCP_EXPORTER_ENABLED=true
AIMONITOR_OTEL_MCP_SERVICE_NAME=my-service
AIMONITOR_OTEL_MCP_SPAN_PREFIX=mcp.tool
>>>>>>> Stashed changes
```

## Basic usage

### Instrumenting a tool

```python
from aimonitor.core.decorators import monitor_tool

@monitor_tool
async def fetch_data(user_id: str, limit: int = 10):
    return {"user_id": user_id, "records": []}

result = await fetch_data("user123", limit=20)
```

The decorator automatically records:

- tool name
- arguments
- execution time
- status
- returned payload or error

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
        SignalType.EVENT: "aimonitor.events",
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
  track_events: true
  track_logs: true

health:
  healthcheck_enabled: true
  healthcheck_interval: 60

exporters:
  kafka:
    enabled: true
    bootstrap_servers: "localhost:9092"
    topics:
      event: "aimonitor.events"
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
from aimonitor.core.decorators import monitor_tool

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
