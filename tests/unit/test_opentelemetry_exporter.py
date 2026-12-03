import asyncio
from unittest.mock import patch

import pytest

import aimonitor.exporters.opentelemetry as otel_exporter_module
from aimonitor.core.event import LLMEvent, LLMStreamingEvent, SpanEvent, ToolEvent
from aimonitor.core.exceptions import (
    ExporterConfigurationError,
    OpenTelemetryCompatibilityError,
    OptionalDependencyMissingError,
)
from aimonitor.exporters.opentelemetry import OpenTelemetryExporter

@pytest.mark.opentelemetry
def test_opentelemetry_exporter_disabled_is_noop():
    exporter = OpenTelemetryExporter(enabled=False)

    asyncio.run(exporter.connect())

    assert exporter.enabled is False
    assert exporter.tracer is None
    assert asyncio.run(exporter.healthcheck()) is False


@pytest.mark.opentelemetry
def test_opentelemetry_exporter_with_no_signals_is_noop():
    exporter = OpenTelemetryExporter(enabled=True)

    asyncio.run(exporter.connect())
    asyncio.run(exporter.export([]))

    assert exporter._connected is True
    assert exporter.tracer is None
    assert asyncio.run(exporter.healthcheck()) is True


@pytest.mark.opentelemetry
def test_opentelemetry_exporter_rejects_invalid_endpoint():
    exporter = OpenTelemetryExporter(
        enabled=True,
        endpoint="not-a-url",
        traces_enabled=True,
    )

    with pytest.raises(ExporterConfigurationError):
        asyncio.run(exporter.connect())


@pytest.mark.opentelemetry
def test_opentelemetry_exporter_requires_otlp_http_dependency():
    exporter = OpenTelemetryExporter(enabled=True, traces_enabled=True)
    real_import = __import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.startswith("opentelemetry"):
            raise ImportError("missing OpenTelemetry")
        return real_import(name, globals, locals, fromlist, level)

    with patch("builtins.__import__", side_effect=fake_import):
        with pytest.raises(OptionalDependencyMissingError):
            asyncio.run(exporter.connect())


@pytest.mark.opentelemetry
def test_opentelemetry_exporter_rejects_incompatible_sdk_on_python_314(monkeypatch):
    exporter = OpenTelemetryExporter(enabled=True, traces_enabled=True)
    monkeypatch.setattr(otel_exporter_module, "version_info", (3, 14, 0))
    monkeypatch.setattr(otel_exporter_module, "version", lambda _: "1.24.0")

    with pytest.raises(
        OpenTelemetryCompatibilityError,
        match="requires opentelemetry-sdk>=1.35.0",
    ):
        asyncio.run(exporter.connect())


@pytest.mark.opentelemetry
def test_pending_spans_are_bounded_and_oldest_are_discarded(monkeypatch):
    exporter = OpenTelemetryExporter(enabled=True, traces_enabled=True)
    state = exporter._trace_state("trace")
    monkeypatch.setattr(otel_exporter_module.time, "monotonic", lambda: 10.0)

    for index in range(otel_exporter_module._MAX_PENDING_SPANS + 1):
        exporter._queue_pending_span(
            state,
            SpanEvent(
                trace_id="trace",
                span_id=f"span-{index}",
                operation_name="operation",
            ),
        )

    assert exporter._pending_span_count == otel_exporter_module._MAX_PENDING_SPANS
    assert len(state.pending_spans) == otel_exporter_module._MAX_PENDING_SPANS
    assert state.pending_spans[0][0].span_id == "span-1"


@pytest.mark.opentelemetry
def test_tool_event_is_exported_as_a_span():
    class FakeSpan:
        def __init__(self):
            self.attributes = {}
            self.ended_at = None

        def set_attribute(self, name, value):
            self.attributes[name] = value

        def end(self, *, end_time):
            self.ended_at = end_time

    class FakeTracer:
        def __init__(self):
            self.span_name = None
            self.span = FakeSpan()

        def start_span(self, name, *, start_time):
            self.span_name = name
            self.start_time = start_time
            return self.span

    exporter = OpenTelemetryExporter(enabled=True, traces_enabled=True)
    exporter.tracer = FakeTracer()
    exporter._export_tool_call(
        ToolEvent(
            llm_call_id="llm-call",
            tool_name="lookup",
            tool_call_id="tool-call",
            arguments={"query": "AIMonitor"},
            metadata={"provider": "openai"},
        )
    )

    assert exporter.tracer.span_name == "llm.tool.request"
    assert exporter.tracer.span.attributes == {
        "tool.name": "lookup",
        "llm.call.id": "llm-call",
        "tool.status": "unknown",
        "tool.arguments": '{"query":"AIMonitor"}',
        "tool.call.id": "tool-call",
        "llm.provider": "openai",
    }


@pytest.mark.opentelemetry
def test_llm_usage_event_is_exported_as_a_gen_ai_span():
    class FakeSpan:
        def __init__(self):
            self.attributes = {}
            self.ended_at = None

        def set_attribute(self, name, value):
            self.attributes[name] = value

        def set_status(self, status):
            self.status = status

        def end(self, *, end_time):
            self.ended_at = end_time

    class FakeTracer:
        def __init__(self):
            self.span_name = None
            self.span = FakeSpan()

        def start_span(self, name, *, start_time):
            self.span_name = name
            self.start_time = start_time
            return self.span

    exporter = OpenTelemetryExporter(enabled=True, traces_enabled=True)
    exporter.tracer = FakeTracer()
    exporter._export_llm_call(
        LLMStreamingEvent(
            provider="openai",
            model="gpt-4.1",
            operation="response",
            input_tokens=4,
            output_tokens=2,
            latency_seconds=0.25,
        )
    )

    assert exporter.tracer.span_name == "gen_ai.response"
    assert exporter.tracer.span.attributes["gen_ai.system"] == "openai"
    assert exporter.tracer.span.attributes["gen_ai.request.model"] == "gpt-4.1"
    assert exporter.tracer.span.attributes["gen_ai.usage.input_tokens"] == 4
    assert exporter.tracer.span.attributes["gen_ai.usage.output_tokens"] == 2
    assert "llm.trace.id" in exporter.tracer.span.attributes
    assert (
        exporter.tracer.span.ended_at - exporter.tracer.start_time
        == 250_000_000
    )


@pytest.mark.opentelemetry
def test_pending_spans_expire_after_five_minutes(monkeypatch):
    current_time = [10.0]
    monkeypatch.setattr(
        otel_exporter_module.time,
        "monotonic",
        lambda: current_time[0],
    )
    exporter = OpenTelemetryExporter(enabled=True, traces_enabled=True)
    state = exporter._trace_state("trace")
    exporter._queue_pending_span(
        state,
        SpanEvent(
            trace_id="trace",
            span_id="span-1",
            operation_name="operation",
        ),
    )

    current_time[0] += otel_exporter_module._PENDING_SPAN_TTL_SECONDS
    exporter._prune_expired_traces()

    assert exporter._pending_span_count == 0
    assert "trace" not in exporter._traces
