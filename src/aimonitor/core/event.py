from pydantic import (
    BaseModel,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional
from uuid import uuid4
import socket
from aimonitor.configs.config import get_settings
from aimonitor.utils.security import redact_sensitive_data
from datetime import datetime

settings = get_settings()

## ENUMS

class Status(str, Enum):
    """
    Status enum for tool success
    List of possible statuses:
    - success: the tool executed successfully.
    - error: The tool returned an error field, but executed successfully.
    - failure: the tool failed to execute successfully.
    - warning: the tool executed with warnings.
    """
    SUCCESS = "success"
    ERROR = "error"
    FAILURE = "failure"
    WARNING = "warning"
    UNKNOWN = "unknown"


class LogStatus(str, Enum):
    """
    Status for logs. List of possible log statuses:
    - critical: a critical error occurred.
    - error: an error occurred.
    - warning: a warning was generated.
    - info: informational message.
    - debug: debug message.
    """
    CRITICAL = "critical" 
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"
    DEBUG = "debug"


class MetricType(str, Enum):
    """
    Allowed types of metrics
    """
    GAUGE = "gauge"
    COUNTER = "counter"
    HISTOGRAM = "histogram"


class SignalType(str, Enum):
    """
    Type of observability signal emitted by the public API.
    List of possible signal types:
    - tool_call: a tool request observed in an LLM response.
    - log: a log signal.
    - metric: a metric signal.
    - span: a tracing span signal.
    - llm_call: a non-streaming LLM usage signal.
    - llm_streaming_call: a streaming LLM usage signal.
    - inner: an internal SDK signal related to the health of the SDK, not meant for user consumption.
    """
    MCP = "mcp"
    LOG = "log"
    METRIC = "metric"
    SPAN = "span"
    _INNER = "inner"  # Internal SDK signal, not meant for user consumption
    LLM_CALL = "llm_call"
    LLM_STREAMING_CALL = "llm_streaming_call"
    TOOL_CALL = "tool_call"


class MCPMessageKind(str, Enum):
    """
    Kind of mcp message:
    - request
    - notification
    """
    REQUEST = "request"
    NOTIFICATION = "notification"
    UNKNOWN = "unknown"

# Health

class HealthStatus(str, Enum):
    """
    Health status of the exporters of the SDK, but not the SDK itself.
    List of possible health statuses:
    - healthy: the last health check was successful.
    - starting: the exporter was registered but has not yet completed its first health check.
    - recovering: last health check failed but the exporter is attempting to recover.
    - down: the health check completed and returned False; the exporter is not healthy.
    - failure: during a health check, the check could not complete because it raised an exception or timed out. The same status may represent an exporter operation failure outside a health check.
    - stopped: the exporter has been stopped manually and is no longer operational.
    - unused: the exporter is not being used.
    """
    HEALTHY = "healthy" # the last health check was successful.
    STARTING = "starting" # the exporter was registered but has not yet completed its first health check.
    RECOVERING = "recovering" # last health check failed but the exporter is attempting to recover.
    DOWN = "down" # healthcheck completed and returned False.
    FAILURE = "failure" # healthcheck or exporter operation could not complete.
    STOPPED = "stopped" # the exporter has been stopped and is not operational.
    UNUSED = "unused" # the exporter is not being used.
    # NOTE: given that the user can create any custom health statuses, this list may not be exhaustive. To do so, we'd have to account for every class that inherits from BaseExporter


class SDKHealthStatus(str, Enum):
    """
    Health status of the SDK itself.
    List of possible health statuses:
    - healthy: the SDK is fully operational.
    - starting: the SDK is initializing.
    - degraded: the SDK is operational but experiencing issues.
    - down: the SDK is not operational.
    """
    HEALTHY = "healthy"
    STARTING = "starting"
    DEGRADED = "degraded"
    DOWN = "down"
    EMPTY = "empty"


class Provider(str, Enum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    UNKNOWN = "unknown"


## EVENTS

# Base signal

class BaseSignal(BaseModel):
    id: str = Field(default="", description="Unique identifier for the signal, prefixed by the signal kind for easier routing and tracing.")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), description="The timestamp of when the signal was generated.")
    event_type: SignalType
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Additional metadata associated with the signal.")
    environment: Optional[str] = Field(default=settings.app.env_code, description="The environment in which the signal was generated, e.g., 'production', 'staging', etc.")
    hostname: str = Field(default_factory=lambda: socket.gethostname(), description="The hostname of the machine where the signal was generated.")
    version: str = Field(default="", description="The version of the application or service generating the signal.")

    @model_validator(mode="before")
    @classmethod
    def _ensure_id_with_signal_prefix(cls, data):
        if isinstance(data, dict) and not data.get("id"):
            event_type = data.get("event_type")
            if event_type is None:
                event_type_field = cls.model_fields.get("event_type")
                event_type = (
                    event_type_field.default
                    if event_type_field is not None
                    else SignalType.MCP
                )
            if isinstance(event_type, Enum):
                event_type = event_type.value
            if not isinstance(event_type, str):
                event_type = SignalType.MCP.value
            data["id"] = f"{event_type}-{uuid4()}"
        return data


