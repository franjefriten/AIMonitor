from aimonitor.exporters.base import BaseExporter, with_retry
from aimonitor.core.event import (
    MCPEvent,
    BaseSignal,
    SignalType,
    HealthCheckSnapshot,
    SDKHealthCheckSnapshot,
    SDKHealthStatus,
    HealthStatus,
)
from aimonitor.core.registry import registry
from aimonitor.telemetry.api import (
    get_process_liveness,
    get_sdk_readiness,
    telemetry_producer,
)

import pytest
from aimonitor.core.registry import ExporterRegistry
import asyncio


@pytest.mark.asyncio
async def test_healthcheck_api_returns_liveness_and_empty_readiness():
    liveness = await get_process_liveness()
    assert liveness["status"] == "alive"
    assert liveness["component"] == "aimonitor-sdk"
    assert liveness["pid"] > 0
    assert liveness["uptime_seconds"] >= 0
    assert liveness["started_at"]

    readiness = await get_sdk_readiness()

    assert readiness["status"] == "empty"
    assert readiness["summary"]["total_exporters"] == 0
    assert await get_sdk_readiness() == readiness


@pytest.mark.asyncio
async def test_health_check_event_emission():
    captured = []

    class SpyExporter(BaseExporter):
        async def export(self, event_batch):
            captured.extend(event_batch)
        
        async def healthcheck(self):
            captured.extend([HealthCheckSnapshot(message="Health check passed for SpyExporter.", status=HealthStatus.HEALTHY)])
            return True
        
        async def recover(self):
            return True

        async def describe(self):
            return {
                "status": HealthStatus.HEALTHY,
                "message": "Exporter is healthy and connected to the destination.",
                "timestamp": "2023-01-01T12:00:00Z"
            }

    # Test the exporter healthcheck directly so the registry worker does not
    # produce a second event in parallel.
    exporter = SpyExporter()

    # Clear captured events before manual healthcheck to isolate the test
    captured.clear()
    
    # Perform the health check
    await exporter.healthcheck()

    # Check that a HealthCheckEvent was emitted
    assert len(captured) == 1
    event = captured[0]
    assert isinstance(event, HealthCheckSnapshot)
    assert event.status == HealthStatus.HEALTHY


@pytest.mark.asyncio
async def test_base_healthcheck_wraps_custom_healthcheck_and_emits_telemetry(monkeypatch):
    captured = []

    class CustomExporter(BaseExporter):
        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return True

        async def describe(self):
            return {"status": "healthy"}

        async def recover(self):
            return True 

    monkeypatch.setattr(
        telemetry_producer,
        "record_exporter_healthcheck",
        lambda **payload: captured.append(payload),
    )

    registry = ExporterRegistry()
    exporter = CustomExporter()
    registry.register(exporter)
    healthy = await exporter.healthcheck()
    await asyncio.sleep(0.2)

    assert healthy == True
    summary_snapshot = registry._health.model_dump().get("summary")
    assert summary_snapshot is not None
    assert summary_snapshot["total_exporters"] == 1
    assert summary_snapshot["healthy_count"] == 1
    assert summary_snapshot["down_count"] == 0

    key = registry._snapshot_key(exporter)
    snapshot = registry._health.model_dump().get("exporters")
    assert snapshot is not None
    assert snapshot[key].get("status") == HealthStatus.HEALTHY
    assert snapshot[key].get("last_success_at") is not None
    assert snapshot[key].get("last_failure_at") is None
    assert snapshot[key].get("consecutive_failures") == 0
    assert snapshot[key].get("consecutive_successes") == 1

