# Configuration Guide

AIMonitor loads configuration from environment variables, `.env` files, YAML files, and JSON files. The runtime model is defined in `AIMonitorSettings`, and exporter registration is handled by the async bootstrap function.

## Runtime bootstrap

Use the async bootstrap instead of calling sync helpers from inside the active event loop:

```python
from aimonitor.bootstrap import initialize_monitor

async def main():
    settings = await initialize_monitor("config.yaml")
  print(settings.exporters.prometheus.enabled, settings.exporters.kafka.enabled)
```

The `initialize_monitor()` function:

1. Loads the config file into `AIMonitorSettings`
2. Applies environment variables with highest precedence
3. Registers only the exporters that are enabled in the config
4. Returns the settings instance for runtime use

## Environment variables

Environment variables use the `AIMONITOR__` prefix. A double underscore separates
nested sections; underscores inside a field name remain single. For example,
`AIMONITOR__EXPORTERS__PROMETHEUS__URL` maps to
`settings.exporters.prometheus.url`. Common examples:

```bash
<<<<<<< Updated upstream
AIMONITOR__APP__ENV_CODE=DEV
AIMONITOR__TRACKING__TRACK_METRICS=true
AIMONITOR__TRACKING__TRACK_EVENTS=true
AIMONITOR__TRACKING__TRACK_LOGS=true
AIMONITOR__TELEMETRY__INNER_TELEMETRY=false
AIMONITOR__TELEMETRY__HEALTHCHECK_ENABLED=true
AIMONITOR__TELEMETRY__HEALTHCHECK_INTERVAL=60
AIMONITOR__EXPORTERS__PROMETHEUS__URL=http://localhost:9000
AIMONITOR__EXPORTERS__SQLITE__URI=./aimonitor.sqlite
AIMONITOR__EXPORTERS__FILE__PATH=./logs
AIMONITOR__EXPORTERS__FILE__MAX_MB_PER_FILE=10.0
AIMONITOR__EXPORTERS__RETRIES_POLICY=3
AIMONITOR__EXPORTERS__OTEL__ENABLED=true
AIMONITOR__EXPORTERS__OTEL__SERVICE_NAME=my-service
AIMONITOR__EXPORTERS__OTEL__SPAN_PREFIX=mcp.tool
AIMONITOR__EXPORTERS__OTEL__ENDPOINT=http://localhost:4318
AIMONITOR__EXPORTERS__OTEL__SIGNALS__TRACES=true
AIMONITOR__EXPORTERS__OTEL__SIGNALS__METRICS=false
AIMONITOR__EXPORTERS__OTEL__SIGNALS__LOGS=false
AIMONITOR__EXPORTERS__OTEL__METRICS_EXPORT_INTERVAL_MS=60000
=======
AIMONITOR_ENV=ENV
AIMONITOR_TRACK_METRICS=true
AIMONITOR_TRACK_EVENTS=true
AIMONITOR_TRACK_LOGS=true
AIMONITOR_HEALTHCHECK_ENABLED=true
AIMONITOR_HEALTHCHECK_INTERVAL=60
AIMONITOR_PROMETHEUS_URL=http://localhost:9000
AIMONITOR_SQLITE_URI=./aimonitor.sqlite
AIMONITOR_FILE_PATH=./logs
AIMONITOR_MAX_MB_PER_FILE=10.0
AIMONITOR_RETRIES_POLICY=3
AIMONITOR_OTEL_MCP_EXPORTER_ENABLED=true
AIMONITOR_OTEL_MCP_SERVICE_NAME=my-service
AIMONITOR_OTEL_MCP_SPAN_PREFIX=mcp.tool
AIMONITOR_OTEL_ENDPOINT=http://localhost:4318
AIMONITOR_OTEL_TRACES_ENABLED=true
AIMONITOR_OTEL_METRICS_ENABLED=false
AIMONITOR_OTEL_LOGS_ENABLED=false
AIMONITOR_OTEL_METRICS_EXPORT_INTERVAL_MS=60000
>>>>>>> Stashed changes
```

### Secret references in YAML

Do not store credentials in the configuration file. In YAML, reference an environment variable with `$secrets.VARIABLE_NAME`; AIMonitor substitutes the reference when loading the file. References are also supported inside a string, such as `Bearer $secrets.OTEL_TOKEN`.

```yaml
exporters:
  kafka:
    enabled: true
    sasl:
      mechanism: "PLAIN"
      username: "$secrets.KAFKA_USERNAME"
      password: "$secrets.KAFKA_PASSWORD"
```

Define the variables in the process environment before starting the application:

```bash
export KAFKA_USERNAME="aimonitor-user"
export KAFKA_PASSWORD="..."
```

The name after `$secrets.` is looked up exactly as written; it does not use the
`AIMONITOR__` prefix. YAML loading fails explicitly if the variable is missing
or empty. This syntax is supported when loading YAML; JSON loading does not
resolve it.
Prometheus exporter settings can also be supplied directly through
`AIMONITOR__EXPORTERS__PROMETHEUS__BEARER_TOKEN`.

## YAML configuration

AIMonitor accepts a nested exporter layout, including Kafka producer settings and health checks:

```yaml
app:
  env: DEV

tracking:
  enabled: true
  track_metrics: true
  track_events: true
  track_logs: true

health:
  healthcheck_enabled: true
  healthcheck_interval: 60
  healthcheck_timeout: 10
  healthcheck_retry_policy: 3
  healthcheck_recovery_timeout: 10

exporters:
  prometheus:
    enabled: true
    url: "http://localhost:9000"
    bearer_token: "$secrets.PROMETHEUS_SCRAPE_TOKEN"

  file:
    enabled: true
    file_path: "./tmp_runtime_logs"

  otel:
    enabled: true
    service_name: "aimonitor-test"
    span_prefix: "mcp.test"
    endpoint: "http://localhost:4318"
    headers:
      Authorization: "Bearer $secrets.OTEL_EXPORTER_TOKEN"
    signals:
      traces: true
      metrics: false
      logs: false
    metrics_export_interval_ms: 60000

  kafka:
    enabled: true
    bootstrap_servers: "localhost:9092"
    security_protocol: "SASL_SSL"
    producer:
      acks: "all"
      retries: 3
      linger_ms: 5
      compression: "none"
      batch_size: 2048
      max_workers: 12
    topics:
      event: "my-app-events"
      metric: "my-app-metrics"
      span: "my-app-span"
      log: "my-app-log"
```

Then load it with:

```python
from aimonitor.configs.config import get_settings

settings = get_settings()
await settings.load_from_yaml("config.yaml")
```

## JSON configuration

```json
{
  "app": {
    "env": "ENV"
  },
  "tracking": {
    "enabled": true,
    "track_metrics": true,
    "track_events": true,
    "track_logs": true
  },
  "health": {
    "healthcheck_enabled": true,
    "healthcheck_interval": 60,
    "healthcheck_timeout": 10,
    "healthcheck_retry_policy": 3,
    "healthcheck_recovery_timeout": 10
  },
  "exporters": {
    "prometheus": {
      "enabled": true,
      "url": "http://localhost:9000"
    },
    "kafka": {
      "enabled": true,
      "bootstrap_servers": "localhost:9092",
      "producer": {
        "acks": "all",
        "batch_size": 2048,
        "max_workers": 12
      }
    }
  }
}
```

```python
from aimonitor.configs.config import get_settings

settings = get_settings()
await settings.load_from_json("config.json")
```

## Runtime fields

The configuration is organized into `app`, `tracking`, `health`, and `exporters` sections. These nested sections are the runtime source of truth.

## Default values

The most relevant defaults are:

| Section                      | Setting                  | Default                                                      |
| ---------------------------- | ------------------------ | ------------------------------------------------------------ |
| `app`                      | `env_code`             | `DEV`                                                      |
| `app`                      | `logger_level`         | `INFO`                                                     |
| `tracking`                 | `enabled`              | `true`                                                     |
| `tracking`                 | `track_metrics`        | `true`                                                     |
| `tracking`                 | `track_events`         | `true`                                                     |
| `tracking`                 | `track_logs`           | `true`                                                     |
<<<<<<< Updated upstream
| `telemetry`                | `inner_telemetry`      | `false`                                                    |
| `telemetry`                | `healthcheck_enabled`  | `true`                                                     |
| `telemetry`                | `healthcheck_interval` | `60` seconds                                               |
| `telemetry`                | `healthcheck_timeout` | `10` seconds                                               |
| `telemetry`                | `healthcheck_retry_policy` | `3`                                                     |
| `telemetry`                | `healthcheck_recovery_timeout` | `10` seconds                                       |
=======
| `health`                   | `healthcheck_enabled`  | `true`                                                     |
| `health`                   | `healthcheck_interval` | `60` seconds                                               |
| `health`                   | `healthcheck_timeout` | `10` seconds                                               |
| `health`                   | `healthcheck_retry_policy` | `3`                                                     |
| `health`                   | `healthcheck_recovery_timeout` | `10` seconds                                       |
>>>>>>> Stashed changes
| `security`                 | `sensitive_keys`       | password, token, api_key, secret, and other credential names |
| `exporters.redis`          | `enabled`              | `false`                                                    |
| `exporters.redis`          | `url`                  | `null`                                                     |
| `exporters.mongodb`        | `enabled`              | `false`                                                    |
| `exporters.mongodb`        | `url`                  | `null`                                                     |
| `exporters.postgres`       | `enabled`              | `false`                                                    |
| `exporters.postgres`       | `url`                  | `null`                                                     |
| `exporters.prometheus`     | `enabled`              | `false`                                                    |
| `exporters.prometheus`     | `url`                  | `null`                                                     |
| `exporters.kafka`          | `enabled`              | `false`                                                    |
| `exporters.kafka`          | `security_protocol`    | `null`                                                     |
| `exporters.kafka`          | `auto_offset_reset`    | `null`                                                     |
| `exporters.kafka`          | `group_id`             | `aimonitor-group`                                          |
| `exporters.kafka`          | `buffer_timeout`       | `null` in settings, `1.0` seconds at bootstrap           |
| `exporters.kafka.producer` | `acks`                 | `all`                                                      |
| `exporters.kafka.producer` | `retries`              | `3`                                                        |
| `exporters.kafka.producer` | `linger_ms`            | `5`                                                        |
| `exporters.kafka.producer` | `compression`          | `none`                                                     |
| `exporters.kafka.producer` | `max_workers`          | `5` at bootstrap                                           |
| `exporters.kafka.producer` | `batch_size`           | `10` at bootstrap                                          |
| `exporters.file`           | `enabled`              | `false`                                                    |
| `exporters.file`           | `path`                 | `./logs`                                                   |
| `exporters.file`           | `max_mb_per_file`      | `10.0`                                                     |
| `exporters.sqlite`         | `enabled`              | `false`                                                    |
| `exporters.sqlite`         | `uri`                  | `null`                                                     |
| `exporters.otel`           | `enabled`              | `false`                                                    |
| `exporters.otel`           | `service_name`         | `aimonitor-mcp`                                            |
| `exporters.otel`           | `span_prefix`          | `mcp.tool`                                                 |
| `exporters.otel`           | `endpoint`              | `http://localhost:4318`                                    |
| `exporters.otel`           | `headers`               | Empty mapping; values are masked `SecretStr` values        |
| `exporters.otel.signals`   | `traces`                | `false`                                                    |
| `exporters.otel.signals`   | `metrics`               | `false`                                                    |
| `exporters.otel.signals`   | `logs`                  | `false`                                                    |
| `exporters.otel`           | `metrics_export_interval_ms` | `60000`                                               |

The exporter constructors also have explicit standalone defaults. Bootstrap passes the configured values when an exporter is initialized.

### Health checks

- `health.healthcheck_enabled`
- `health.healthcheck_interval`
- `health.healthcheck_timeout`
- `health.healthcheck_retry_policy`
- `health.healthcheck_recovery_timeout`

These settings control the background exporter health-check and recovery loop.

### Kafka exporter

- `exporters.kafka.enabled`
- `exporters.kafka.bootstrap_servers`
- `exporters.kafka.producer.acks`
- `exporters.kafka.producer.retries`
- `exporters.kafka.producer.max_workers`
- `exporters.kafka.producer.batch_size`
- `exporters.kafka.buffer_timeout`
- `exporters.kafka.producer.linger_ms`

`get_kafka_config()` builds the exact dict expected by the Confluent Kafka producer.

## Configuration precedence

Settings are applied in this order (highest to lowest priority):

1. **Environment variables** (`AIMONITOR__` prefix; `__` separates nested sections)
2. Runtime values from `load_from_yaml()` / `load_from_json()`
3. Built-in defaults in `AIMonitorSettings`

Environment variables always override file-based configuration. This enables secure credential injection and environment-specific overrides.

## Sensitive data redaction

These keys are redacted by default:

- password
- token
- api_key
- secret
- apikey
- access_token
- client_secret
- private_key
- credentials

You can extend this list with:

```python
settings = get_settings()
settings.security.sensitive_keys.add("my_secret_field")
```

## Troubleshooting

### Config is not loading

Check that the file exists and that the YAML/JSON structure matches the runtime schema:

```python
settings = get_settings()
await settings.load_from_yaml("config.yaml")
```

### Kafka values are ignored

Make sure they are placed in the correct structure:

```yaml
exporters:
  kafka:
    enabled: true
    producer:
      batch_size: 2048
      max_workers: 12
```

## References

- [Pydantic Settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)
- [Confluent Kafka Python client](https://docs.confluent.io/platform/current/clients/confluent-kafka-python/html/index.html)
