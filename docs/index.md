# AIMonitor

A lightweight, async-first observability toolkit for MCP workflows and AI model usage.

AIMonitor tracks tool execution and LLM token usage, then exports events to file,
SQLite, Prometheus, Kafka, Webhook, or OpenTelemetry backends.

## Quick start

```bash
pip install "ai-monitor-sdk[opentelemetry,sqlite,prometheus,kafka]"
```

```python
from aimonitor.bootstrap import initialize_monitor, shutdown_monitor

await initialize_monitor("aimonitor_config.yaml")
# Run your application
await shutdown_monitor()
```

Monitor an async or synchronous tool with the native decorator:

```python
from aimonitor.sdk.native import monitor_tool

@monitor_tool
async def fetch_data(user_id: str):
    return {"user_id": user_id, "status": "ok"}
```

## Documentation

- [Installation](installation.md) - Set up AIMonitor and optional dependencies.
- [Usage Guide](usage.md) - Bootstrap the SDK and track tools or LLM usage.
- [FastMCP middleware](fastmcp.md) - Add AIMonitor middleware to a FastMCP server and configure event capture.
- [Configuration](configuration.md) - Configure the runtime with YAML, JSON, or environment variables.
- [Exporters](exporters.md) - Inspect built-in exporter contracts and backends.
- [Healthchecks](healthchecks.md) - Check readiness, liveness, and recovery.
- [Architecture](architecture.md) - Understand the core components and event flow.
- [Examples](examples.md) - Explore complete monitoring and exporter examples.
- [Contributing](CONTRIBUTING.md) - Set up development and run the tests.

## Project status

AIMonitor is maintained as a personal project and is still in the `0.x` phase.
It has not been tested at production scale, so review the source and documentation
before relying on it in a production environment.