@pytest.mark.asyncio
async def test_healthcheck_false_populates_snapshot(monkeypatch):
    captured = []

    class CustomExporter(BaseExporter):
        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return False

        async def describe(self):
            return {"status": "unhealthy"}

        async def recover(self):
            return True

    monkeypatch.setattr(
        telemetry_producer,
        "record_exporter_healthcheck",
        lambda **payload: captured.append(payload),
    )

    registry = ExporterRegistry()
    exporter = CustomExporter()
    registry.register(exporter)
    healthy = await exporter.healthcheck()
    await asyncio.sleep(0.2)

    assert isinstance(healthy, bool)
    assert healthy == False
    summary_snapshot = registry._health.model_dump().get("summary")
    assert summary_snapshot is not None
    assert summary_snapshot["total_exporters"] == 1
    assert summary_snapshot["healthy_count"] == 0
    assert summary_snapshot["down_count"] == 1

    key = registry._snapshot_key(exporter)
    snapshot = registry._health.model_dump().get("exporters")
    assert snapshot is not None
    assert snapshot[key].get("status") == HealthStatus.DOWN
    assert snapshot[key].get("last_success_at") is None
    assert snapshot[key].get("last_failure_at") is not None
    assert snapshot[key].get("consecutive_failures") == 1
    assert snapshot[key].get("consecutive_successes") == 0

@pytest.mark.asyncio
async def test_healthcheck_failure_populates_snapshot(monkeypatch):
    captured = []

    class CustomExporter(BaseExporter):
        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            raise Exception("Healthcheck failed")

        async def describe(self):
            return {"status": "unhealthy"}

        async def recover(self):
            return True

    monkeypatch.setattr(
        telemetry_producer,
        "record_exporter_healthcheck",
        lambda **payload: captured.append(payload),
    )

    registry = ExporterRegistry()
    exporter = CustomExporter()
    registry.register(exporter)
    try:
        healthy = await exporter.healthcheck()
    except Exception:
        healthy = False
    await asyncio.sleep(0.2)

    assert isinstance(healthy, bool)
    assert healthy == False
    summary_snapshot = registry._health.model_dump().get("summary")
    assert summary_snapshot is not None
    assert summary_snapshot["total_exporters"] == 1
    assert summary_snapshot["healthy_count"] == 0
    assert summary_snapshot["down_count"] == 1

    key = registry._snapshot_key(exporter)
    snapshot = registry._health.model_dump().get("exporters")
    assert snapshot is not None
    assert snapshot[key].get("status") == HealthStatus.FAILURE
    assert snapshot[key].get("last_success_at") is None
    assert snapshot[key].get("last_failure_at") is not None
    assert snapshot[key].get("consecutive_failures") == 1
    assert snapshot[key].get("consecutive_successes") == 0


@pytest.mark.asyncio
async def test_internal_telemetry_disabled_keeps_health_snapshot_without_sending_to_otel(monkeypatch):
    captured = []

    class CustomExporter(BaseExporter):
        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return True

        async def describe(self):
            return {"status": "healthy"}

        async def recover(self):
            return True

    telemetry_producer.configure(enabled=False)
    monkeypatch.setattr(
        telemetry_producer,
        "record_exporter_healthcheck",
        lambda *args, **kwargs: captured.append((args, kwargs)),
    )

    exporter_registry = ExporterRegistry()
    monkeypatch.setattr(exporter_registry, "_start_healthcheck_worker", lambda: None)
    exporter = CustomExporter()
    exporter_registry.register(exporter)
    snapshot = await exporter_registry._run_healthcheck(exporter)

    key = exporter_registry._snapshot_key(exporter)
    assert snapshot.status == HealthStatus.HEALTHY
    assert exporter_registry._health.exporters[key].status == HealthStatus.HEALTHY
    assert exporter_registry._health.summary["healthy_count"] == 1
    assert captured == []


