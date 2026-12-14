from pathlib import Path

from aimonitor.configs.config import AIMonitorSettings, get_settings
from aimonitor.core.event import SignalType
from aimonitor.core.registry import registry
from aimonitor.exporters.file import FileExporter
from aimonitor.exporters.kafka import KafkaExporter
from aimonitor.exporters.opentelemetry import OpenTelemetryExporter
from aimonitor.exporters.prometheus import PrometheusExporter
from aimonitor.exporters.sqlite import SQLiteExporter
from aimonitor.utils.logger import setup_logging


async def initialize_monitor(config_path: str | Path | None = None) -> AIMonitorSettings:
    """Load runtime config and register only enabled exporters."""
    settings = get_settings()

    await registry.shutdown()
    settings.reset()


    if config_path is not None:
        path = Path(config_path)
        if path.suffix.lower() in {".yaml", ".yml"}:
            await settings.load_from_yaml(path)
        elif path.suffix.lower() == ".json":
            await settings.load_from_json(path)

    setup_logging(env_code=settings.app.env_code if settings.app.env_code is not None else "")

    exporters = []

    if settings.exporters.sqlite.enabled and settings.exporters.sqlite.uri is not None:
        exporters.append(
            SQLiteExporter(
                settings.exporters.sqlite.uri,
                table_names={
                    SignalType.MCPTOOL: settings.exporters.sqlite.tables.mcp_tool,
                    SignalType.TOOL_CALL: settings.exporters.sqlite.tables.tool_call,
                    SignalType.LLM_CALL: settings.exporters.sqlite.tables.llm_call,
                    SignalType.LLM_STREAMING_CALL: (
                        settings.exporters.sqlite.tables.llm_streaming_call
                    ),
                    SignalType.LOG: settings.exporters.sqlite.tables.log,
                    SignalType.METRIC: settings.exporters.sqlite.tables.metric,
                    SignalType.SPAN: settings.exporters.sqlite.tables.span,
                },
            )
        )

    if settings.exporters.kafka.enabled and settings.exporters.kafka.bootstrap_servers:
        kafka_settings = settings.get_kafka_config()
        kafka_topics = {
            "event": settings.exporters.kafka.topics.event,
            "tool_call": settings.exporters.kafka.topics.tool_call,
            "llm_call": settings.exporters.kafka.topics.llm_call,
            "llm_streaming_call": settings.exporters.kafka.topics.llm_streaming_call,
            "metric": settings.exporters.kafka.topics.metric,
            "log": settings.exporters.kafka.topics.log,
            "span": settings.exporters.kafka.topics.span,
        }
        exporters.append(
            KafkaExporter(
                kafka_configs=kafka_settings,
                max_workers=settings.exporters.kafka.producer.max_workers or 5,
                batch_size=settings.exporters.kafka.producer.batch_size or 10,
                buffer_timeout=settings.exporters.kafka.buffer_timeout if settings.exporters.kafka.buffer_timeout is not None else 1.0,
                topics={
                    SignalType.MCPTOOL: kafka_topics.get("event") or "",
                    SignalType.TOOL_CALL: kafka_topics.get("tool_call") or "",
                    SignalType.LLM_CALL: kafka_topics.get("llm_call") or "",
                    SignalType.LLM_STREAMING_CALL: (
                        kafka_topics.get("llm_streaming_call") or ""
                    ),
                    SignalType.METRIC: kafka_topics.get("metric") or "",
                    SignalType.LOG: kafka_topics.get("log") or "",
                    SignalType.SPAN: kafka_topics.get("span") or "",
                },
            )
        )

    if settings.exporters.otel.enabled:
        otel_exporter = OpenTelemetryExporter(
            enabled=True,
            service_name=settings.exporters.otel.service_name,
            span_prefix=settings.exporters.otel.span_prefix,
            endpoint=settings.exporters.otel.endpoint,
            headers={
                name: value.get_secret_value()
                for name, value in settings.exporters.otel.headers.items()
            },
            traces_enabled=settings.exporters.otel.signals.traces,
            metrics_enabled=settings.exporters.otel.signals.metrics,
            logs_enabled=settings.exporters.otel.signals.logs,
            metrics_export_interval_ms=settings.exporters.otel.metrics_export_interval_ms,
        )
        await otel_exporter.connect()
        exporters.append(otel_exporter)

    if settings.exporters.prometheus.enabled and settings.exporters.prometheus.url is not None:
        bearer_token = settings.exporters.prometheus.bearer_token
        exporters.append(
            PrometheusExporter(
                address=str(settings.exporters.prometheus.url),
                bearer_token=(
                    bearer_token.get_secret_value()
                    if bearer_token is not None
                    else None
                ),
            )
        )

    if settings.exporters.file.enabled and settings.exporters.file.path is not None:
        exporters.append(FileExporter(settings.exporters.file.path))

    for exporter in exporters:
        registry.register(exporter)

    return settings

async def shutdown_monitor() -> None:
    """Shutdown all registered exporters and the registry."""
    await registry.shutdown()
    settings = get_settings()
    settings.reset()
