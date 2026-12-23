from aimonitor.core.event import BaseSignal, SignalType, MCPToolsCallEvent, LogEvent, MetricEvent, SpanEvent
from aimonitor.sdk.native.observability import monitor
from aimonitor.core.registry import registry
from aimonitor.sdk.native.decorators import monitor_tool, track_tool_call_event, track_tool_metrics
from aimonitor.configs.config import get_settings
import aimonitor.sdk.native.observability as observability_module

from typing import Any, Dict, List, Optional
import asyncio
import pytest


#@pytest.fixture(autouse=True)
#def enable_span_tracking():
#    get_settings().tracking.track_mcp = True
#    get_settings().tracking.track_metrics = True
#    get_settings().tracking.track_spans = True


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize(
    ("enabled", "spans", "mcp", "expect_event"),
    [
        (True, True, False, True),
        (True, False, True, False),
        (False, True, True, False),
    ],
)
async def test_span_tracking_is_independent_and_respects_master_switch(
    monkeypatch, asynchronous, enabled, spans, mcp, expect_event
):
    class SpyRegistry:
        def __init__(self):
            self.events = []

        async def dispatch(self, events):
            self.events.extend(events)

        def sync_dispatch(self, events):
            self.events.extend(events)

    spy = SpyRegistry()
    monkeypatch.setattr(observability_module, "registry", spy)
    tracking = get_settings().tracking
    tracking.enabled = enabled
    tracking.track_spans = spans
    tracking.track_mcp = mcp

    if asynchronous:
        async with monitor.aspan("test") as span:
            assert (span is not None) is expect_event
    else:
        with monitor.span("test") as span:
            assert (span is not None) is expect_event

    assert len(spy.events) == int(expect_event)
    if expect_event:
        assert isinstance(spy.events[0], SpanEvent)


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("disabled_flag", ["enabled", "track_spans"])
async def test_span_is_not_dispatched_if_disabled_during_operation(
    monkeypatch, asynchronous, disabled_flag
):
    class SpyRegistry:
        def __init__(self):
            self.events = []

        async def dispatch(self, events):
            self.events.extend(events)

        def sync_dispatch(self, events):
            self.events.extend(events)

    spy = SpyRegistry()
    monkeypatch.setattr(observability_module, "registry", spy)
    tracking = get_settings().tracking

    if asynchronous:
        async with monitor.aspan("test") as span:
            assert span is not None
            setattr(tracking, disabled_flag, False)
    else:
        with monitor.span("test") as span:
            assert span is not None
            setattr(tracking, disabled_flag, False)

    assert spy.events == []


@pytest.mark.asyncio
async def test_emit_span_event():
    captured = []

    class SpyExporter:
        async def export(self, event_batch):
            captured.extend(event_batch)

    await registry.reset()
    registry.register(exporter=SpyExporter())

    def _some_nested_function():
        pass

    @monitor_tool(track_duration=False, track_call_count=False)
    async def sample_function():
        await asyncio.sleep(0.1)

        async with monitor.aspan("nested_span") as span:
            _some_nested_function()
    
    await sample_function()

    await asyncio.sleep(0.3)

    assert len(captured) == 2 # One for the sample_function (MCPToolsCallEvent) and one for the nested_span (SpanEvent)
    assert any(isinstance(event, SpanEvent) for event in captured)
    assert any(isinstance(event, MCPToolsCallEvent) for event in captured)
    mcp_event = next(event for event in captured if isinstance(event, MCPToolsCallEvent))
    nested_span_event = next(event for event in captured if isinstance(event, SpanEvent))
    assert nested_span_event.operation_name == "nested_span"
    assert nested_span_event.parent_id is None
    assert "sample_function" in nested_span_event.trace_id
    assert "nested_span" in nested_span_event.span_id  

    captured = []  # Reset captured events for the next test
    await registry.shutdown()


@pytest.mark.asyncio
async def test_emit_multi_span_event():
    captured = []

    class SpyExporter:
        async def export(self, event_batch):
            captured.extend(event_batch)

    registry.register(exporter=SpyExporter())

    def _some_nested_function():
        pass

    @monitor_tool(track_duration=False, track_call_count=False)
    async def sample_function():
        await asyncio.sleep(0.1)

        async with monitor.aspan("nested_span") as span:
            _some_nested_function()
            async with monitor.aspan("another_nested_span") as another_span:
                _some_nested_function()
    
    await sample_function()

    await asyncio.sleep(0.3)

    assert len(captured) == 3 # One for the sample_function (MCPToolsCallEvent) and two for the nested spans (SpanEvent)
    assert len([event for event in captured if isinstance(event, SpanEvent)]) == 2
    assert len([event for event in captured if isinstance(event, MCPToolsCallEvent)]) == 1
    span_events = [event for event in captured if isinstance(event, SpanEvent)]
    #print(f"[span_events]\n{"\n".join(event.model_dump_json() for event in span_events)}")
    assert span_events[1].operation_name == "nested_span"
    assert span_events[0].operation_name == "another_nested_span"
    assert span_events[0].parent_id == span_events[1].span_id

    await registry.shutdown()


@pytest.mark.asyncio
async def test_emit_span_from_many_decorators():
    captured = []

    class SpyExporter:
        async def export(self, event_batch):
            captured.extend(event_batch)

    registry.register(exporter=SpyExporter())

    @monitor_tool(track_duration=True, track_call_count=True)
    async def sample_function():
        await asyncio.sleep(0.1)
        async with monitor.aspan("nested_span") as span:
            pass

    @track_tool_call_event
    async def sample_function_with_call_event():
        await asyncio.sleep(0.1)
        async with monitor.aspan("nested_span") as span:
            pass

    await sample_function()
    await sample_function_with_call_event()
    await asyncio.sleep(0.3)

    assert any(isinstance(event, SpanEvent) for event in captured)
    assert any(isinstance(event, MCPToolsCallEvent) for event in captured)
    assert any(isinstance(event, MetricEvent) for event in captured)

    assert len([event for event in captured if isinstance(event, SpanEvent)]) == 2
    assert len([event for event in captured if isinstance(event, MCPToolsCallEvent)]) == 2 # one for each decorator (monitor_tool and track_tool_call_event)
    assert len([event for event in captured if isinstance(event, MetricEvent)]) == 2 # one for track_duration and track_call_count

    await registry.shutdown()
    