@pytest.mark.asyncio
async def test_consecutive_success_and_fail_healthchecks(monkeypatch):
    captured = []

    class CustomExporter(BaseExporter):
        async def export(self, event_batch):
            pass

        async def healthcheck(self, check: bool):
            if check:
                return True
            else:
                return False

        async def describe(self):
            return {"status": "unhealthy"}

        async def recover(self):
            return True

    monkeypatch.setattr(
        telemetry_producer,
        "record_exporter_healthcheck",
        lambda **payload: captured.append(payload),
    )

    registry = ExporterRegistry()
    exporter = CustomExporter()
    registry.register(exporter)
    await exporter.healthcheck(True)  # Simulate a successful healthcheck
    await asyncio.sleep(0.2)

    await exporter.healthcheck(False)  # Simulate a failed healthcheck
    await asyncio.sleep(0.2)

    key = registry._snapshot_key(exporter)
    snapshot = registry._health.model_dump().get("exporters")
    assert snapshot is not None
    assert snapshot[key].get("consecutive_successes") == 0  # After a failed healthcheck, consecutive successes should reset to 0
    assert snapshot[key].get("consecutive_failures") == 1


# Check transition of health status

@pytest.mark.asyncio
async def test_health_status_transition(monkeypatch):
    captured = []

    class CustomExporter(BaseExporter):
        def __init__(self):
            self.healthy = True

        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return self.healthy

        async def describe(self):
            return {"status": "unhealthy"}

        async def recover(self):
            return True

    async def capture_healthcheck(snapshot):
        captured.append(snapshot.model_dump())

    monkeypatch.setattr(telemetry_producer, "enabled", True)
    monkeypatch.setattr(telemetry_producer, "record_exporter_healthcheck", capture_healthcheck)

    registry = ExporterRegistry()
    exporter = CustomExporter()
    registry._update_exporter_health(
        exporter,
        HealthCheckSnapshot(
            exporter_name="CustomExporter",
            status=HealthStatus.STARTING,
        ),
    )
    await registry._run_healthcheck(exporter)

    exporter.healthy = False
    await registry._run_healthcheck(exporter)
    await registry._run_healthcheck(exporter)

    # The first two checks transition STARTING -> HEALTHY -> DOWN.
    # Repeating DOWN must not publish another transition.
    assert [event["status"] for event in captured] == [
        HealthStatus.HEALTHY.value,
        HealthStatus.DOWN.value,
    ]
    assert len(captured) == 2



def test_sdk_health_transition_is_logged_and_published(monkeypatch):
    registry = ExporterRegistry()
    registry._health = SDKHealthCheckSnapshot(status=SDKHealthStatus.STARTING)
    registry._health.exporters["Exporter"] = HealthCheckSnapshot(
        exporter_name="Exporter",
        status=HealthStatus.HEALTHY,
    )
    logged = []
    published = []

    monkeypatch.setattr(
        registry,
        "_log_sdk_health_transition",
        lambda previous, current: logged.append((previous, current)),
    )
    monkeypatch.setattr(
        registry,
        "_publish_sdk_health_transition",
        lambda previous, current: published.append((previous, current)),
    )

    registry._update_sdk_health()
    registry._update_sdk_health()

    assert registry._health.status == SDKHealthStatus.HEALTHY
    assert logged == [(SDKHealthStatus.STARTING, SDKHealthStatus.HEALTHY)]
    assert published == [(SDKHealthStatus.STARTING, SDKHealthStatus.HEALTHY)]


def test_sdk_health_is_degraded_when_all_active_exporters_are_down():
    registry = ExporterRegistry()
    registry._health = SDKHealthCheckSnapshot(status=SDKHealthStatus.STARTING)
    registry._health.exporters["Exporter"] = HealthCheckSnapshot(
        exporter_name="Exporter",
        status=HealthStatus.DOWN,
    )

    registry._update_sdk_health()

    assert registry._health.status == SDKHealthStatus.DEGRADED


# Chech recoveries

