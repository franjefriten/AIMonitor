import os
import sys
import time
from datetime import datetime, timezone
from typing import Any


_PROCESS_STARTED_AT = datetime.now(timezone.utc)
_PROCESS_STARTED_MONOTONIC = time.monotonic()


async def get_process_liveness() -> dict[str, Any]:
    """Return local process liveness without probing exporters or dependencies."""
    process_id = os.getpid()
    status = "alive" if process_id > 0 and not sys.is_finalizing() else "stopping"
    return {
        "status": status,
        "component": "aimonitor-sdk",
        "pid": process_id,
        "started_at": _PROCESS_STARTED_AT.isoformat(),
        "uptime_seconds": max(0.0, time.monotonic() - _PROCESS_STARTED_MONOTONIC),
    }


async def get_sdk_readiness() -> dict[str, Any]:
    """Return the registry-owned SDK health snapshot."""
    from aimonitor.core.registry import registry

    snapshot = await registry.health_snapshot()
    return snapshot.model_dump(mode="json")
