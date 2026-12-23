from enum import Enum
from functools import lru_cache
import asyncio
import json
from logging import config, getLogger
import os
from pathlib import Path
import re
import socket
from typing import Annotated, Any, Optional
from urllib.parse import urlparse

import yaml
from pydantic import (
    AliasChoices,
    AnyUrl,
    BaseModel,
    Field,
    HttpUrl,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from aimonitor.core.exceptions import EnvSecretNotFoundError


_VALID_URLS = ("mongodb://", "redis://", "postgres://", "postgresql://", "http://", "https://")
_SECRET_REFERENCE_PREFIX = "$secrets."


def _read_yaml_config(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _read_json_config(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
_SECRET_REFERENCE_PATTERN = re.compile(r"\$secrets\.([A-Za-z_][A-Za-z0-9_]*)")

_ENV_CODE_ALIASES = ("env", "envCode", "env-code", "env_code", "environment")
_LOGGER_LEVEL_ALIASES = ("log", "logger", "log-level", "log_level", "logLevel")
_TRACK_METRICS_ALIASES = ("metrics", "track_metrics", "trackMetrics", "track-metrics")
_TRACK_MCP_ALIASES = (
    "mcp",
    "track_mcp",
    "trackMcp",
    "track-mcp",
)
_TRACK_LOGS_ALIASES = ("logs", "track_logs", "trackLogs", "track-logs")
_TRACK_SPANS_ALIASES = ("spans", "track_spans", "trackSpans", "track-spans")
_TRACK_TOKENS_ALIASES = ("tokens", "track_tokens", "trackTokens", "track-tokens")
_TRACK_TOOL_CALLS_ALIASES = (
    "tool_calls",
    "track_tool_calls",
    "trackToolCalls",
    "track-tool-calls",
)
_HEALTHCHECK_ENABLED_ALIASES = (
    "healthcheck_enabled",
    "healthcheck-enabled",
    "healthcheckEnabled",
    "exporter_healthcheck_enabled",
    "exporterHealthcheckEnabled",
    "enable_healthcheck",
    "enableHealthcheck",
)
_HEALTHCHECK_INTERVAL_ALIASES = (
    "healthcheck_interval",
    "healthcheck-interval",
    "healthcheckInterval",
    "exporter_healthcheck_interval",
    "exporterHealthcheckInterval",
)
_HEALTHCHECK_TIMEOUT_ALIASES = (
    "healthcheck_timeout",
    "healthcheck-timeout",
    "healthcheckTimeout",
    "exporter_healthcheck_timeout",
    "exporterHealthcheckTimeout",
)
_HEALTHCHECK_RETRY_POLICY_ALIASES = (
    "healthcheck_retry_policy",
    "healthcheck-retry-policy",
    "healthcheckRetryPolicy",
    "exporter_healthcheck_retry_policy",
    "exporterHealthcheckRetryPolicy",
)
_HEALTHCHECK_RECOVERY_TIMEOUT_ALIASES = (
    "healthcheck_recovery_timeout",
    "healthcheck-recovery-timeout",
    "healthcheckRecoveryTimeout",
    "exporter_healthcheck_recovery_timeout",
    "exporterHealthcheckRecoveryTimeout",
)
_SENSITIVE_KEYS_ALIASES = ("sensitive_keys", "sensitive-keys", "sensitiveKeys")
_RETRIES_POLICY_ALIASES = ("retries_policy", "retries-policy", "retriesPolicy", "retries")
_FILE_PATH_ALIASES = ("file_path", "file-path", "filePath", "log_path", "log-path", "logPath")
_MAX_FILE_SIZE_ALIASES = ("max_mb_per_file", "max-mb-per-file", "maxMbPerFile", "max_mb", "max-mb", "maxMb")
_SQLITE_URI_ALIASES = ("sqlite_uri", "sqlite-uri", "sqliteUri")
_PROMETHEUS_TOKEN_ALIASES = (
    "bearer_token",
    "prometheus_bearer_token",
    "prometheus-bearer-token",
    "prometheusBearerToken",
)
_OTEL_ENABLED_ALIASES = (
    "enabled",
    "otel_mcp_exporter_enabled",
    "otel-mcp-exporter-enabled",
    "otelMcpExporterEnabled",
    "otel_exporter",
    "open_telemetry_exporter",
    "openTelemetryExporter",
    "mcp_otel_exporter",
    "mcp-otel-exporter",
)
_OTEL_SERVICE_NAME_ALIASES = (
    "service_name",
    "otel_mcp_service_name",
    "otel-mcp-service-name",
    "otelMcpServiceName",
    "otel_service_name",
    "serviceName",
)
_OTEL_SPAN_PREFIX_ALIASES = (
    "span_prefix",
    "otel_mcp_span_prefix",
    "otel-mcp-span-prefix",
    "otelMcpSpanPrefix",
    "otel_span_prefix",
    "spanPrefix",
)
_ALLOWED_HEADERS_ALIASES = (
    "allowed-headers",
    "allowedHeaders"
)

def _resolve_secret_references(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _resolve_secret_references(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve_secret_references(item) for item in value]
    if not isinstance(value, str) or _SECRET_REFERENCE_PREFIX not in value:
        return value

    references = list(_SECRET_REFERENCE_PATTERN.finditer(value))
    if value.count(_SECRET_REFERENCE_PREFIX) != len(references):
        raise EnvSecretNotFoundError(
            "Invalid secret reference; expected '$secrets.ENV_VAR_NAME'."
        )

    def replace_reference(match: re.Match[str]) -> str:
        env_name = match.group(1)
        secret = os.environ.get(env_name)
        if not secret:
            raise ValueError(
                f"Required secret environment variable '{env_name}' is not set."
            )
        return secret

    return _SECRET_REFERENCE_PATTERN.sub(replace_reference, value)


def _wrap_secret_headers(value: Any) -> dict[str, SecretStr]:
    if not isinstance(value, dict):
        raise ValueError("OTLP headers must be a mapping of names to string values.")
    if any(
        not isinstance(name, str)
        or not name
        or not isinstance(header_value, (str, SecretStr))
        for name, header_value in value.items()
    ):
        raise ValueError("OTLP header names must be non-empty and values must be strings.")
    return {
        name: header_value if isinstance(header_value, SecretStr) else SecretStr(header_value)
        for name, header_value in value.items()
    }


def _validate_service_url(value: Any) -> Any:
    if value is None or value == "":
        return None
    if isinstance(value, AnyUrl):
        value = str(value)
    if not isinstance(value, str):
        raise ValueError(f"URL value must be a string, got {type(value)}")
    parsed = urlparse(value)
    if (
        not parsed.scheme
        or not parsed.netloc
        or not any(value.startswith(prefix) for prefix in _VALID_URLS)
    ):
        raise ValueError(f"Invalid URL for service: {value}")
    return value


def _normalize_file_data(
    data: Any,
    *,
    resolve_secrets: bool,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Configuration file must contain a mapping at its root.")

    normalized = dict(data)

    exporters = normalized.get("exporters")
    if isinstance(exporters, dict):
        exporters = dict(exporters)
        kafka = exporters.get("kafka")
        if isinstance(kafka, dict) and isinstance(kafka.get("sasl"), dict):
            kafka = dict(kafka)
            sasl = kafka.pop("sasl")
            for name in ("mechanism", "username", "password"):
                field_name = f"sasl_{name}"
                if name in sasl and field_name not in kafka:
                    kafka[field_name] = sasl[name]
            exporters["kafka"] = kafka
        normalized["exporters"] = exporters

    if resolve_secrets:
        return _resolve_secret_references(normalized)
    return normalized


class _VALID_ENV_CODE(str, Enum):
    DEV = "DEV"
    STG = "STG"
    PRO = "PRO"


class ConfigModel(BaseModel):
    model_config = {
        "populate_by_name": True,
        "extra": "ignore",
    }


class AppSettings(ConfigModel):
    env_code: Optional[_VALID_ENV_CODE] = Field(
        default=_VALID_ENV_CODE.DEV,
        validation_alias=AliasChoices(*_ENV_CODE_ALIASES),
        description="Environment code used for configs such as logs",
    )
    logger_level: str = Field(
        default="INFO",
        validation_alias=AliasChoices(*_LOGGER_LEVEL_ALIASES),
        description="Logger level used for the module inner console logs",
    )

    @property
    def env(self) -> str | None:
        return self.env_code.value if self.env_code is not None else None

    @field_validator("env_code", mode="before")
    @classmethod
    def normalize_env_code(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.upper()
        return value


class TrackingSettings(ConfigModel):
    enabled: bool = Field(default=False, description="Whether general tracking is enabled")
    track_metrics: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_TRACK_METRICS_ALIASES),
        description="Whether metrics are tracked",
    )
    track_mcp: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_TRACK_MCP_ALIASES),
        description="Whether MCP events are tracked",
    )
    track_logs: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_TRACK_LOGS_ALIASES),
        description="Whether logs are tracked",
    )
    track_spans: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_TRACK_SPANS_ALIASES),
        description="Whether tracing spans are tracked",
    )
    track_tokens: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_TRACK_TOKENS_ALIASES),
        description="Whether LLM usage events are tracked",
    )
    track_tool_calls: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_TRACK_TOOL_CALLS_ALIASES),
        description="Whether LLM-requested tool call events are tracked",
    )