# MCP 

class BaseMCPEvent(BaseSignal):
    """
    Base MCP Event for every mcp request made (tools/call, notification/initialized, tools/list, etc.)
    """
    event_type: SignalType = Field(default=SignalType.MCP, description="MCP type of signal")
    session_id: Optional[str | None] = Field(default="", description="id of the session conection (HTTP, Websocket)") # Need to find a way
    delta: float = Field(default=0.0, description="The execution time of the event.")
    mcp_method: Optional[str | None] = None # "Type of mcp action/method: notification/initialized, tools/call, tools/list, etc."
    operation_category: Optional[str | None] = None # "Type of operation such as tool, resource, prompt, lifecycle, etc."
    message_kind: Optional[MCPMessageKind] = Field(default=MCPMessageKind.UNKNOWN)
    protocolVersion: Optional[str] | None = None

# Pre 2025/11/25 stateless update
# handshake not throught initialize, keep for backwards compatibility
# Will not be used for full stateless mcp
class MCPInitializeEvent(BaseMCPEvent):
    """
    initialize mcp event
    """
    pass

class MCPDiscoverEvent(BaseMCPEvent):
    """
    server/discover MCP event
    """
    result: Any = Field(default=None, description="Discovery result when result capture is enabled.")

class MCPToolsListEvent(BaseMCPEvent):
    """
    tools/list mcp event
    """
    total_num_tools: int | None = None
    list_tools: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Tool names, descriptions, and schemas returned by tools/list.",
    )


class MCPReadResourceEvent(BaseMCPEvent):
    """
    resources/read mcp event
    """
    name: str = ""
    uri: str = ""
    description: str | None = None
    size: int | None = None
    mime_type: str | None = None


class MCPGetPromptEvent(BaseMCPEvent):
    """
    prompts/get mcp event
    """
    name: str = ""
    title: str | None = None
    description: str | None = None
    arguments: dict[str, str] = Field(default_factory=dict)


class MCPToolsDescribeEvent(BaseMCPEvent):
    """
    tools/describe mcp event
    """

class MCPUnknownEvent(BaseMCPEvent):
    """
    Unknown event to AIMonitor, moniker
    """

class MCPToolsCallEvent(BaseMCPEvent):
    """
    Event generated for an MCP tools/call operation.
    """
    tool_name: str = Field(default="", description="The name of the tool that generated the event.")
    args: dict = Field(default_factory=dict, description="The arguments passed to the tool that generated the event.")
    status: Status = Field(default=Status.UNKNOWN, description="The status of the event.")
    error: str = Field(default="", description="The error message of the event if any.")
    result: Any = Field(default=None, description="The result of the event.")
    trace_id: str = Field(default_factory=lambda: str(uuid4()), description="The trace identifier shared with nested spans.")



# Metrics and span events
# TODO: Adapt and syncronize native api with fastmcp api

class LogEvent(BaseSignal):
    event_type: SignalType = SignalType.LOG
    message: str
    level: LogStatus = LogStatus.INFO
    source: str


class MetricEvent(BaseSignal):
    event_type: SignalType = SignalType.METRIC
    name: str
    value: float | int
    metric_type: MetricType = MetricType.GAUGE
    labels: Dict[str, str] = Field(default_factory=dict)
    unit: str = Field(default="", description="The unit of the measurement.")


class SpanEvent(BaseSignal):
    """
    This event is used to mark inner call tools for better atomic tracing.
    Used as a context manager to wrap inner calls and mark them as spans.
    """
    event_type: SignalType = Field(default=SignalType.SPAN, description="The kind of signal being emitted.")
    parent_id: str | None = Field(default=None, description="The ID of the parent span, if any. Used for nested span events. None if first event")
    trace_id: str = Field(default_factory=lambda: str(uuid4()), description="The ID of the trace that this span belongs to, base parent of a tool call trace. Used for distributed tracing.")
    span_id: str = Field(default="", description="The ID of the span. Used for distributed tracing. Different from inherited id of the BaseSignal, which is unique for each signal. This is used to identify the individual span in a distributed tracing system by context manager.")
    operation_name: str = Field(default="", description="Name of the operation being traced.")
    status: Status = Field(default=Status.UNKNOWN, description="The status of the span.")
    error: str = Field(default="", description="Error message in a tool executed found within a span if any.")
    delta: float = Field(default=0.0, description="The execution time of the span.")

    def register_error(self, msg: str) -> None:
        """
        When tool execution does not fail, but returns an 'error' or unwanted result, we can register it as an error in the span event.
        This method is meant to be used inside a span context manager. Gets the current span event from the context and registers the error in it.
        """
        self.status = Status.ERROR
        self.error = msg