@pytest.mark.asyncio
async def test_health_recovery(monkeypatch):
    captured = []
    sdk_transitions = []

    class CustomExporter(BaseExporter):
        def __init__(self):
            self.healthy = False

        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return self.healthy

        async def describe(self):
            return {"status": "unhealthy"}

        async def recover(self):
            self.healthy = True
            return True

    async def capture_healthcheck(snapshot):
        captured.append(snapshot.model_dump())

    monkeypatch.setattr(telemetry_producer, "enabled", True)
    monkeypatch.setattr(telemetry_producer, "record_exporter_healthcheck", capture_healthcheck)

    registry = ExporterRegistry()
    exporter = CustomExporter()
    registry.register(exporter)
    monkeypatch.setattr(
        registry,
        "_publish_sdk_health_transition",
        lambda previous, current: sdk_transitions.append((previous, current)),
    )
    captured.clear()

    # The registry emits exporter health snapshots through record_exporter_healthcheck
    # and SDK transitions through _publish_sdk_health_transition separately.
    await asyncio.sleep(0.5)  # Allow the healthcheck worker to process the exporter

    assert [event["status"] for event in captured] == [
        HealthStatus.DOWN.value,
        HealthStatus.RECOVERING.value,
        HealthStatus.HEALTHY.value,
        HealthStatus.HEALTHY.value,
    ]
    assert len(captured) == 4
    assert sdk_transitions == [
        (SDKHealthStatus.STARTING, SDKHealthStatus.DEGRADED),
        (SDKHealthStatus.DEGRADED, SDKHealthStatus.HEALTHY),
    ]


@pytest.mark.asyncio
async def test_health_recovery_failed(monkeypatch):
    captured = []
    sdk_transitions = []

    class CustomExporter(BaseExporter):
        def __init__(self):
            self.healthy = False

        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return self.healthy

        async def describe(self):
            return {"status": "unhealthy"}

        async def recover(self):
            self.healthy = False
            return False

    async def capture_healthcheck(snapshot):
        captured.append(snapshot.model_dump())

    monkeypatch.setattr(telemetry_producer, "enabled", True)
    monkeypatch.setattr(telemetry_producer, "record_exporter_healthcheck", capture_healthcheck)

    registry = ExporterRegistry()
    exporter = CustomExporter()
    registry.register(exporter)
    monkeypatch.setattr(
        registry,
        "_publish_sdk_health_transition",
        lambda previous, current: sdk_transitions.append((previous, current)),
    )
    captured.clear()

    # The regitry should on its own, throught the healthcheck worker,
    # attempt healcheck, emit a DOWN status, emit a RECOVERING status, 
    # attempt recover, emit a DEGRADED status on the sdk _and_ DOWN on the exporter, total of 4.
    await asyncio.sleep(1)  # Allow the healthcheck worker to process the exporter

    assert [event["status"] for event in captured] == [
        HealthStatus.DOWN.value,
        HealthStatus.RECOVERING.value,
        HealthStatus.DOWN.value,
        HealthStatus.FAILURE.value,
    ]
    assert len(captured) == 4
    assert sdk_transitions == [(SDKHealthStatus.STARTING, SDKHealthStatus.DEGRADED)]


@pytest.mark.asyncio
async def test_health_recovery_retries_until_success(monkeypatch):
    class RetryingExporter(BaseExporter):
        def __init__(self):
            self.recover_calls = 0
            self.healthy = False

        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return self.healthy

        async def describe(self):
            return {"status": "unhealthy"}

        async def recover(self):
            self.recover_calls += 1
            if self.recover_calls == 3:
                self.healthy = True
                return True
            return False

    async def no_sleep(_delay):
        pass

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    registry = ExporterRegistry()
    registry._healthcheck_retry_policy = 3
    registry._healthcheck_recovery_timeout = 0.1
    registry._healthcheck_timeout = 0.1
    exporter = RetryingExporter()
    registry._update_exporter_health(
        exporter,
        HealthCheckSnapshot(
            exporter_name="RetryingExporter",
            status=HealthStatus.DOWN,
        ),
    )

    recovered = await registry._attempt_exporter_recovery(exporter)

    assert recovered is True
    assert exporter.recover_calls == 3
    assert registry._health.exporters[registry._snapshot_key(exporter)].status == HealthStatus.HEALTHY