class HealthSettings(ConfigModel):
    healthcheck_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_HEALTHCHECK_ENABLED_ALIASES),
        description="Whether the background exporter healthcheck loop is enabled",
    )
    healthcheck_interval: float = Field(
        default=60,
        ge=1,
        validation_alias=AliasChoices(*_HEALTHCHECK_INTERVAL_ALIASES),
        description="Seconds between exporter health checks",
    )
    healthcheck_timeout: float = Field(
        default=10,
        ge=1,
        validation_alias=AliasChoices(*_HEALTHCHECK_TIMEOUT_ALIASES),
        description="Timeout in seconds for each exporter health check",
    )
    healthcheck_retry_policy: int = Field(
        default=3,
        ge=0,
        validation_alias=AliasChoices(*_HEALTHCHECK_RETRY_POLICY_ALIASES),
        description="Retry policy for exporter health checks",
    )
    healthcheck_recovery_timeout: float = Field(
        default=10,
        ge=1,
        validation_alias=AliasChoices(*_HEALTHCHECK_RECOVERY_TIMEOUT_ALIASES),
        description="Timeout in seconds for exporter recovery attempts",
    )


class SecuritySettings(ConfigModel):
    sensitive_keys: Annotated[set[str], NoDecode] = Field(
        default_factory=lambda: {
            "password",
            "token",
            "api_key",
            "secret",
            "apikey",
            "authorization",
            "access_token",
            "client_secret",
            "private_key",
            "credentials",
        },
        validation_alias=AliasChoices(*_SENSITIVE_KEYS_ALIASES),
        description="Sensitive keys to censor in data",
    )

    @field_validator("sensitive_keys", mode="before")
    @classmethod
    def normalize_sensitive_keys(cls, value: Any) -> set[str]:
        if value is None:
            return set()
        if isinstance(value, str):
            return {item.strip().lower() for item in value.split(",") if item.strip()}
        if isinstance(value, (list, tuple, set)):
            return {str(item).strip().lower() for item in value if str(item).strip()}
        raise ValueError("sensitive_keys must be a string, list, tuple, or set")


