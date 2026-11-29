import asyncio
import random
from datetime import datetime, timezone
from aimonitor.core.event import MCPEvent , SpanEvent
import pytest_asyncio

from aimonitor.configs.config import get_settings
from aimonitor.core.registry import registry
from aimonitor.telemetry.api import telemetry_producer


_REGISTRY_RESET_TIMEOUT_SECONDS = 30


async def _reset_registry(phase: str) -> None:
    try:
        await asyncio.wait_for(
            registry.reset(),
            timeout=_REGISTRY_RESET_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError as exc:
        raise TimeoutError(
            f"Timed out resetting runtime singletons {phase} after "
            f"{_REGISTRY_RESET_TIMEOUT_SECONDS} seconds."
        ) from exc


@pytest_asyncio.fixture(autouse=True)
async def reset_runtime_singletons():
    """Start each test with a clean registry, settings singleton, and telemetry manager."""
    await _reset_registry("before the test")
    get_settings().reset()
    telemetry_producer.reset()
    try:
        yield
    finally:
        await _reset_registry("after the test")


def _generate_mcp_event():
    return MCPEvent(
        tool_name="some_tool",
        args={"args": {"some_list": [random.randint(0, 10) for _ in range(10)]}},
        status="success",
        error="",
        metadata={},
        delta=random.random(),
        timestamp=datetime.now(timezone.utc).strftime('%Y-%m-%d'),
        result={}
    )

def _generate_span_event(
        parent_id: str = "parent_id", 
        span_id: str = "span_id", 
        trace_id: str = "trace_id",
        operation_name: str = "operation_name"
    ) -> SpanEvent:
    return SpanEvent(
        parent_id=parent_id,
        span_id=span_id,
        trace_id=trace_id,
        operation_name=operation_name,
        status="success",
        delta=random.random()
    )