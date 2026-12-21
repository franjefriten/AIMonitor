import asyncio

import pytest

import aimonitor.sdk.native.observability as observability_module
from aimonitor.core.event import SignalType
from aimonitor.sdk.native.observability import monitor
from aimonitor.exporters.base import BaseExporter
from aimonitor.core.registry import ExporterRegistry
from aimonitor.configs.config import get_settings
from aimonitor.utils.logger import logger


@pytest.mark.asyncio
async def test_observability_api_emits_event_log_and_metric_signals(monkeypatch):
    tracking = get_settings().tracking
    tracking.track_mcptools = True
    tracking.track_logs = True
    tracking.track_metrics = True
    captured = []

    class SpyExporter(BaseExporter):
        async def export(self, event_batch):
            captured.extend(event_batch)

        async def healthcheck(self):
            return True

        async def describe(self):
            return {"status": "healthy"}

        async def recover(self):
            return True

    registry = ExporterRegistry(batch_size=3, flush_delta=0.1, num_workers=1)
    registry._exporters = []
    registry.register(exporter=SpyExporter())
    monkeypatch.setattr(observability_module, "registry", registry)

    await monitor.emit_tool_execution_event("sample_tool", args={"name": "Ada"}, result={"ok": True})
    await monitor.log("hello from api", level="info", source="tests", environment="DEV")
    await monitor.record_metric("requests_total", 3, metric_type="counter", labels={"route": "/health"})

    await asyncio.sleep(0.3)
    await registry.shutdown()

    assert len(captured) == 3
    event_types = {signal.event_type for signal in captured}
    assert event_types == {SignalType.MCPTOOL, SignalType.LOG, SignalType.METRIC}

    event_signal = next(signal for signal in captured if signal.event_type == SignalType.MCPTOOL)
    assert event_signal.tool_name == "sample_tool"
    assert event_signal.result == {"ok": True}

    log_signal = next(signal for signal in captured if signal.event_type == SignalType.LOG)
    assert log_signal.message == "hello from api"
    assert log_signal.level == "info"

    metric_signal = next(signal for signal in captured if signal.event_type == SignalType.METRIC)
    assert metric_signal.value == 3
    assert metric_signal.metric_type == "counter"
    assert metric_signal.labels["route"] == "/health"