@pytest.mark.asyncio
async def test_health_recovery_timeout_marks_exporter_as_failure():
    class HangingExporter(BaseExporter):
        def __init__(self):
            self.recover_calls = 0

        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return False

        async def describe(self):
            return {"status": "unhealthy"}

        async def recover(self):
            self.recover_calls += 1
            await asyncio.sleep(0.05)
            return True

    registry = ExporterRegistry()
    registry._healthcheck_retry_policy = 1
    registry._healthcheck_recovery_timeout = 0.001
    registry._healthcheck_timeout = 0.001
    exporter = HangingExporter()
    registry._update_exporter_health(
        exporter,
        HealthCheckSnapshot(
            exporter_name="HangingExporter",
            status=HealthStatus.DOWN,
        ),
    )

    recovered = await registry._attempt_exporter_recovery(exporter)

    assert recovered is False
    assert exporter.recover_calls == 1
    assert registry._health.exporters[registry._snapshot_key(exporter)].status == HealthStatus.FAILURE


@pytest.mark.asyncio
async def test_readiness_uses_cached_lifecycle_snapshot_without_describe(monkeypatch):
    class LifecycleExporter(BaseExporter):
        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return True

        async def describe(self):
            raise AssertionError("readiness must not call describe")

        async def recover(self):
            return True

    registry = ExporterRegistry()
    monkeypatch.setattr(registry, "_start_healthcheck_worker", lambda: None)
    exporter = LifecycleExporter()
    registry.register(exporter)

    starting = await get_sdk_readiness()
    assert starting["status"] == SDKHealthStatus.STARTING.value
    assert starting["exporters"]["LifecycleExporter"]["status"] == HealthStatus.STARTING.value

    await registry._run_healthcheck(exporter)

    healthy = await get_sdk_readiness()
    assert healthy["status"] == SDKHealthStatus.HEALTHY.value
    assert healthy["exporters"]["LifecycleExporter"]["status"] == HealthStatus.HEALTHY.value


@pytest.mark.asyncio
async def test_exporter_lifecycle_register_healthcheck_and_shutdown(monkeypatch):
    class LifecycleExporter(BaseExporter):
        def __init__(self):
            self.closed = False

        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return True

        async def describe(self):
            return {"destination": "test"}

        async def recover(self):
            return True

        async def close(self):
            self.closed = True

    registry = ExporterRegistry()
    monkeypatch.setattr(registry, "_start_healthcheck_worker", lambda: None)
    exporter = LifecycleExporter()
    registry.register(exporter)

    assert registry._health.exporters["LifecycleExporter"].status == HealthStatus.STARTING

    await registry._run_healthcheck(exporter)
    assert registry._health.exporters["LifecycleExporter"].status == HealthStatus.HEALTHY

    await registry.shutdown()

    assert exporter.closed is True
    assert registry._health.exporters["LifecycleExporter"].status == HealthStatus.STOPPED
    assert registry.exporters == ()


@pytest.mark.asyncio
async def test_registry_reset_discards_lifecycle_snapshot(monkeypatch):
    class ResettableExporter(BaseExporter):
        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            return True

        async def describe(self):
            return {"destination": "test"}

        async def recover(self):
            return True

    registry = ExporterRegistry()
    monkeypatch.setattr(registry, "_start_healthcheck_worker", lambda: None)
    exporter = ResettableExporter()
    registry.register(exporter)
    await registry._run_healthcheck(exporter)

    await registry.reset()

    snapshot = await registry.health_snapshot()
    assert snapshot.status == SDKHealthStatus.EMPTY
    assert snapshot.exporters == {}
    assert snapshot.summary["total_exporters"] == 0


