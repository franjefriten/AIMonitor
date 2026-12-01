from enum import Enum
from functools import lru_cache
import json
from logging import config, getLogger
import os
from pathlib import Path
import re
import socket
from typing import Annotated, Any, Optional
from urllib.parse import urlparse

import aiofiles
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


<<<<<<< Updated upstream
_VALID_URLS = ("mongodb://", "redis://", "postgres://", "postgresql://", "http://", "https://")
_SECRET_REFERENCE_PREFIX = "$secrets."
_SECRET_REFERENCE_PATTERN = re.compile(r"\$secrets\.([A-Za-z_][A-Za-z0-9_]*)")

_ENV_CODE_ALIASES = ("env", "envCode", "env-code", "env_code", "environment")
_LOGGER_LEVEL_ALIASES = ("log", "logger", "log-level", "log_level", "logLevel")
_TRACK_METRICS_ALIASES = ("metrics", "track_metrics", "trackMetrics", "track-metrics")
_TRACK_EVENTS_ALIASES = ("events", "track_events", "trackEvents", "track-events")
_TRACK_LOGS_ALIASES = ("logs", "track_logs", "trackLogs", "track-logs")
_INNER_TELEMETRY_ALIASES = (
    "inner_telemetry",
    "innerTelemetry",
    "inner-telemetry",
    "telemetry",
    "track_telemetry",
    "trackTelemetry",
    "track-telemetry",
    "enable-telemetry",
    "enableTelemetry",
    "enable_telemetry",
)
_HEALTHCHECK_ENABLED_ALIASES = (
=======
_REDIS_URL_ALIASES = frozenset({"redis_url", "redis-url", "redisUrl"})
_MONGODB_URL_ALIASES = frozenset({"mongodb_url", "mongodb-url", "mongodbUrl"})
_POSTGRES_URL_ALIASES = frozenset({"postgres_url", "postgres-url", "postgresUrl"})
_PROMETHEUS_URL_ALIASES = frozenset({"prometheus_url", "prometheus-url", "prometheusUrl"})
_PROMETHEUS_BEARER_TOKEN_ALIASES = frozenset({"prometheus_bearer_token", "prometheus-bearer-token", "prometheusBearerToken"})
_SQLITE_URI_ALIASES = frozenset({"sqlite_uri", "sqlite-uri", "sqliteUri"})
_MAX_MB_PER_FILE_ALIASES = frozenset({"max_mb_per_file", "max-mb-per-file", "maxMbPerFile", "max_mb", "max-mb", "maxMb"})
_ENV_CODE_ALIASES = frozenset({"env", "envCode", "env-code", "env_code", "environment"})
_LOGGER_LEVEL_ALIASES = frozenset({"log", "logger", "log-level", "log_level", "logLevel"})
_RETRIES_POLICY_ALIASES = frozenset({"retries_policy", "retries-policy", "retriesPolicy", "retries"})
_TRACK_METRICS_ALIASES = frozenset({"metrics", "track_metrics", "trackMetrics", "track-metrics"})
_TRACK_EVENTS_ALIASES = frozenset({"events", "track_events", "trackEvents", "track-events"})
_TRACK_LOGS_ALIASES = frozenset({"logs", "track_logs", "trackLogs", "track-logs"})
_SENSITIVE_KEYS_ALIASES = frozenset({"sensitive_keys", "sensitive-keys", "sensitiveKeys"})
_FILE_EXPORTER_LOGS_ALIASES = frozenset({"file_path", "file-path", "filePath", "log_path", "log-path", "logPath"})
_HEALTHCHECK_ENABLED_ALIASES = frozenset({
>>>>>>> Stashed changes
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
    "telemetry_healthcheck_interval",
    "telemetryHealthcheckInterval",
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
    health = normalized.pop("health", None)
    if health is not None:
        telemetry = dict(health)
        telemetry.update(normalized.get("telemetry", {}))
        normalized["telemetry"] = telemetry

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
    enabled: bool = Field(default=True, description="Whether general tracking is enabled")
    track_metrics: bool = Field(
        default=True,
        validation_alias=AliasChoices(*_TRACK_METRICS_ALIASES),
        description="Whether metrics are tracked",
    )
    track_events: bool = Field(
        default=True,
        validation_alias=AliasChoices(*_TRACK_EVENTS_ALIASES),
        description="Whether events are tracked",
    )
    track_logs: bool = Field(
        default=True,
        validation_alias=AliasChoices(*_TRACK_LOGS_ALIASES),
        description="Whether logs are tracked",
    )


class TelemetrySettings(ConfigModel):
    inner_telemetry: bool = Field(
        default=False,
        validation_alias=AliasChoices(*_INNER_TELEMETRY_ALIASES),
        description="Whether exporter healthcheck events are sent to OpenTelemetry",
    )
    healthcheck_enabled: bool = Field(
        default=True,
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


class SQLiteExporterSettings(ConfigModel):
    enabled: bool = False
    uri: Optional[Path] = Field(
        default=None,
        validation_alias=AliasChoices("uri", *_SQLITE_URI_ALIASES),
    )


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
    telemetry: TelemetrySettings = Field(default_factory=TelemetrySettings)
    security: SecuritySettings = Field(default_factory=SecuritySettings)
    exporters: ExporterSettings = Field(default_factory=ExporterSettings)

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
        if not yaml_file_path.exists():
            config_logger.error("YAML config file was not found")
            raise FileNotFoundError("YAML config file was not found")

        async with aiofiles.open(yaml_file_path, mode="r", encoding="utf-8") as config_file:
            data = yaml.safe_load(await config_file.read()) or {}
        self._load_data(data, resolve_secrets=True)
        config_logger.info("YAML config file was loaded into AIMonitor settings")

    async def load_from_json(self, json_file_path: str | Path) -> None:
        json_file_path = Path(json_file_path)
        if not json_file_path.exists():
            config_logger.error("JSON config file was not found")
            raise FileNotFoundError("JSON config file was not found")

        async with aiofiles.open(json_file_path, mode="r", encoding="utf-8") as json_file:
            data = json.loads(await json_file.read())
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
<<<<<<< Updated upstream
config_logger = getLogger("AIMonitor.Config")
=======
config_logger = getLogger("AIMonitor.Config") # avoid circular import

class _VALID_ENV_CODE(str, Enum):
    DEV = "DEV"
    STG = "STG"
    PRO = "PRO"


class AppSettings(BaseModel):
    env_code: _VALID_ENV_CODE | None = Field(default=_VALID_ENV_CODE.DEV, description="Environment code used for configs such as logs")
    logger_level: str = Field(default="INFO", description="Logger level used for the module inner console logs")

    @property
    def env(self) -> str | None:
        return self.env_code.value if self.env_code is not None else None


class TrackingSettings(BaseModel):
    enabled: bool = Field(default=True, description="Whether general tracking is enabled")
    track_metrics: bool = Field(default=True, description="Whether metrics are tracked")
    track_events: bool = Field(default=True, description="Whether events are tracked")
    track_logs: bool = Field(default=True, description="Whether logs are tracked")


class HealthSettings(BaseModel):
    healthcheck_enabled: bool = Field(default=True, description="Whether the background exporter healthcheck loop is enabled")
    healthcheck_interval: float = Field(default=60, ge=1, description="Seconds between exporter health checks")
    healthcheck_timeout: float = Field(default=10, ge=1, description="Timeout in seconds for each exporter health check")
    healthcheck_retry_policy: int = Field(default=3, description="Retry policy for exporter health checks")
    healthcheck_recovery_timeout: float = Field(default=10, ge=1, description="Timeout in seconds for exporter recovery attempts")


class KafkaProducerSettings(BaseModel):
    acks: Optional[str] = Field(default=None)
    linger_ms: Optional[int] = Field(default=None)
    compression: Optional[str] = Field(default=None)
    max_workers: Optional[int] = Field(default=None)
    batch_size: Optional[int] = Field(default=None)
    retries: Optional[int] = Field(default=None)

class KafkaTopicsSettings(BaseModel):
    event: Optional[str] = Field(default=None)
    metric: Optional[str] = Field(default=None)
    log: Optional[str] = Field(default=None)
    span: Optional[str] = Field(default=None)

class KafkaExporterSettings(BaseModel):
    enabled: bool = Field(default=False)
    bootstrap_servers: Optional[str] = Field(default=None)
    security_protocol: Optional[str] = Field(default=None)
    sasl_mechanism: Optional[str] = Field(default=None)
    sasl_username: Optional[SecretStr] = Field(default=None)
    sasl_password: Optional[SecretStr] = Field(default=None)
    group_id: str = Field(default="aimonitor-group")
    auto_offset_reset: Optional[str] = Field(default=None)
    retry_policy: Optional[int] = Field(default=None)
    delivery_timeout_ms: Optional[int] = Field(default=None)
    request_timeout_ms: Optional[int] = Field(default=None)
    socket_timeout_ms: Optional[int] = Field(default=None)
    reconnect_backoff_ms: Optional[int] = Field(default=None)
    reconnect_backoff_max_ms: Optional[int] = Field(default=None)
    max_in_flight_requests_per_connection: Optional[int] = Field(default=None)
    buffer_timeout: Optional[float] = Field(default=None)
    topics: KafkaTopicsSettings = Field(default_factory=KafkaTopicsSettings)
    producer: KafkaProducerSettings = Field(default_factory=KafkaProducerSettings)


class RedisExporterSettings(BaseModel):
    enabled: bool = Field(default=False)
    url: Optional[AnyUrl] = Field(default=None)


class PrometheusExporterSettings(BaseModel):
    enabled: bool = Field(default=False)
    url: Optional[HttpUrl] = Field(default=None)
    bearer_token: Optional[SecretStr] = Field(default=None)


class FileExporterSettings(BaseModel):
    enabled: bool = Field(default=False)
    path: Optional[Path] = Field(default=None)
    max_mb_per_file: Optional[float] = Field(default=10.0, gt=0)


class SQLiteExporterSettings(BaseModel):
    enabled: bool = Field(default=False)
    uri: Optional[Path] = Field(default=None)


class OpenTelemetrySignalsSettings(BaseModel):
    traces: bool = Field(default=False)
    metrics: bool = Field(default=False)
    logs: bool = Field(default=False)


class OpenTelemetryExporterSettings(BaseModel):
    enabled: bool = Field(default=False)
    service_name: str = Field(default="aimonitor-mcp")
    span_prefix: str = Field(default="mcp.tool")
    endpoint: str = Field(default="http://localhost:4318")
    headers: dict[str, SecretStr] = Field(default_factory=dict)
    signals: OpenTelemetrySignalsSettings = Field(default_factory=OpenTelemetrySignalsSettings)
    metrics_export_interval_ms: int = Field(default=60_000, ge=1)


class ExporterSettings(BaseModel):
    redis: RedisExporterSettings = Field(default_factory=RedisExporterSettings)
    mongodb: RedisExporterSettings = Field(default_factory=RedisExporterSettings)
    postgres: RedisExporterSettings = Field(default_factory=RedisExporterSettings)
    prometheus: PrometheusExporterSettings = Field(default_factory=PrometheusExporterSettings)
    kafka: KafkaExporterSettings = Field(default_factory=KafkaExporterSettings)
    otel: OpenTelemetryExporterSettings = Field(default_factory=OpenTelemetryExporterSettings)
    file: FileExporterSettings = Field(default_factory=FileExporterSettings)
    sqlite: SQLiteExporterSettings = Field(default_factory=SQLiteExporterSettings)


class AIMonitorSettings(BaseSettings):
    """
    Settings class for the module, handles URLs to services such as Redis, MongoDB and others.
    It also handles the security settings for sensitive data that should be redacted in payloads.
    """

    model_config = SettingsConfigDict(
        env_prefix="AIMONITOR_",
        env_file=(".env.prod", ".env.stg", ".env.dev", ".env.local", ".env"),
        populate_by_name=True,
        extra="ignore",
    )
    _file_loaded_fields: set[str] = PrivateAttr(default_factory=set)

    app: AppSettings = Field(default_factory=AppSettings)
    tracking: TrackingSettings = Field(default_factory=TrackingSettings)
    health: HealthSettings = Field(default_factory=HealthSettings)
    exporters: ExporterSettings = Field(default_factory=ExporterSettings)

    sensitive_keys: set[str] = Field(
        default_factory=lambda: {
            "password",
            "token",
            "api_key",
            "secret",
            "apikey",
            "access_token",
            "client_secret",
            "private_key",
            "credentials",
        },
        description="Sensitive keys to censor in data",
        validation_alias=AliasChoices(*_SENSITIVE_KEYS_ALIASES)
    )
    # redis
    redis_enabled: bool = Field(
        default=False,
        description="Whether Redis exporter is enabled",
    )
    redis_url: Optional[AnyUrl] = Field(
        default=None,
        description="Redis URL to use",
        validation_alias=AliasChoices(*_REDIS_URL_ALIASES)
    )
    # mongo
    mongodb_enabled: bool = Field(
        default=False,
        description="Whether MongoDB exporter is enabled",
    )
    mongodb_url: Optional[AnyUrl] = Field(
        default=None,
        description="MongoDB URL to use",
        validation_alias=AliasChoices(*_MONGODB_URL_ALIASES)
    )
    # postgres
    postgres_enabled: bool = Field(
        default=False,
        description="Whether Postgres exporter is enabled",
    )
    postgres_url: Optional[AnyUrl] = Field(
        default=None,
        description="Postgres URL to use",
        validation_alias=AliasChoices(*_POSTGRES_URL_ALIASES)
    )
    # prometheus
    prometheus_enabled: bool = Field(
        default=False,
        description="Whether Prometheus exporter is enabled",
    )
    prometheus_url: Optional[HttpUrl] = Field(
        default=None,
        description="Prometheus URL to use",
        validation_alias=AliasChoices(*_PROMETHEUS_URL_ALIASES)
    )
    prometheus_bearer_token: Optional[SecretStr] = Field(
        default=None,
        description="Bearer token required to scrape the Prometheus metrics endpoint",
        validation_alias=AliasChoices(*_PROMETHEUS_BEARER_TOKEN_ALIASES)
    )
    # Kafka flat fields are internal BaseSettings storage; use exporters.kafka publicly.
    kafka_enabled: bool = Field(
        default=False,
        description="Whether Kafka exporter is enabled",
    )
    kafka_bootstrap_servers: Optional[str] = Field(
        default=None, 
        description="Kafka bootstrap servers",
        validation_alias=AliasChoices(*_KAFKA_BOOTSTRAP_SERVERS_ALIASES)
    )
    kafka_security_protocol: Optional[str] = Field(
        default=None, 
        description="Security protocol (PLAINTEXT, SASL_SSL, etc.)",
        validation_alias=AliasChoices(*_KAFKA_SECURITY_PROTOCOL_ALIASES)
    )
    kafka_sasl_mechanism: Optional[str] = Field(
        default=None, 
        description="SASL mechanism (e.g. PLAIN, SCRAM-SHA-256)",
        validation_alias=AliasChoices(*_KAFKA_SASL_MECHANISM_ALIASES)
    )
    kafka_sasl_username: Optional[SecretStr] = Field(
        default=None, 
        description="Cluster API Key / Username",
        validation_alias=AliasChoices(*_KAFKA_SASL_USERNAME_ALIASES)
    )
    kafka_sasl_password: Optional[SecretStr] = Field(
        default=None, 
        description="Cluster API Secret / Password",
        validation_alias=AliasChoices(*_KAFKA_SASL_PASSWORD_ALIASES)
    )
    kafka_group_id: str = Field(
        default="aimonitor-group",
        description="Consumer group id",
        validation_alias=AliasChoices(*_KAFKA_GROUP_ID_ALIASES)
    )
    kafka_auto_offset_reset: str = Field(
        default="earliest",
        description="Auto offset reset",
        validation_alias=AliasChoices(*_KAFKA_AUTO_OFFSET_RESET_ALIASES)
    )
    kafka_retry_policy: int = Field(
        default=3,
        description="Number of retries for Kafka producer",
        validation_alias=AliasChoices(*_KAFKA_RETRY_POLICY_ALIASES)
    )
    kafka_delivery_timeout_ms: int = Field(
        default=120000,
        description="Delivery timeout in milliseconds for Kafka producer",
        validation_alias=AliasChoices(*_KAFKA_DELIVERY_TIMEOUT_MS_ALIASES)
    )
    kafka_request_timeout_ms: int = Field(
        default=30000,
        description="Request timeout in milliseconds for Kafka producer",
        validation_alias=AliasChoices(*_KAFKA_REQUEST_TIMEOUT_MS_ALIASES)
    )
    kafka_socket_timeout_ms: int = Field(
        default=30000,
        description="Socket timeout in milliseconds for Kafka producer",
        validation_alias=AliasChoices(*_KAFKA_SOCKET_TIMEOUT_MS_ALIASES)
    )
    kafka_reconnect_backoff_ms: int = Field(
        default=1000,
        description="Reconnect backoff in milliseconds for Kafka producer",
        validation_alias=AliasChoices(*_KAFKA_RECONNECT_BACKOFF_MS_ALIASES)
    )
    kafka_reconnect_backoff_max_ms: int = Field(
        default=30000,
        description="Max reconnect backoff in milliseconds for Kafka producer",
        validation_alias=AliasChoices(*_KAFKA_RECONNECT_BACKOFF_MAX_MS_ALIASES)
    )
    kafka_max_in_flight_requests_per_connection: Optional[int] = Field(
        default=5,
        description="Maximum number of in-flight requests per Kafka connection",
        ge=1,
        validation_alias=AliasChoices(*_KAFKA_MAX_IN_FLIGHT_REQUESTS_ALIASES),
    )
    kafka_buffer_timeout: Optional[float] = Field(
        default=1.0,
        description="Buffer timeout used by the Kafka producer in seconds",
        ge=0,
        validation_alias=AliasChoices(*_KAFKA_BUFFER_TIMEOUT_ALIASES),
    )
    kafka_producer_acks: Optional[str] = Field(
        default="all",
        description="Kafka producer acknowledgement level",
        validation_alias=AliasChoices(*_KAFKA_PRODUCER_ACKS_ALIASES),
    )
    kafka_producer_linger_ms: Optional[int] = Field(
        default=5,
        description="Kafka producer linger time in milliseconds",
        ge=0,
        validation_alias=AliasChoices(*_KAFKA_PRODUCER_LINGER_MS_ALIASES),
    )
    kafka_compression_type: Optional[str] = Field(
        default="none",
        description="Kafka producer compression codec",
        validation_alias=AliasChoices(*_KAFKA_PRODUCER_COMPRESSION_ALIASES),
    )
    kafka_max_workers: Optional[int] = Field(
        default=None,
        description="Kafka producer worker count",
        ge=1,
        validation_alias=AliasChoices(*_KAFKA_MAX_WORKERS_ALIASES),
    )
    kafka_batch_size: Optional[int] = Field(
        default=None,
        description="Kafka producer batch size",
        ge=1,
        validation_alias=AliasChoices(*_KAFKA_BATCH_SIZE_ALIASES),
    )
    kafka_topic_event: Optional[str] = Field(
        default=None,
        description="Kafka topic to which events will be published",
        validation_alias="event"
    )
    kafka_topic_log: Optional[str] = Field(
        default=None,
        description="Kafka topic to which logs will be published",
        validation_alias="log",
    )
    kafka_topic_metric: Optional[str] = Field(
        default=None,
        description="Kafka topic to which metrics will be published",
        validation_alias="metric",
    )
    kafka_topic_span: Optional[str] = Field(
        default=None,
        description="Kafka topic to which spans will be published",
        validation_alias="span",
    )
    # sqlite
    sqlite_enabled: bool = Field(
        default=False,
        description="Whether SQLite exporter is enabled",
    )
    sqlite_uri: Optional[Path] = Field(
        default=None,
        description="SQLite path to use",
        validation_alias=AliasChoices(*_SQLITE_URI_ALIASES)
    )
    max_mb_per_file: Optional[float] = Field(
        default=10.0, 
        description="Max file size in megabytes",
        gt=0,
        validation_alias=AliasChoices(*_MAX_MB_PER_FILE_ALIASES)
    )

    retries_policy: Optional[int] = Field(
        default=3, 
        description="Number of retries for exporters", 
        ge=0,
        validation_alias=AliasChoices(*_RETRIES_POLICY_ALIASES)
    )
    env_code: Optional[_VALID_ENV_CODE] = Field(
        default=_VALID_ENV_CODE.DEV, 
        description="Environment code used for configs such as logs",
        validation_alias=AliasChoices(*_ENV_CODE_ALIASES)    
    )
    logger_level: str = Field(
        default="INFO",
        description="Logger level used for the module inner console logs",
        validation_alias=AliasChoices(*_LOGGER_LEVEL_ALIASES)
    )
    # file
    file_enabled: bool = Field(
        default=False,
        description="Whether File exporter is enabled",
    )
    file_exporter_logs: Optional[Path] = Field(
        default=Path("./logs"), 
        description="Folder to which file exporter logs will be dumped into",
        validation_alias=AliasChoices(*_FILE_EXPORTER_LOGS_ALIASES)
    )

    # tracking validations
    enabled: bool = Field(
        default=True,
        description="Whether general tracking of the module is off or on",
    )
    track_metrics: bool = Field(
        default=True,
        description="Whether to track metrics",
        validation_alias=AliasChoices(*_TRACK_METRICS_ALIASES)
    )
    track_events: bool = Field(
        default=True,
        description="Whether to track events",
        validation_alias=AliasChoices(*_TRACK_EVENTS_ALIASES)
    )
    track_logs: bool = Field(
        default=True,
        description="Whether to track logs",
        validation_alias=AliasChoices(*_TRACK_LOGS_ALIASES)
    )

    healthcheck_enabled: bool = Field(
        default=True,
        description="Whether the registry background exporter healthcheck loop is enabled",
        validation_alias=AliasChoices(*_HEALTHCHECK_ENABLED_ALIASES),
    )
    healthcheck_interval: float = Field(
        default=60,
        description="Seconds between exporter health checks when the registry background loop is enabled",
        ge=1,
        validation_alias=AliasChoices(*_HEALTHCHECK_INTERVAL_ALIASES),
    )
    healthcheck_timeout: float = Field(
        default=10,
        description="Timeout in seconds for each exporter health check when the registry background loop is enabled",
        ge=1,
        validation_alias=AliasChoices(*_HEALTHCHECK_TIMEOUT_ALIASES),
    )
    healthcheck_retry_policy: int = Field(
        default=3,
        description="Retry policy for exporter health checks when the registry background loop is enabled",
        validation_alias=AliasChoices(*_HEALTHCHECK_RETRY_POLICY_ALIASES),
    )
    healthcheck_recovery_timeout: float = Field(
        default=10,
        description="Timeout in seconds for recovery attempts of each exporter when the registry background loop is enabled",
        ge=1,
        validation_alias=AliasChoices(*_HEALTHCHECK_RECOVERY_TIMEOUT_ALIASES),
    )

    def reset(self) -> None:
        """Restore defaults and current environment values in-place.

        Keeping the same object identity is important because several runtime
        modules keep a reference to the settings singleton.
        """
        fresh_settings = type(self)()
        fresh_fields_set = fresh_settings.model_fields_set.copy()
        self.__dict__.clear()
        self.__dict__.update(fresh_settings.__dict__)
        self.model_fields_set.clear()
        self.model_fields_set.update(fresh_fields_set)
        self._file_loaded_fields.clear()

    # OpenTelemetry exporter for monitored MCP events (separate from SDK internal telemetry)
    otel_enabled: bool = Field(
        default=False,
        description="Whether OpenTelemetry exporter is enabled for MCP events",
    )
    otel_mcp_exporter_enabled: bool = Field(
        default=False,
        description="Enable OpenTelemetry exporter for MCP events captured by AIMonitor",
        validation_alias=AliasChoices(*_OTEL_MCP_EXPORTER_ENABLED_ALIASES),
    )
    otel_mcp_service_name: str = Field(
        default="aimonitor-mcp",
        description="OpenTelemetry service name used by the MCP events exporter",
        validation_alias=AliasChoices(*_OTEL_MCP_SERVICE_NAME_ALIASES),
    )
    otel_mcp_span_prefix: str = Field(
        default="mcp.tool",
        description="Span name prefix for monitored MCP tool events",
        validation_alias=AliasChoices(*_OTEL_MCP_SPAN_PREFIX_ALIASES),
    )
    otel_endpoint: str = Field(default="http://localhost:4318")
    otel_headers: dict[str, SecretStr] = Field(default_factory=dict)
    otel_traces_enabled: bool = Field(default=False)
    otel_metrics_enabled: bool = Field(default=False)
    otel_logs_enabled: bool = Field(default=False)
    otel_metrics_export_interval_ms: int = Field(default=60_000, ge=1)


    async def load_from_yaml(self, yaml_file_path: str | Path) -> None:
        yaml_file_path = Path(yaml_file_path)
        if not yaml_file_path.exists():
            config_logger.error("YAML config file was not found")
            raise FileNotFoundError("YAML config file was not found")

        self._prepare_for_file_load()
        async with aiofiles.open(yaml_file_path, mode="r", encoding="utf-8") as config_file:
            data = _resolve_secret_references(
                yaml.safe_load(await config_file.read()) or {}
            )

        if data:
            # app
            flattened_data = {}
            app_data: dict = data.get("app", {})
            env_code = next(iter(app_data.get(env_label) for env_label in _ENV_CODE_ALIASES if env_label in app_data), None)
            logger_level = next(iter(app_data.get(logs_label) for logs_label in _LOGGER_LEVEL_ALIASES if logs_label in app_data), None)
            if env_code:
                flattened_data["env_code"] = env_code
            if logger_level:
                flattened_data["logger_level"] = logger_level
            
            # tracking
            tracking_data: dict = data.get("tracking", {})
            enabled = tracking_data.get("enabled", None)
            track_metrics = next(iter(tracking_data.get(metrics_label) for metrics_label in _TRACK_METRICS_ALIASES if metrics_label in tracking_data), None)
            track_events = next(iter(tracking_data.get(events_label) for events_label in _TRACK_EVENTS_ALIASES if events_label in tracking_data), None)
            track_logs = next(iter(tracking_data.get(logs_label) for logs_label in _TRACK_LOGS_ALIASES if logs_label in tracking_data), None)
            if enabled is not None:
                flattened_data["enabled"] = enabled
            if track_metrics is not None:
                flattened_data["track_metrics"] = track_metrics
            if track_events is not None:
                flattened_data["track_events"] = track_events
            if track_logs is not None:
                flattened_data["track_logs"] = track_logs

            # Healthcheck configuration
            health_data: dict = data.get("health", {})
            for setting_name, aliases in (
                ("healthcheck_enabled", _HEALTHCHECK_ENABLED_ALIASES),
                ("healthcheck_interval", _HEALTHCHECK_INTERVAL_ALIASES),
                ("healthcheck_timeout", _HEALTHCHECK_TIMEOUT_ALIASES),
                ("healthcheck_retry_policy", _HEALTHCHECK_RETRY_POLICY_ALIASES),
                ("healthcheck_recovery_timeout", _HEALTHCHECK_RECOVERY_TIMEOUT_ALIASES),
            ):
                value = next((health_data[key] for key in aliases if key in health_data), None)
                if value is not None:
                    flattened_data[setting_name] = value
            
            # security
            security_data: dict = data.get("security", {})
            sensitive_keys = next(iter(security_data.get(keys_label) for keys_label in _SENSITIVE_KEYS_ALIASES if keys_label in security_data), None)
            if sensitive_keys is not None:
                flattened_data["sensitive_keys"] = sensitive_keys

            # exporters
            exporters_data: dict = data.get("exporters", {})

            # mongodb
            mongodb: dict = exporters_data.get("mongodb", {})
            mongodb_enabled: bool = mongodb.get("enabled", False)
            if mongodb_enabled:
                flattened_data["mongodb_enabled"] = True
                mongodb_url = mongodb.get("url")
                if mongodb_url is not None:
                    flattened_data["mongodb_url"] = mongodb_url
            else:
                flattened_data["mongodb_enabled"] = False
            # postgres
            postgres: dict = exporters_data.get("postgres", {})
            postgres_enabled: bool = postgres.get("enabled", False)
            postgres_url = postgres.get("url")
            if postgres_enabled:
                flattened_data["postgres_enabled"] = True
                if postgres_url is not None:
                    flattened_data["postgres_url"] = postgres_url
            else:
                flattened_data["postgres_enabled"] = False
            # prometheus
            prometheus: dict = exporters_data.get("prometheus", {})
            prometheus_enabled: bool = prometheus.get("enabled", False)
            if prometheus_enabled:
                flattened_data["prometheus_enabled"] = True
                prometheus_url = prometheus.get("url")
                if prometheus_url is not None:
                    flattened_data["prometheus_url"] = prometheus_url
                prometheus_bearer_token = prometheus.get("bearer_token")
                if prometheus_bearer_token is not None:
                    flattened_data["prometheus_bearer_token"] = prometheus_bearer_token
            else:
                flattened_data["prometheus_enabled"] = False

            # kafka
            kafka: dict = exporters_data.get("kafka", {})
            if kafka.get("enabled"):
                flattened_data["kafka_enabled"] = True
                kafka_bootstrap_servers = kafka.get("bootstrap_servers")
                if kafka_bootstrap_servers is not None:
                    flattened_data["kafka_bootstrap_servers"] = kafka_bootstrap_servers
                kafka_security_protocol = kafka.get("security_protocol")
                if kafka_security_protocol is not None:
                    flattened_data["kafka_security_protocol"] = kafka_security_protocol
                kafka_group_id = kafka.get("group_id")
                if kafka_group_id is not None:
                    flattened_data["kafka_group_id"] = kafka_group_id
                kafka_auto_offset_reset = kafka.get("auto_offset_reset")
                if kafka_auto_offset_reset is not None:
                    flattened_data["kafka_auto_offset_reset"] = kafka_auto_offset_reset
                kafka_retry_policy = kafka.get("retry_policy")
                if kafka_retry_policy is not None:
                    flattened_data["kafka_retry_policy"] = kafka_retry_policy
                kafka_delivery_timeout_ms = kafka.get("delivery_timeout_ms")
                if kafka_delivery_timeout_ms is not None:
                    flattened_data["kafka_delivery_timeout_ms"] = kafka_delivery_timeout_ms
                kafka_request_timeout_ms = kafka.get("request_timeout_ms")
                if kafka_request_timeout_ms is not None:
                    flattened_data["kafka_request_timeout_ms"] = kafka_request_timeout_ms
                kafka_socket_timeout_ms = kafka.get("socket_timeout_ms")
                if kafka_socket_timeout_ms is not None:
                    flattened_data["kafka_socket_timeout_ms"] = kafka_socket_timeout_ms
                kafka_reconnect_backoff_ms = kafka.get("reconnect_backoff_ms")
                if kafka_reconnect_backoff_ms is not None:
                    flattened_data["kafka_reconnect_backoff_ms"] = kafka_reconnect_backoff_ms
                kafka_reconnect_backoff_max_ms = kafka.get("reconnect_backoff_max_ms")
                if kafka_reconnect_backoff_max_ms is not None:
                    flattened_data["kafka_reconnect_backoff_max_ms"] = kafka_reconnect_backoff_max_ms
                kafka_sasl = kafka.get("sasl")
                if kafka_sasl is not None:
                    kafka_sasl_mechanism = kafka_sasl.get("mechanism")
                    if kafka_sasl_mechanism is not None:
                        flattened_data["kafka_sasl_mechanism"] = kafka_sasl_mechanism
                    kafka_sasl_username = kafka_sasl.get("username")
                    if kafka_sasl_username is not None:
                        flattened_data["kafka_sasl_username"] = SecretStr(kafka_sasl_username)
                    kafka_sasl_password = kafka_sasl.get("password")
                    if kafka_sasl_password is not None:
                        flattened_data["kafka_sasl_password"] = SecretStr(kafka_sasl_password)
                kakfa_producer = kafka.get("producer")
                if kakfa_producer is not None:
                    kafka_producer_acks = kakfa_producer.get("acks")
                    if kafka_producer_acks is not None:
                        flattened_data["kafka_producer_acks"] = kafka_producer_acks
                    kafka_retries = kakfa_producer.get("retries")
                    if kafka_retries is not None and isinstance(kafka_retries, int):
                        flattened_data["kafka_retry_policy"] = kafka_retries
                    kafka_compression_type = kakfa_producer.get("compression")
                    if kafka_compression_type is not None:
                        flattened_data["kafka_compression_type"] = kafka_compression_type
                    kafka_linger_ms = kakfa_producer.get("linger_ms")
                    if kafka_linger_ms is not None and isinstance(kafka_linger_ms, int):
                        flattened_data["kafka_producer_linger_ms"] = kafka_linger_ms
                    kafka_max_workers = kakfa_producer.get("max_workers")
                    if kafka_max_workers is not None and isinstance(kafka_max_workers, int):
                        flattened_data["kafka_max_workers"] = kafka_max_workers
                    kafka_batch_size = kakfa_producer.get("batch_size")
                    if kafka_batch_size is not None and isinstance(kafka_batch_size, int):
                        flattened_data["kafka_batch_size"] = kafka_batch_size
                kafka_max_in_flight_requests_per_connection = kafka.get("max_in_flight_requests_per_connection")
                if kafka_max_in_flight_requests_per_connection is not None and isinstance(kafka_max_in_flight_requests_per_connection, int):
                    flattened_data["kafka_max_in_flight_requests_per_connection"] = kafka_max_in_flight_requests_per_connection
                kafka_max_workers = kafka.get("max_workers")
                if kafka_max_workers is not None and isinstance(kafka_max_workers, int):
                    flattened_data["kafka_max_workers"] = kafka_max_workers
                kafka_batch_size = kafka.get("batch_size")
                if kafka_batch_size is not None and isinstance(kafka_batch_size, int):
                    flattened_data["kafka_batch_size"] = kafka_batch_size
                kafka_buffer_timeout = kafka.get("buffer_timeout")
                if kafka_buffer_timeout is not None and isinstance(kafka_buffer_timeout, (int, float)):
                    flattened_data["kafka_buffer_timeout"] = kafka_buffer_timeout

                kafka_topics = kafka.get("topics", {})
                if isinstance(kafka_topics, dict):
                    kafka_topic_event = kafka_topics.get("event")
                    kafka_topic_log = kafka_topics.get("log")
                    kafka_topic_metric = kafka_topics.get("metric")
                    kafka_topic_span = kafka_topics.get("span")
                    if kafka_topic_event is not None:
                        flattened_data["kafka_topic_event"] = kafka_topic_event
                    if kafka_topic_log is not None:
                        flattened_data["kafka_topic_log"] = kafka_topic_log
                    if kafka_topic_metric is not None:
                        flattened_data["kafka_topic_metric"] = kafka_topic_metric
                    if kafka_topic_span is not None:
                        flattened_data["kafka_topic_span"] = kafka_topic_span
            else:
                flattened_data["kafka_enabled"] = False

            # open telemetry
            otel: dict = exporters_data.get("otel", {})
            otel_enabled: bool = otel.get("enabled", False)
            if otel_enabled:
                flattened_data["otel_mcp_exporter_enabled"] = True
                otel_service_name = otel.get("service_name")
                if otel_service_name is not None:
                    flattened_data["otel_mcp_service_name"] = otel_service_name
                otel_span_prefix = otel.get("span_prefix")
                if otel_span_prefix is not None:
                    flattened_data["otel_mcp_span_prefix"] = otel_span_prefix
                otel_endpoint = otel.get("endpoint")
                if otel_endpoint is not None:
                    flattened_data["otel_endpoint"] = otel_endpoint
                otel_headers = otel.get("headers")
                if otel_headers is not None:
                    flattened_data["otel_headers"] = _wrap_secret_headers(otel_headers)
                otel_signals = otel.get("signals", {})
                for signal_name in ("traces", "metrics", "logs"):
                    if signal_name in otel_signals:
                        flattened_data[f"otel_{signal_name}_enabled"] = otel_signals[signal_name]
                otel_metrics_export_interval_ms = otel.get("metrics_export_interval_ms")
                if otel_metrics_export_interval_ms is not None:
                    flattened_data["otel_metrics_export_interval_ms"] = otel_metrics_export_interval_ms
            # file
            file_cfg: dict = exporters_data.get("file", {})
            file_enabled: bool = file_cfg.get("enabled", False)
            if file_enabled:
                flattened_data["file_enabled"] = True
                file_path = next(iter(file_cfg.get(label) for label in _FILE_EXPORTER_LOGS_ALIASES if label in file_cfg), None)
                if file_path is not None:
                    flattened_data["file_exporter_logs"] = Path(file_path)
                max_mb_per_file = next(iter(file_cfg.get(label) for label in _MAX_MB_PER_FILE_ALIASES if label in file_cfg), None)
                if max_mb_per_file is not None:
                    flattened_data["max_mb_per_file"] = max_mb_per_file
            # sqlite
            sqlite: dict = exporters_data.get("sqlite", {})
            sqlite_enabled: bool = sqlite.get("enabled", False)
            if sqlite_enabled:
                flattened_data["sqlite_enabled"] = True
                sqlite_path = next(iter(sqlite.get(label) for label in _SQLITE_URI_ALIASES if label in sqlite), None)
                if sqlite_path is not None:
                    flattened_data["sqlite_uri"] = Path(sqlite_path)

            if flattened_data:
                self._apply_flattened_file_values(flattened_data)

        config_logger.info("YAML config file was loaded into AIMonitor settings")

    async def load_from_json(self, json_file_path: str | Path) -> None:
        json_file_path = Path(json_file_path)
        if not json_file_path.exists():
            config_logger.error("JSON config file was not found")
            raise FileNotFoundError("JSON config file was not found")

        self._prepare_for_file_load()
        async with aiofiles.open(json_file_path, mode="r", encoding="utf-8") as json_file:
            data = json.loads(await json_file.read())

        if data:
            # app
            flattened_data = {}
            app_data: dict = data.get("app", {})
            env_code = next(iter(app_data.get(env_label) for env_label in _ENV_CODE_ALIASES if env_label in app_data), None)
            logger_level = next(iter(app_data.get(logs_label) for logs_label in _LOGGER_LEVEL_ALIASES if logs_label in app_data), None)
            if env_code:
                flattened_data["env_code"] = env_code
            if logger_level:
                flattened_data["logger_level"] = logger_level
            
            # tracking
            tracking_data: dict = data.get("tracking", {})
            enabled = tracking_data.get("enabled", None)
            track_metrics = next(iter(tracking_data.get(metrics_label) for metrics_label in _TRACK_METRICS_ALIASES if metrics_label in tracking_data), None)
            track_events = next(iter(tracking_data.get(events_label) for events_label in _TRACK_EVENTS_ALIASES if events_label in tracking_data), None)
            track_logs = next(iter(tracking_data.get(logs_label) for logs_label in _TRACK_LOGS_ALIASES if logs_label in tracking_data), None)
            if enabled is not None:
                flattened_data["enabled"] = enabled
            if track_metrics is not None:
                flattened_data["track_metrics"] = track_metrics
            if track_events is not None:
                flattened_data["track_events"] = track_events
            if track_logs is not None:
                flattened_data["track_logs"] = track_logs

            # Healthcheck configuration
            health_data: dict = data.get("health", {})
            for setting_name, aliases in (
                ("healthcheck_enabled", _HEALTHCHECK_ENABLED_ALIASES),
                ("healthcheck_interval", _HEALTHCHECK_INTERVAL_ALIASES),
                ("healthcheck_timeout", _HEALTHCHECK_TIMEOUT_ALIASES),
                ("healthcheck_retry_policy", _HEALTHCHECK_RETRY_POLICY_ALIASES),
                ("healthcheck_recovery_timeout", _HEALTHCHECK_RECOVERY_TIMEOUT_ALIASES),
            ):
                value = next((health_data[key] for key in aliases if key in health_data), None)
                if value is not None:
                    flattened_data[setting_name] = value
            
            # security
            security_data: dict = data.get("security", {})
            sensitive_keys = next(iter(security_data.get(keys_label) for keys_label in _SENSITIVE_KEYS_ALIASES if keys_label in security_data), None)
            if sensitive_keys is not None:
                flattened_data["sensitive_keys"] = sensitive_keys

            # exporters
            exporters_data: dict = data.get("exporters", {})

            # mongodb
            mongodb: dict = exporters_data.get("mongodb", {})
            mongodb_enabled: bool = mongodb.get("enabled", False)
            if mongodb_enabled:
                flattened_data["mongodb_enabled"] = True
                mongodb_url = mongodb.get("url")
                if mongodb_url is not None:
                    flattened_data["mongodb_url"] = mongodb_url
            else:
                flattened_data["mongodb_enabled"] = False
            # postgres
            postgres: dict = exporters_data.get("postgres", {})
            postgres_enabled: bool = postgres.get("enabled", False)
            postgres_url = postgres.get("url")
            if postgres_enabled:
                flattened_data["postgres_enabled"] = True
                if postgres_url is not None:
                    flattened_data["postgres_url"] = postgres_url
            else:
                flattened_data["postgres_enabled"] = False
            # prometheus
            prometheus: dict = exporters_data.get("prometheus", {})
            prometheus_enabled: bool = prometheus.get("enabled", False)
            if prometheus_enabled:
                flattened_data["prometheus_enabled"] = True
                prometheus_url = prometheus.get("url")
                if prometheus_url is not None:
                    flattened_data["prometheus_url"] = prometheus_url
                prometheus_bearer_token = prometheus.get("bearer_token")
                if prometheus_bearer_token is not None:
                    flattened_data["prometheus_bearer_token"] = prometheus_bearer_token
            else:
                flattened_data["prometheus_enabled"] = False
            # kafka
            kafka: dict = exporters_data.get("kafka", {})
            if kafka.get("enabled"):
                flattened_data["kafka_enabled"] = True
                kafka_bootstrap_servers = kafka.get("bootstrap_servers")
                if kafka_bootstrap_servers is not None:
                    flattened_data["kafka_bootstrap_servers"] = kafka_bootstrap_servers
                kafka_security_protocol = kafka.get("security_protocol")
                if kafka_security_protocol is not None:
                    flattened_data["kafka_security_protocol"] = kafka_security_protocol
                kafka_group_id = kafka.get("group_id")
                if kafka_group_id is not None:
                    flattened_data["kafka_group_id"] = kafka_group_id
                kafka_auto_offset_reset = kafka.get("auto_offset_reset")
                if kafka_auto_offset_reset is not None:
                    flattened_data["kafka_auto_offset_reset"] = kafka_auto_offset_reset
                kafka_retry_policy = kafka.get("retry_policy")
                if kafka_retry_policy is not None:
                    flattened_data["kafka_retry_policy"] = kafka_retry_policy
                kafka_delivery_timeout_ms = kafka.get("delivery_timeout_ms")
                if kafka_delivery_timeout_ms is not None:
                    flattened_data["kafka_delivery_timeout_ms"] = kafka_delivery_timeout_ms
                kafka_request_timeout_ms = kafka.get("request_timeout_ms")
                if kafka_request_timeout_ms is not None:
                    flattened_data["kafka_request_timeout_ms"] = kafka_request_timeout_ms
                kafka_socket_timeout_ms = kafka.get("socket_timeout_ms")
                if kafka_socket_timeout_ms is not None:
                    flattened_data["kafka_socket_timeout_ms"] = kafka_socket_timeout_ms
                kafka_reconnect_backoff_ms = kafka.get("reconnect_backoff_ms")
                if kafka_reconnect_backoff_ms is not None:
                    flattened_data["kafka_reconnect_backoff_ms"] = kafka_reconnect_backoff_ms
                kafka_reconnect_backoff_max_ms = kafka.get("reconnect_backoff_max_ms")
                if kafka_reconnect_backoff_max_ms is not None:
                    flattened_data["kafka_reconnect_backoff_max_ms"] = kafka_reconnect_backoff_max_ms
                kafka_sasl = kafka.get("sasl")
                if kafka_sasl is not None:
                    kafka_sasl_mechanism = kafka_sasl.get("mechanism")
                    if kafka_sasl_mechanism is not None:
                        flattened_data["kafka_sasl_mechanism"] = kafka_sasl_mechanism
                    kafka_sasl_username = kafka_sasl.get("username")
                    if kafka_sasl_username is not None:
                        flattened_data["kafka_sasl_username"] = SecretStr(kafka_sasl_username)
                    kafka_sasl_password = kafka_sasl.get("password")
                    if kafka_sasl_password is not None:
                        flattened_data["kafka_sasl_password"] = SecretStr(kafka_sasl_password)
                kakfa_producer = kafka.get("producer")
                if kakfa_producer is not None:
                    kafka_producer_acks = kakfa_producer.get("acks")
                    if kafka_producer_acks is not None:
                        flattened_data["kafka_producer_acks"] = kafka_producer_acks
                    kafka_retries = kakfa_producer.get("retries")
                    if kafka_retries is not None and isinstance(kafka_retries, int):
                        flattened_data["kafka_retry_policy"] = kafka_retries
                    kafka_compression_type = kakfa_producer.get("compression")
                    if kafka_compression_type is not None:
                        flattened_data["kafka_compression_type"] = kafka_compression_type
                    kafka_linger_ms = kakfa_producer.get("linger_ms")
                    if kafka_linger_ms is not None and isinstance(kafka_linger_ms, int):
                        flattened_data["kafka_producer_linger_ms"] = kafka_linger_ms
                    kafka_max_workers = kakfa_producer.get("max_workers")
                    if kafka_max_workers is not None and isinstance(kafka_max_workers, int):
                        flattened_data["kafka_max_workers"] = kafka_max_workers
                    kafka_batch_size = kakfa_producer.get("batch_size")
                    if kafka_batch_size is not None and isinstance(kafka_batch_size, int):
                        flattened_data["kafka_batch_size"] = kafka_batch_size
                kafka_max_in_flight_requests_per_connection = kafka.get("max_in_flight_requests_per_connection")
                if kafka_max_in_flight_requests_per_connection is not None and isinstance(kafka_max_in_flight_requests_per_connection, int):
                    flattened_data["kafka_max_in_flight_requests_per_connection"] = kafka_max_in_flight_requests_per_connection
                kafka_max_workers = kafka.get("max_workers")
                if kafka_max_workers is not None and isinstance(kafka_max_workers, int):
                    flattened_data["kafka_max_workers"] = kafka_max_workers
                kafka_batch_size = kafka.get("batch_size")
                if kafka_batch_size is not None and isinstance(kafka_batch_size, int):
                    flattened_data["kafka_batch_size"] = kafka_batch_size
                kafka_buffer_timeout = kafka.get("buffer_timeout")
                if kafka_buffer_timeout is not None and isinstance(kafka_buffer_timeout, (int, float)):
                    flattened_data["kafka_buffer_timeout"] = kafka_buffer_timeout

                kafka_topics = kafka.get("topics", {})
                if isinstance(kafka_topics, dict):
                    kafka_topic_event = kafka_topics.get("event")
                    kafka_topic_log = kafka_topics.get("log")
                    kafka_topic_metric = kafka_topics.get("metric")
                    kafka_topic_span = kafka_topics.get("span")
                    if kafka_topic_event is not None:
                        flattened_data["kafka_topic_event"] = kafka_topic_event
                    if kafka_topic_log is not None:
                        flattened_data["kafka_topic_log"] = kafka_topic_log
                    if kafka_topic_metric is not None:
                        flattened_data["kafka_topic_metric"] = kafka_topic_metric
                    if kafka_topic_span is not None:
                        flattened_data["kafka_topic_span"] = kafka_topic_span
            else:
                flattened_data["kafka_enabled"] = False
            # open telemetry
            otel: dict = exporters_data.get("otel", {})
            otel_enabled: bool = otel.get("enabled", False)
            if otel_enabled:
                flattened_data["otel_mcp_exporter_enabled"] = True
                otel_service_name = otel.get("service_name")
                if otel_service_name is not None:
                    flattened_data["otel_mcp_service_name"] = otel_service_name
                otel_span_prefix = otel.get("span_prefix")
                if otel_span_prefix is not None:
                    flattened_data["otel_mcp_span_prefix"] = otel_span_prefix
                otel_endpoint = otel.get("endpoint")
                if otel_endpoint is not None:
                    flattened_data["otel_endpoint"] = otel_endpoint
                otel_headers = otel.get("headers")
                if otel_headers is not None:
                    flattened_data["otel_headers"] = _wrap_secret_headers(otel_headers)
                otel_signals = otel.get("signals", {})
                for signal_name in ("traces", "metrics", "logs"):
                    if signal_name in otel_signals:
                        flattened_data[f"otel_{signal_name}_enabled"] = otel_signals[signal_name]
                otel_metrics_export_interval_ms = otel.get("metrics_export_interval_ms")
                if otel_metrics_export_interval_ms is not None:
                    flattened_data["otel_metrics_export_interval_ms"] = otel_metrics_export_interval_ms
            # file
            file_cfg: dict = exporters_data.get("file", {})
            file_enabled: bool = file_cfg.get("enabled", False)
            if file_enabled:
                flattened_data["file_enabled"] = True
                file_path = next(iter(file_cfg.get(label) for label in _FILE_EXPORTER_LOGS_ALIASES if label in file_cfg), None)
                if file_path is not None:
                    flattened_data["file_exporter_logs"] = Path(file_path)
                max_mb_per_file = next(iter(file_cfg.get(label) for label in _MAX_MB_PER_FILE_ALIASES if label in file_cfg), None)
                if max_mb_per_file is not None:
                    flattened_data["max_mb_per_file"] = max_mb_per_file
            # sqlite
            sqlite: dict = exporters_data.get("sqlite", {})
            sqlite_enabled: bool = sqlite.get("enabled", False)
            if sqlite_enabled:
                flattened_data["sqlite_enabled"] = True
                sqlite_path = next(iter(sqlite.get(label) for label in _SQLITE_URI_ALIASES if label in sqlite), None)
                if sqlite_path is not None:
                    flattened_data["sqlite_uri"] = Path(sqlite_path)

            if flattened_data:
                self._apply_flattened_file_values(flattened_data)

        config_logger.info("JSON config file was loaded into AIMonitor settings")
    
    @staticmethod
    def _unwrap_secret(value: Optional[SecretStr | str]) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            return value.get_secret_value()
        return value

    def get_kafka_config(self) -> dict:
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
            "max.in.flight.requests.per.connection": kafka.max_in_flight_requests_per_connection if kafka.max_in_flight_requests_per_connection is not None else 5,
            "linger.ms": producer.linger_ms if producer.linger_ms is not None else 5,
            "compression.type": producer.compression if producer.compression is not None else "none",
            "delivery.timeout.ms": kafka.delivery_timeout_ms if kafka.delivery_timeout_ms is not None else 120000,
            "request.timeout.ms": kafka.request_timeout_ms if kafka.request_timeout_ms is not None else 30000,
            "socket.timeout.ms": kafka.socket_timeout_ms if kafka.socket_timeout_ms is not None else 30000,
            "reconnect.backoff.ms": kafka.reconnect_backoff_ms if kafka.reconnect_backoff_ms is not None else 1000,
            "reconnect.backoff.max.ms": kafka.reconnect_backoff_max_ms if kafka.reconnect_backoff_max_ms is not None else 30000,
        }

        if kafka.sasl_mechanism:
            conf["sasl.mechanism"] = kafka.sasl_mechanism
        if kafka.sasl_username:
            conf["sasl.username"] = self._unwrap_secret(kafka.sasl_username)
        if kafka.sasl_password:
            conf["sasl.password"] = self._unwrap_secret(kafka.sasl_password)

        return conf

    def _sync_nested_sections(self):
        self.app = AppSettings(env_code=self.env_code, logger_level=self.logger_level)
        self.tracking = TrackingSettings(
            enabled=self.enabled,
            track_metrics=self.track_metrics,
            track_events=self.track_events,
            track_logs=self.track_logs,
        )
        self.health = HealthSettings(
            healthcheck_enabled=self.healthcheck_enabled,
            healthcheck_interval=self.healthcheck_interval,
            healthcheck_timeout=self.healthcheck_timeout,
            healthcheck_retry_policy=self.healthcheck_retry_policy,
            healthcheck_recovery_timeout=self.healthcheck_recovery_timeout,
        )
        self.exporters = ExporterSettings(
            redis=RedisExporterSettings(enabled=self.redis_enabled, url=self.redis_url),
            mongodb=RedisExporterSettings(enabled=self.mongodb_enabled, url=self.mongodb_url),
            postgres=RedisExporterSettings(enabled=self.postgres_enabled, url=self.postgres_url),
            prometheus=PrometheusExporterSettings(
                enabled=self.prometheus_enabled,
                url=self.prometheus_url,
                bearer_token=self.prometheus_bearer_token,
            ),
            kafka=KafkaExporterSettings(
                enabled=self.kafka_enabled,
                bootstrap_servers=self.kafka_bootstrap_servers,
                security_protocol=self.kafka_security_protocol,
                sasl_mechanism=self.kafka_sasl_mechanism,
                sasl_username=self.kafka_sasl_username,
                sasl_password=self.kafka_sasl_password,
                group_id=self.kafka_group_id,
                auto_offset_reset=self.kafka_auto_offset_reset,
                retry_policy=self.kafka_retry_policy,
                delivery_timeout_ms=self.kafka_delivery_timeout_ms,
                request_timeout_ms=self.kafka_request_timeout_ms,
                socket_timeout_ms=self.kafka_socket_timeout_ms,
                reconnect_backoff_ms=self.kafka_reconnect_backoff_ms,
                reconnect_backoff_max_ms=self.kafka_reconnect_backoff_max_ms,
                max_in_flight_requests_per_connection=self.kafka_max_in_flight_requests_per_connection,
                buffer_timeout=self.kafka_buffer_timeout,
                producer=KafkaProducerSettings(
                    acks=self.kafka_producer_acks,
                    linger_ms=self.kafka_producer_linger_ms,
                    compression=self.kafka_compression_type,
                    max_workers=self.kafka_max_workers,
                    batch_size=self.kafka_batch_size,
                    retries=self.kafka_retry_policy,
                ),
                topics=KafkaTopicsSettings(
                    event=self.kafka_topic_event,
                    metric=self.kafka_topic_metric,
                    log=self.kafka_topic_log,
                    span=self.kafka_topic_span,
                )
            ),
            otel=OpenTelemetryExporterSettings(
                enabled=self.otel_mcp_exporter_enabled,
                service_name=self.otel_mcp_service_name,
                span_prefix=self.otel_mcp_span_prefix,
                endpoint=self.otel_endpoint,
                headers=self.otel_headers,
                signals=OpenTelemetrySignalsSettings(
                    traces=self.otel_traces_enabled,
                    metrics=self.otel_metrics_enabled,
                    logs=self.otel_logs_enabled,
                ),
                metrics_export_interval_ms=self.otel_metrics_export_interval_ms,
            ),
            file=FileExporterSettings(
                enabled=self.file_enabled,
                path=self.file_exporter_logs,
                max_mb_per_file=self.max_mb_per_file,
            ),
            sqlite=SQLiteExporterSettings(
                enabled=self.sqlite_enabled,
                uri=self.sqlite_uri,
            ),
        )
        return self

    def _prepare_for_file_load(self) -> None:
        self.model_fields_set.difference_update(self._file_loaded_fields)
        self._file_loaded_fields.clear()

    def _apply_flattened_file_values(self, flattened_data: dict[str, Any]) -> None:
        loaded_fields = set()
        for field_name, value in flattened_data.items():
            if field_name not in self.__class__.model_fields:
                continue
            if value is None:
                continue
            if field_name in self.model_fields_set:
                continue
            try:
                if field_name == "file_exporter_logs":
                    if isinstance(value, (str, Path)):
                        value = Path(value)
                setattr(self, field_name, value)
                loaded_fields.add(field_name)
            except Exception:
                pass
        self.model_fields_set.update(loaded_fields)
        self._file_loaded_fields.update(loaded_fields)
        self._sync_nested_sections()

    @model_validator(mode="after")
    def sync_nested_sections(self) -> Self:
        return self._sync_nested_sections()

    @field_validator("redis_url", "mongodb_url", "postgres_url", mode="before")
    @classmethod
    def validate_urls(cls, v: Optional[Any]) -> Optional[Any]:
        if v is None or v == "":
            return None
        if isinstance(v, AnyUrl):
            return v
        if not isinstance(v, str):
            raise ValueError(f"URL value must be a string, got {type(v)}")
        parsed = parse.urlparse(v)
        if not parsed.scheme or not parsed.netloc:
            raise ValueError(f"Invalid URL for service: {v}")
        if not any(v.startswith(prefix) for prefix in _VALID_URLS):
            raise ValueError(f"Invalid URL for service: {v}")
        return v

    @field_validator("max_mb_per_file")
    @classmethod
    def validate_size(cls, v: Optional[float]) -> Optional[float]:
        if not isinstance(v, (float, int)):
            raise ValueError(f"Max file size should be float or integer, not {type(v)}")
        if v <= 0:
            raise ValueError("Max file size should be positive")
        return float(v)

    @field_validator("retries_policy")
    @classmethod
    def validate_retries_policy(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return 0
        if not isinstance(v, (int, float)):
            raise ValueError(f"Retries must be int or float, not {type(v)}")
        if v < 0:
            raise ValueError("Retries policy must be greater or equal than 0")
        return int(v)

    @field_validator("env_code", mode="before")
    @classmethod
    def validate_env_code(cls, v: Optional[object]) -> Optional[_VALID_ENV_CODE]:
        if v is None:
            return _VALID_ENV_CODE.ENV
        if isinstance(v, _VALID_ENV_CODE):
            return v
        if isinstance(v, str):
            normalized = v.upper()
            for member in _VALID_ENV_CODE:
                if member.value == normalized:
                    return member
            raise ValueError(f"env code {v} is not allowed, use {[member.value for member in _VALID_ENV_CODE]}")
        raise ValueError(f"env code {v} is not allowed")

    @field_validator("sensitive_keys", mode="before")
    @classmethod
    def validate_sensitive_keys(cls, v: Optional[Any]) -> Optional[set[str]]:
        if v is None:
            return set()
        if isinstance(v, str):
            return {item.strip().lower() for item in v.split(",") if item.strip()}
        if isinstance(v, (list, tuple, set)):
            return {str(item).strip().lower() for item in v if str(item).strip()}
        raise ValueError("sensitive_keys must be a string, list, tuple, or set")
    
    @field_validator("healthcheck_enabled", mode="before")
    @classmethod
    def validate_healthcheck_enabled(cls, v: Optional[bool]) -> Optional[bool]:
        if v is None:
            return True
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            normalized = v.strip().lower()
            if normalized in {"true", "1", "yes", "on"}:
                return True
            if normalized in {"false", "0", "no", "off"}:
                return False
        raise ValueError("healthcheck_enabled must be a boolean value or one of: true, false, 1, 0, yes, no, on, off")




@lru_cache
def get_settings() -> AIMonitorSettings:
    return AIMonitorSettings()


settings = get_settings()
>>>>>>> Stashed changes