class KafkaProducerSettings(ConfigModel):
    acks: Optional[str] = None
    linger_ms: Optional[int] = Field(default=None, ge=0)
    compression: Optional[str] = None
    max_workers: Optional[int] = Field(default=None, ge=1)
    batch_size: Optional[int] = Field(default=None, ge=1)
    retries: Optional[int] = Field(default=None, ge=0)


class KafkaTopicsSettings(ConfigModel):
    event: Optional[str] = None
    tool_call: Optional[str] = None
    llm_call: Optional[str] = None
    llm_streaming_call: Optional[str] = None
    metric: Optional[str] = None
    log: Optional[str] = None
    span: Optional[str] = None


class KafkaExporterSettings(ConfigModel):
    enabled: bool = False
    bootstrap_servers: Optional[str] = None
    security_protocol: Optional[str] = None
    sasl_mechanism: Optional[str] = None
    sasl_username: Optional[SecretStr] = None
    sasl_password: Optional[SecretStr] = None
    group_id: str = "aimonitor-group"
    auto_offset_reset: Optional[str] = "earliest"
    retry_policy: Optional[int] = Field(default=3, ge=0)
    delivery_timeout_ms: Optional[int] = Field(default=120000, ge=1)
    request_timeout_ms: Optional[int] = Field(default=30000, ge=1)
    socket_timeout_ms: Optional[int] = Field(default=30000, ge=1)
    reconnect_backoff_ms: Optional[int] = Field(default=1000, ge=0)
    reconnect_backoff_max_ms: Optional[int] = Field(default=30000, ge=0)
    max_in_flight_requests_per_connection: Optional[int] = Field(default=5, ge=1)
    buffer_timeout: Optional[float] = Field(default=1.0, ge=0)
    topics: KafkaTopicsSettings = Field(default_factory=KafkaTopicsSettings)
    producer: KafkaProducerSettings = Field(default_factory=KafkaProducerSettings)

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_fields(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        sasl = normalized.pop("sasl", None)
        if isinstance(sasl, dict):
            for name in ("mechanism", "username", "password"):
                field_name = f"sasl_{name}"
                if name in sasl and field_name not in normalized:
                    normalized[field_name] = sasl[name]

        producer = dict(normalized.get("producer") or {})
        for name in ("max_workers", "batch_size"):
            if name in normalized and name not in producer:
                producer[name] = normalized[name]
        if normalized.get("retry_policy") is not None and "retries" not in producer:
            producer["retries"] = normalized["retry_policy"]
        normalized["producer"] = producer
        return normalized


class _ServiceExporterSettings(ConfigModel):
    enabled: bool = False
    url: Optional[AnyUrl] = None

    @field_validator("url", mode="before")
    @classmethod
    def validate_url(cls, value: Any) -> Any:
        return _validate_service_url(value)


class RedisExporterSettings(_ServiceExporterSettings):
    pass


class PrometheusExporterSettings(ConfigModel):
    enabled: bool = False
    url: Optional[HttpUrl] = None
    bearer_token: Optional[SecretStr] = Field(
        default=None,
        validation_alias=AliasChoices(*_PROMETHEUS_TOKEN_ALIASES),
    )


class FileExporterSettings(ConfigModel):
    enabled: bool = False
    path: Optional[Path] = Field(
        default=Path("./logs"),
        validation_alias=AliasChoices("path", *_FILE_PATH_ALIASES),
    )
    max_mb_per_file: float = Field(
        default=10.0,
        gt=0,
        validation_alias=AliasChoices("max_mb_per_file", *_MAX_FILE_SIZE_ALIASES),
    )


class SQLiteTableSettings(ConfigModel):
    mcp: str = Field(
        default="aimonitor_mcp",
        validation_alias=AliasChoices("mcp", "event"),
    )
    tool_call: str = "aimonitor_tool_call"
    llm_call: str = "aimonitor_llm_call"
    llm_streaming_call: str = "aimonitor_llm_streaming_call"
    log: str = "aimonitor_log"
    metric: str = "aimonitor_metric"
    span: str = "aimonitor_span"

    @field_validator("*")
    @classmethod
    def validate_table_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("SQLite table names must not be empty.")
        return value

    @model_validator(mode="after")
    def validate_unique_table_names(self) -> "SQLiteTableSettings":
        names = [
            self.mcp,
            self.tool_call,
            self.llm_call,
            self.llm_streaming_call,
            self.log,
            self.metric,
            self.span,
        ]
        if len({name.lower() for name in names}) != len(names):
            raise ValueError("SQLite table names must be unique.")
        return self


class SQLiteExporterSettings(ConfigModel):
    enabled: bool = False
    uri: Optional[Path] = Field(
        default=None,
        validation_alias=AliasChoices("uri", *_SQLITE_URI_ALIASES),
    )
    tables: SQLiteTableSettings = Field(default_factory=SQLiteTableSettings)


class OpenTelemetrySignalsSettings(ConfigModel):
    traces: bool = False
    metrics: bool = False
    logs: bool = False


class OpenTelemetryExporterSettings(ConfigModel):
    enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_OTEL_ENABLED_ALIASES),
    )
    service_name: str = Field(
        default="aimonitor-mcp",
        validation_alias=AliasChoices(*_OTEL_SERVICE_NAME_ALIASES),
    )
    span_prefix: str = Field(
        default="mcp.tool",
        validation_alias=AliasChoices(*_OTEL_SPAN_PREFIX_ALIASES),
    )
    endpoint: str = "http://localhost:4318"
    headers: dict[str, SecretStr] = Field(default_factory=dict)
    signals: OpenTelemetrySignalsSettings = Field(
        default_factory=OpenTelemetrySignalsSettings
    )
    metrics_export_interval_ms: int = Field(default=60_000, ge=1)

    @field_validator("headers", mode="before")
    @classmethod
    def validate_headers(cls, value: Any) -> dict[str, SecretStr]:
        return _wrap_secret_headers(value)


