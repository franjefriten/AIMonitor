# Healthcheck API

AIMonitor provides a small asynchronous Python API for health information. It does not start an HTTP server and does not require FastAPI, Flask, or another web framework.

## Available functions

```python
from aimonitor.sdk.health import get_process_liveness, get_sdk_readiness

liveness = await get_process_liveness()
readiness = await get_sdk_readiness()
```

`get_process_liveness()` performs a local process check. It reports the current process ID, the time when the SDK module started, and the observed uptime. It does not contact exporters or external dependencies:

```json
{
  "status": "alive",
  "component": "aimonitor-sdk",
  "pid": 12345,
  "started_at": "2026-10-13T12:00:00+00:00",
  "uptime_seconds": 42.5
}
```

The status is `stopping` while the Python interpreter is finalizing.

`get_sdk_readiness()` returns the latest cached snapshot maintained by the `ExporterRegistry`. It does not call exporter healthchecks or diagnostic methods during the request:

```json
{
  "status": "healthy",
  "checked_at": "2026-10-13T12:00:00+00:00",
  "summary": {
    "total_exporters": 1,
    "healthy_count": 1,
    "recovering_count": 0,
    "failure_count": 0,
    "down_count": 0,
    "stopped_count": 0
  },
  "exporters": {
    "PrometheusExporter": {
      "exporter_name": "PrometheusExporter",
      "status": "healthy",
      "message": "Health check completed."
    }
  }
}
```

Possible aggregate statuses are `healthy`, `degraded`, `down`, `starting`, and `empty`.

The registry snapshot is the source of truth for health. Exporters may implement `describe()` to expose backend-specific diagnostic information, but that method does not determine readiness.

The registry snapshot is the sole source of truth for exporter and SDK readiness.
AIMonitor does not send internal healthcheck signals or state transitions to a
separate OpenTelemetry provider. The OpenTelemetry exporter remains available
for application events when configured as a regular exporter.

## FastAPI integration

The host application owns the HTTP server and decides which routes to expose:

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI

from aimonitor.bootstrap import initialize_monitor, shutdown_monitor
from aimonitor.sdk.health import get_process_liveness, get_sdk_readiness


@asynccontextmanager
async def lifespan(app: FastAPI):
    await initialize_monitor("config.yaml")
    yield
    await shutdown_monitor()


app = FastAPI(lifespan=lifespan)


@app.get("/health/live")
async def health_live():
  return await get_process_liveness()


@app.get("/health/ready")
async def health_ready():
  return await get_sdk_readiness()
```

The same functions can be connected to Starlette, Flask through an adapter, or any custom HTTP layer.

## Operational guidance

- Keep process liveness cheap and independent from external services.
- Use SDK readiness for exporter connectivity and dependency checks.
- Protect diagnostic routes at the application or network layer.
- Do not expose credentials or unsanitized configuration in health responses.
- Do not add a public reload endpoint unless it is explicitly authenticated and required by the host application.

## How to implement a custom exporter

A health-managed custom exporter inherits from `BaseExporter` and implements
`export()`, `healthcheck()`, `describe()`, and `recover()`:

```python
from aimonitor.exporters.base import BaseExporter


class CustomExporter(BaseExporter):
  async def export(self, event_batch):
    ...

  async def healthcheck(self) -> bool:
    # Return True only when the exporter can perform its job.
    return True

  async def describe(self) -> dict:
    # Diagnostic data only; this does not control readiness.
    return {"destination": "custom-backend"}

  async def recover(self) -> bool:
    # Reconnect or restore local exporter resources.
    return True
```

The registry maps healthcheck results to snapshots:

| Snapshot status | Meaning                                                                                                                                                                    |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `healthy`     | The healthcheck completed and returned`True`.                                                                                                                            |
| `down`        | The healthcheck completed and returned`False`. The exporter is known to be unhealthy.                                                                                    |
| `failure`     | The healthcheck could not complete because it raised an exception or timed out. The exporter is also considered unhealthy, but its health could not be evaluated normally. |
| `recovering`  | Recovery is in progress after an unhealthy result.                                                                                                                         |

Recovery is followed by another healthcheck before the exporter can become `healthy` again.

For exporters that do not need health checks or recovery, implement the
minimal `ProtocolExporter` interface with only `export()`. These simple
exporters are dispatched normally but are omitted from readiness snapshots;
`empty` means there are no health-managed exporters to report, not that no
exporters are registered.