# Health

class InnerEvent(BaseSignal):
    """
    This event is used for aimonitor self tracking, to track inner events of the SDK itself. It is not meant to be used by the user.
    """
    event_type: SignalType = Field(default=SignalType._INNER, description="The kind of signal being emitted.")
    message: str = Field(default="", description="Message describing the health check status.")


class HealthCheckSnapshot(InnerEvent):
    """
    This event is used to track the health of exporters, not the SDK itself. It is not meant to be used by the user.
    """
    exporter_name: str = Field(default="", description="The exporter associated with this health snapshot.")
    status: HealthStatus = Field(default=HealthStatus.STARTING, description="The status of the exporter health check.")
    last_check_started_at: datetime | None = Field(default=None, description="The timestamp when the last health check started.")
    last_check_finished_at: datetime | None = Field(default=None, description="The timestamp when the last health check finished.")
    last_success_at: datetime | None = Field(default=None, description="The timestamp when the last successful health check occurred.")
    last_failure_at: datetime | None = Field(default=None, description="The timestamp when the last failed health check occurred.")
    consecutive_failures: int = Field(default=0, description="The number of consecutive failed health checks.")
    consecutive_successes: int = Field(default=0, description="The number of consecutive successful health checks.")

class SDKHealthCheckSnapshot(InnerEvent):
    status: SDKHealthStatus = Field(default=SDKHealthStatus.HEALTHY, description="The health status of the SDK.")
    checked_at: datetime | None = Field(default=None, description="The timestamp when the SDK health was last checked.")
    summary: dict[str, int] = Field(default_factory=dict, description="A summary of the SDK health status.")
    exporters: dict[str, HealthCheckSnapshot] = Field(default_factory=dict, description="The health status of individual exporters.")


# LLM Consumptiom

class LLMEvent(BaseSignal):
    event_type: SignalType = Field(default=SignalType.LLM_CALL)
    provider: str = Field(default=Provider.UNKNOWN.value, description="Provider name, such as `openai` or `anthropic`")
    model: str = Field(default="", description="Model identifier reported or selcted by the caller")
    input_tokens: int | None = Field(default=None, ge=0, strict=True, description="Number of input or prompt tokens")
    output_tokens: int | None = Field(default=None, ge=0, strict=True, description="Number of output or completion tokens")
    total_tokens: int | None = Field(default=None, ge=0, strict=True, description="Total tokens consumed by the call")
    status: Status = Field(default=Status.UNKNOWN, description="Call result: `success`, `error`, `failure`, `warning`")
    operation: str = Field(default="", description="Logical operation, such as `chat_completion`, `response` or `embedding`")
    latency_seconds: float = Field(default=0.0, ge=0, description="End-to-end call duration in seconds")
    cached_input_tokens: int | None = Field(default=None, ge=0, strict=True)
    reasoning_output_tokens: int | None = Field(default=None, ge=0, strict=True)
    finish_reason: str | None = None
    provider_request_id: str | None = None
    cost_usd: float | None = Field(default=None, ge=0)
    credential_hint: str | None = None
    resource_hint: str | None = None

    @model_validator(mode="after")
    def _validate_token_totals(self):
        if (
            self.total_tokens is None
            and self.input_tokens is not None
            and self.output_tokens is not None
        ):
            self.total_tokens = self.input_tokens + self.output_tokens
        elif (
            self.total_tokens is not None
            and self.input_tokens is not None
            and self.output_tokens is not None
            and self.total_tokens != self.input_tokens + self.output_tokens
        ):
            raise ValueError("total_tokens must equal input_tokens + output_tokens")
        return self


class LLMStreamingEvent(LLMEvent):
    event_type: SignalType = Field(default=SignalType.LLM_STREAMING_CALL)
    trace_id: str = Field(default_factory=lambda: str(uuid4()), description="ID that identifies chunks of the same call")


class ToolEvent(BaseSignal):
    event_type: SignalType = Field(default=SignalType.TOOL_CALL)
    llm_call_id: str = Field(description="ID of the LLM event that requested this tool.")
    tool_name: str
    tool_call_id: str | None = None
    arguments: dict[str, Any] | None = None
    status: Status = Field(
        default=Status.UNKNOWN,
        description="Execution status; unknown when only the provider request was observed.",
    )
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None

    @field_validator("arguments", "metadata", mode="before")
    @classmethod
    def _redact_sensitive_payloads(cls, value: Any) -> Any:
        return redact_sensitive_data(value) if isinstance(value, dict) else value

    @field_serializer("arguments", "metadata")
    def _serialize_redacted_payloads(self, value: Any) -> Any:
        return redact_sensitive_data(value) if isinstance(value, dict) else value