class ExporterSettings(ConfigModel):
    retries_policy: int = Field(
        default=3,
        ge=0,
        validation_alias=AliasChoices(*_RETRIES_POLICY_ALIASES),
        description="Number of retries for exporters",
    )
    redis: RedisExporterSettings = Field(default_factory=RedisExporterSettings)
    mongodb: RedisExporterSettings = Field(default_factory=RedisExporterSettings)
    postgres: RedisExporterSettings = Field(default_factory=RedisExporterSettings)
    prometheus: PrometheusExporterSettings = Field(
        default_factory=PrometheusExporterSettings
    )
    kafka: KafkaExporterSettings = Field(default_factory=KafkaExporterSettings)
    otel: OpenTelemetryExporterSettings = Field(
        default_factory=OpenTelemetryExporterSettings
    )
    file: FileExporterSettings = Field(default_factory=FileExporterSettings)
    sqlite: SQLiteExporterSettings = Field(default_factory=SQLiteExporterSettings)


# External providers

class _ExternalProviderSettings(ConfigModel):
    enabled: bool = Field(default=False, validation_alias="enabled")

class FastMCPEventTypeSettings(ConfigModel):
    tools: bool = Field(default=False, validation_alias="tools")
    resources: bool = Field(default=False, validation_alias="resources")
    prompts: bool = Field(default=False, validation_alias="prompts")
    notifications: bool = Field(default=False, validation_alias="notifications")
    other_notifications: bool = Field(default=False, validation_alias="other_notifications")
    discovery: bool = Field(default=False, validation_alias="discovery")

