import importlib
import random
import sys
from datetime import datetime, timezone
from aimonitor.core.event import MCPToolsCallEvent , SpanEvent
import pytest

from aimonitor.configs.config import get_settings
from aimonitor.core.registry import ExporterRegistry


@pytest.fixture(autouse=True)
def isolate_runtime_instances(monkeypatch, request):
    """Give each test an independent runtime registry and clean settings."""
    get_settings().reset()
    registry_module = importlib.import_module("aimonitor.core.registry")
    previous_registry = registry_module.registry
    test_registry = ExporterRegistry()
    monkeypatch.setattr(registry_module, "registry", test_registry)

    for module_name in (
        "aimonitor.bootstrap",
        "aimonitor.sdk.native.observability",
        "aimonitor.sdk.providers.fastmcp"
    ):
        module = sys.modules.get(module_name)
        if module is not None and getattr(module, "registry", None) is previous_registry:
            monkeypatch.setattr(module, "registry", test_registry)

    if getattr(request.module, "registry", None) is previous_registry:
        monkeypatch.setattr(request.module, "registry", test_registry)

    yield
    get_settings().reset()


def _generate_mcp_event():
    return MCPToolsCallEvent(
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