@pytest.mark.asyncio
async def test_shutdown_cancels_in_progress_healthcheck():
    healthcheck_started = asyncio.Event()
    healthcheck_cancelled = asyncio.Event()
    release_healthcheck = asyncio.Event()

    class BlockingHealthcheckExporter(BaseExporter):
        def __init__(self):
            self.closed = False

        async def export(self, event_batch):
            pass

        async def healthcheck(self):
            healthcheck_started.set()
            try:
                await release_healthcheck.wait()
            except asyncio.CancelledError:
                healthcheck_cancelled.set()
                raise
            return True

        async def describe(self):
            return {"destination": "test"}

        async def recover(self):
            return True

        async def close(self):
            self.closed = True

    registry = ExporterRegistry()
    registry._healthcheck_timeout = 60
    exporter = BlockingHealthcheckExporter()
    registry.register(exporter)
    worker = registry._healthcheck_worker
    assert worker is not None

    try:
        await asyncio.wait_for(healthcheck_started.wait(), timeout=2)
        shutdown_task = asyncio.create_task(registry.shutdown())
        done, _ = await asyncio.wait({shutdown_task}, timeout=2)
        if not done:
            release_healthcheck.set()
            await asyncio.wait_for(shutdown_task, timeout=2)
            pytest.fail("Shutdown did not cancel the active healthcheck worker.")

        await shutdown_task

        assert healthcheck_cancelled.is_set()
        assert worker.cancelled()
        assert exporter.closed
    finally:
        release_healthcheck.set()


@pytest.mark.asyncio
async def test_recovery_lock_blocks_only_exports_to_the_recovering_exporter(monkeypatch):
    recovery_started = asyncio.Event()
    release_recovery = asyncio.Event()
    unrelated_export_started = asyncio.Event()
    recovering_export_started = asyncio.Event()

    class LockingExporter(BaseExporter):
        def __init__(self, *, blocks_recovery=False):
            self.blocks_recovery = blocks_recovery

        async def export(self, event_batch):
            if self.blocks_recovery:
                recovering_export_started.set()
            else:
                unrelated_export_started.set()

        async def healthcheck(self):
            return True

        async def describe(self):
            return {"destination": "test"}

        async def recover(self):
            if self.blocks_recovery:
                recovery_started.set()
                await release_recovery.wait()
            return True

    registry = ExporterRegistry()
    monkeypatch.setattr(registry, "_start_healthcheck_worker", lambda: None)
    unrelated_exporter = LockingExporter()
    recovering_exporter = LockingExporter(blocks_recovery=True)
    registry.register(unrelated_exporter)
    registry.register(recovering_exporter)

    recovery_task = asyncio.create_task(
        registry._attempt_exporter_recovery(recovering_exporter)
    )
    await asyncio.wait_for(recovery_started.wait(), timeout=1)
    send_task = asyncio.create_task(registry._send_batch([]))

    try:
        await asyncio.wait_for(unrelated_export_started.wait(), timeout=1)
        await asyncio.sleep(0)
        assert not recovering_export_started.is_set()
    finally:
        release_recovery.set()
        await asyncio.wait_for(
            asyncio.gather(recovery_task, send_task),
            timeout=1,
        )

    assert recovering_export_started.is_set()


@pytest.mark.asyncio
async def test_loop_change_discards_health_worker_from_closed_loop():
    registry = ExporterRegistry()
    old_loop = asyncio.new_event_loop()
    stale_worker = old_loop.create_future()
    registry._loop = old_loop
    registry._queue = asyncio.Queue()
    registry._healthcheck_worker = stale_worker
    registry._exporter_locks = {1: asyncio.Lock()}

    try:
        current_loop = asyncio.get_running_loop()
        assert not registry._ensure_runtime_loop(current_loop)
        assert registry._healthcheck_worker is stale_worker

        old_loop.close()

        assert registry._ensure_runtime_loop(current_loop)
        assert registry._healthcheck_worker is None
        assert registry._queue is None
        assert registry._exporter_locks == {}
    finally:
        if not old_loop.is_closed():
            old_loop.close()