class FastMCPDataTypeSettings(ConfigModel):
    arguments: bool = Field(default=False, validation_alias="arguments")
    results: bool = Field(default=False, validation_alias="results")
    headers: bool = Field(default=False, validation_alias="headers")
    allowed_headers: list = Field(default_factory=list, validation_alias=AliasChoices(*_ALLOWED_HEADERS_ALIASES))

class FastMCPProviderSettings(_ExternalProviderSettings):
    events: FastMCPEventTypeSettings = Field(default_factory=FastMCPEventTypeSettings)
    capture: FastMCPDataTypeSettings = Field(default_factory=FastMCPDataTypeSettings)

class ProviderSettings(ConfigModel):
    fastmcp: FastMCPProviderSettings = Field(default_factory=FastMCPProviderSettings)

class AIMonitorSettings(BaseSettings):
    """Application configuration loaded from nested models and layered sources."""

    model_config = SettingsConfigDict(
        env_prefix="AIMONITOR__",
        env_nested_delimiter="__",
        env_file=(".env.prod", ".env.stg", ".env.dev", ".env.local", ".env"),
        populate_by_name=True,
        extra="ignore",
    )

    app: AppSettings = Field(default_factory=AppSettings)
    tracking: TrackingSettings = Field(default_factory=TrackingSettings)
    health: HealthSettings = Field(default_factory=HealthSettings)
    security: SecuritySettings = Field(default_factory=SecuritySettings)
    exporters: ExporterSettings = Field(default_factory=ExporterSettings)
    providers: ProviderSettings = Field(default_factory=ProviderSettings) 

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            env_settings,
            dotenv_settings,
            init_settings,
            file_secret_settings,
        )

    def _replace_with(self, fresh_settings: "AIMonitorSettings") -> None:
        object.__setattr__(self, "__dict__", fresh_settings.__dict__.copy())
        object.__setattr__(
            self,
            "__pydantic_fields_set__",
            fresh_settings.model_fields_set.copy(),
        )

    def reset(self) -> None:
        """Restore defaults and current environment values in-place."""
        self._replace_with(type(self)())

    def _load_data(self, data: Any, *, resolve_secrets: bool) -> None:
        normalized = _normalize_file_data(data, resolve_secrets=resolve_secrets)
        fresh_settings = type(self)(**normalized)
        self._replace_with(fresh_settings)

    async def load_from_yaml(self, yaml_file_path: str | Path) -> None:
        yaml_file_path = Path(yaml_file_path)
        try:
            data = await asyncio.to_thread(_read_yaml_config, yaml_file_path)
        except FileNotFoundError as exc:
            config_logger.error("YAML config file was not found")
            raise FileNotFoundError("YAML config file was not found") from exc

        self._load_data(data, resolve_secrets=True)
        config_logger.info("YAML config file was loaded into AIMonitor settings")

    async def load_from_json(self, json_file_path: str | Path) -> None:
        json_file_path = Path(json_file_path)
        try:
            data = await asyncio.to_thread(_read_json_config, json_file_path)
        except FileNotFoundError as exc:
            config_logger.error("JSON config file was not found")
            raise FileNotFoundError("JSON config file was not found") from exc

        self._load_data(data, resolve_secrets=False)
        config_logger.info("JSON config file was loaded into AIMonitor settings")

    @staticmethod
    def _unwrap_secret(value: Optional[SecretStr | str]) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            return value.get_secret_value()
        return value

    def get_kafka_config(self) -> dict[str, Any]:
        """Return the exact producer configuration expected by confluent-kafka."""
        kafka = self.exporters.kafka
        producer = kafka.producer
        conf = {
            "bootstrap.servers": kafka.bootstrap_servers,
            "security.protocol": kafka.security_protocol,
            "client.id": socket.gethostname(),
            "auto.offset.reset": kafka.auto_offset_reset,
            "acks": producer.acks if producer.acks is not None else "all",
            "enable.idempotence": True,
            "retries": producer.retries if producer.retries is not None else 3,
            "max.in.flight.requests.per.connection": (
                kafka.max_in_flight_requests_per_connection
                if kafka.max_in_flight_requests_per_connection is not None
                else 5
            ),
            "linger.ms": producer.linger_ms if producer.linger_ms is not None else 5,
            "compression.type": (
                producer.compression if producer.compression is not None else "none"
            ),
            "delivery.timeout.ms": (
                kafka.delivery_timeout_ms
                if kafka.delivery_timeout_ms is not None
                else 120000
            ),
            "request.timeout.ms": (
                kafka.request_timeout_ms
                if kafka.request_timeout_ms is not None
                else 30000
            ),
            "socket.timeout.ms": (
                kafka.socket_timeout_ms
                if kafka.socket_timeout_ms is not None
                else 30000
            ),
            "reconnect.backoff.ms": (
                kafka.reconnect_backoff_ms
                if kafka.reconnect_backoff_ms is not None
                else 1000
            ),
            "reconnect.backoff.max.ms": (
                kafka.reconnect_backoff_max_ms
                if kafka.reconnect_backoff_max_ms is not None
                else 30000
            ),
        }

        if kafka.sasl_mechanism:
            conf["sasl.mechanism"] = kafka.sasl_mechanism
        if kafka.sasl_username:
            conf["sasl.username"] = self._unwrap_secret(kafka.sasl_username)
        if kafka.sasl_password:
            conf["sasl.password"] = self._unwrap_secret(kafka.sasl_password)

        return conf


@lru_cache
def get_settings() -> AIMonitorSettings:
    return AIMonitorSettings()


settings = get_settings()


LOGGING_CONFIG = {
    "version": 1,
    "disable_existing_config_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s [%(levelname)s] %(name)s - %(filename)s:%(lineno)d: %(message)s"
        }
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "level": "INFO",
            "formatter": "standard",
            "stream": "ext://sys.stdout",
        },
        "file": {
            "class": "logging.FileHandler",
            "level": "DEBUG",
            "formatter": "standard",
            "filename": "mcp_monitor.log",
            "mode": "a",
        },
    },
    "root": {
        "level": "DEBUG",
        "handlers": ["console", "file"],
    },
}
config.dictConfig(config=LOGGING_CONFIG)
config_logger = getLogger("AIMonitor.Config")
