from __future__ import annotations

from collections.abc import AsyncGenerator, Generator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
import json
from typing import Any, Optional, Protocol
import time
from uuid import uuid4

from aimonitor.core.event import ( 
    MCPToolsCallEvent, 
    SignalType, 
    LogEvent, 
    MetricEvent, 
    Status, 
    LogStatus, 
    BaseSignal, 
    MetricType, 
    SpanEvent,
    LLMEvent,
    LLMStreamingEvent,
    Provider,
    ToolEvent,
)
from aimonitor.core.trace import Trace
from aimonitor.core.registry import registry
from aimonitor.utils.logger import logger
from aimonitor.configs.config import get_settings, _VALID_ENV_CODE
from aimonitor.utils.context import _trace_context
from aimonitor.core.types import LLMResponseType, identify_response
from aimonitor.utils.security import redact_sensitive_data

settings = get_settings()


def _is_signal_tracking_enabled(signal_type: SignalType) -> bool:
    tracking = settings.tracking
    if not tracking.enabled:
        return False
    return {
        SignalType.MCP: tracking.track_mcp,
        SignalType.LOG: tracking.track_logs,
        SignalType.METRIC: tracking.track_metrics,
        SignalType.SPAN: tracking.track_spans,
        SignalType.LLM_CALL: tracking.track_tokens,
        SignalType.LLM_STREAMING_CALL: tracking.track_tokens,
        SignalType.TOOL_CALL: tracking.track_tool_calls,
        SignalType._INNER: tracking.track_mcp,
    }[signal_type]


def _read_path(value: object, *path: str) -> Any:
    current: Any = value
    for name in path:
        if current is None:
            return None
        if isinstance(current, Mapping):
            current = current.get(name)
        else:
            current = getattr(current, name, None)
    return current


def _token_count(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _string_value(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _safe_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    redacted = redact_sensitive_data(metadata or {})
    return redacted if isinstance(redacted, dict) else {}


def _tool_arguments(value: Any) -> tuple[dict[str, Any] | None, str | None]:
    if isinstance(value, Mapping):
        parsed = dict(value)
    elif isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return None, "invalid_json"
    else:
        return None, "unavailable"

    if not isinstance(parsed, dict):
        return None, "not_an_object"
    return _safe_metadata(parsed), None


def _tool_call(
    *,
    key: str,
    tool_call_id: Any,
    tool_name: Any,
    arguments: Any = None,
    arguments_fragment: Any = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    result = {
        "key": key,
        "tool_call_id": _string_value(tool_call_id),
        "tool_name": _string_value(tool_name),
        "metadata": metadata or {},
    }
    if arguments is not None:
        result["arguments"] = arguments
    if isinstance(arguments_fragment, str):
        result["arguments_fragment"] = arguments_fragment
    return result


class LLMEventAdapter(Protocol):
    def extract(
        self, response: object, operation: str, streaming: bool = False
    ) -> dict[str, Any]:
        """Return normalized fields that are present in a recognized response."""
        ...


class _OpenAIResponseAdapter:
    def extract(
        self, response: object, operation: str, streaming: bool = False
    ) -> dict[str, Any]:
        original_response = response
        response_type = _string_value(_read_path(response, "type"))
        nested_response = _read_path(response, "response")
        if nested_response is not None:
            response = nested_response
        usage = _read_path(response, "usage")
        fields: dict[str, Any] = {
            "model": _string_value(_read_path(response, "model")),
            "provider_request_id": _string_value(_read_path(response, "id")),
            "metadata": {},
        }

        if operation == "chat_completion":
            fields.update(
                input_tokens=_token_count(_read_path(usage, "prompt_tokens")),
                output_tokens=_token_count(_read_path(usage, "completion_tokens")),
                total_tokens=_token_count(_read_path(usage, "total_tokens")),
                cached_input_tokens=_token_count(
                    _read_path(usage, "prompt_tokens_details", "cached_tokens")
                ),
                reasoning_output_tokens=_token_count(
                    _read_path(usage, "completion_tokens_details", "reasoning_tokens")
                ),
            )
            choices = _read_path(response, "choices")
            if isinstance(choices, Sequence) and not isinstance(choices, (str, bytes)):
                tool_calls = []
                tool_call_deltas = []
                fields["finish_reason"] = next(
                    (
                        reason
                        for reason in (
                            _string_value(_read_path(choice, "finish_reason"))
                            for choice in choices
                        )
                        if reason is not None
                    ),
                    None,
                )
                for choice_position, choice in enumerate(choices):
                    choice_index = _token_count(_read_path(choice, "index"))
                    if choice_index is None:
                        choice_index = choice_position
                    calls = _read_path(
                        choice, "delta" if streaming else "message", "tool_calls"
                    )
                    if not isinstance(calls, Sequence) or isinstance(calls, (str, bytes)):
                        continue
                    for call_position, call in enumerate(calls):
                        call_index = _token_count(_read_path(call, "index"))
                        if call_index is None:
                            call_index = call_position
                        function = _read_path(call, "function")
                        call_fields = _tool_call(
                            key=f"openai:chat:{choice_index}:{call_index}",
                            tool_call_id=_read_path(call, "id"),
                            tool_name=_read_path(function, "name"),
                            arguments=(
                                None
                                if streaming
                                else _read_path(function, "arguments")
                            ),
                            arguments_fragment=(
                                _read_path(function, "arguments")
                                if streaming
                                else None
                            ),
                            metadata={
                                "choice_index": choice_index,
                                "tool_index": call_index,
                            },
                        )
                        if call_fields is None:
                            continue
                        if streaming:
                            tool_call_deltas.append(call_fields)
                        else:
                            tool_calls.append(call_fields)
                if tool_calls:
                    fields["tool_calls"] = tool_calls
                if tool_call_deltas:
                    fields["tool_call_deltas"] = tool_call_deltas
        elif operation == "response":
            fields.update(
                input_tokens=_token_count(_read_path(usage, "input_tokens")),
                output_tokens=_token_count(_read_path(usage, "output_tokens")),
                total_tokens=_token_count(_read_path(usage, "total_tokens")),
                cached_input_tokens=_token_count(
                    _read_path(usage, "input_tokens_details", "cached_tokens")
                ),
                reasoning_output_tokens=_token_count(
                    _read_path(usage, "output_tokens_details", "reasoning_tokens")
                ),
            )
            tool_calls = []
            tool_call_deltas = []

            def add_output_item(item: Any, position: int, *, streamed: bool) -> None:
                if _read_path(item, "type") != "function_call":
                    return
                item_id = _string_value(_read_path(item, "id"))
                call_id = _string_value(_read_path(item, "call_id"))
                call_fields = _tool_call(
                    key=f"openai:response:{item_id or call_id or position}",
                    tool_call_id=call_id,
                    tool_name=_read_path(item, "name"),
                    arguments=_read_path(item, "arguments"),
                    metadata={"output_index": position},
                )
                if call_fields is not None:
                    (tool_call_deltas if streamed else tool_calls).append(call_fields)

            output = _read_path(response, "output")
            if isinstance(output, Sequence) and not isinstance(output, (str, bytes)):
                for position, item in enumerate(output):
                    add_output_item(item, position, streamed=streaming)

            item = _read_path(original_response, "item")
            if item is not None:
                add_output_item(item, _token_count(_read_path(original_response, "output_index")) or 0, streamed=True)

            if response_type in {
                "response.function_call_arguments.delta",
                "response.function_call_arguments.done",
            }:
                item_id = _string_value(_read_path(original_response, "item_id"))
                delta_fields = _tool_call(
                    key=f"openai:response:{item_id or 'unknown'}",
                    tool_call_id=None,
                    tool_name=None,
                    arguments=(
                        _read_path(original_response, "arguments")
                        if response_type.endswith(".done")
                        else None
                    ),
                    arguments_fragment=(
                        _read_path(original_response, "delta")
                        if response_type.endswith(".delta")
                        else None
                    ),
                    metadata={
                        "output_index": _token_count(
                            _read_path(original_response, "output_index")
                        )
                    },
                )
                if delta_fields is None:
                    delta_fields = {
                        "key": f"openai:response:{item_id or 'unknown'}",
                        "tool_call_id": None,
                        "tool_name": None,
                        "metadata": {
                            "output_index": _token_count(
                                _read_path(original_response, "output_index")
                            )
                        },
                    }
                    if response_type.endswith(".done"):
                        delta_fields["arguments"] = _read_path(
                            original_response, "arguments"
                        )
                    elif isinstance(
                        _read_path(original_response, "delta"), str
                    ):
                        delta_fields["arguments_fragment"] = _read_path(
                            original_response, "delta"
                        )
                tool_call_deltas.append(delta_fields)
            if tool_calls:
                fields["tool_calls"] = tool_calls
            if tool_call_deltas:
                fields["tool_call_deltas"] = tool_call_deltas
        elif operation == "embedding":
            fields.update(
                input_tokens=_token_count(_read_path(usage, "prompt_tokens")),
                output_tokens=None,
                total_tokens=_token_count(_read_path(usage, "total_tokens")),
            )
        return fields


class _AnthropicResponseAdapter:
    def extract(
        self, response: object, operation: str, streaming: bool = False
    ) -> dict[str, Any]:
        original_response = response
        message = _read_path(response, "message")
        if message is not None:
            response = message
        usage = _read_path(response, "usage")
        if usage is None:
            usage = _read_path(message, "usage")
        if usage is None:
            usage = _read_path(response, "usage")

        input_count = _token_count(_read_path(usage, "input_tokens"))
        cache_creation_count = _token_count(
            _read_path(usage, "cache_creation_input_tokens")
        )
        cached_count = _token_count(_read_path(usage, "cache_read_input_tokens"))
        output_count = _token_count(_read_path(usage, "output_tokens"))
        metadata: dict[str, Any] = {}
        if cache_creation_count is not None:
            metadata["anthropic.cache_creation_input_tokens"] = cache_creation_count

        fields = {
            "model": _string_value(_read_path(response, "model")),
            "provider_request_id": _string_value(_read_path(response, "id")),
            "anthropic_input_tokens": input_count,
            "anthropic_cache_creation_input_tokens": cache_creation_count,
            "anthropic_cache_read_input_tokens": cached_count,
            "output_tokens": output_count,
            "total_tokens": _token_count(_read_path(usage, "total_tokens")),
            "finish_reason": _string_value(
                _read_path(response, "stop_reason")
                or _read_path(response, "delta", "stop_reason")
            ),
            "metadata": metadata,
        }
        event_type = _string_value(_read_path(original_response, "type"))
        content = _read_path(response, "content")
        tool_calls = []
        if isinstance(content, Sequence) and not isinstance(content, (str, bytes)):
            for position, block in enumerate(content):
                if _read_path(block, "type") != "tool_use":
                    continue
                call_fields = _tool_call(
                    key=f"anthropic:messages:{position}",
                    tool_call_id=_read_path(block, "id"),
                    tool_name=_read_path(block, "name"),
                    arguments=_read_path(block, "input"),
                    metadata={"content_index": position},
                )
                if call_fields is not None:
                    tool_calls.append(call_fields)

        tool_call_deltas = []
        if event_type:
            block = _read_path(original_response, "content_block")
            block_index = _token_count(_read_path(original_response, "index"))
            if _read_path(block, "type") == "tool_use":
                call_fields = _tool_call(
                    key=f"anthropic:messages:{block_index or 0}",
                    tool_call_id=_read_path(block, "id"),
                    tool_name=_read_path(block, "name"),
                    arguments=_read_path(block, "input"),
                    metadata={"content_index": block_index or 0},
                )
                if call_fields is not None:
                    tool_call_deltas.append(call_fields)

            delta = _read_path(original_response, "delta")
            if (
                _read_path(delta, "type") == "input_json_delta"
                and block_index is not None
            ):
                partial_json = _read_path(delta, "partial_json")
                if isinstance(partial_json, str):
                    tool_call_deltas.append(
                        {
                            "key": f"anthropic:messages:{block_index}",
                            "tool_call_id": None,
                            "tool_name": None,
                            "arguments_fragment": partial_json,
                            "metadata": {"content_index": block_index},
                        }
                    )

        if tool_calls:
            fields["tool_calls"] = tool_calls
        if tool_call_deltas:
            fields["tool_call_deltas"] = tool_call_deltas
        return fields


_RESPONSE_ADAPTERS: dict[str, LLMEventAdapter] = {
    "openai": _OpenAIResponseAdapter(),
    "anthropic": _AnthropicResponseAdapter(),
}


class LLMAsyncContextManager:
    def __init__(
        self,
        provider: str | None = None,
        model: str | None = None,
        operation: str | None = None,
        *,
        capture_exceptions: bool = False,
        streaming: bool = False,
    ) -> None:
        self._provider_override = self._normalize_provider(provider)
        self._model_override = model
        self._operation_override = operation
        self.capture_exceptions = capture_exceptions
        self.streaming = streaming
        self._started_at: float | None = None
        self._anthropic_input_components: dict[str, int | None] = {
            "input_tokens": None,
            "cache_creation_input_tokens": None,
            "cache_read_input_tokens": None,
        }
        self._tool_events: dict[str, ToolEvent] = {}
        self._stream_tool_calls: dict[str, dict[str, Any]] = {}
        self._tool_call_sequence = 0
        event_type = LLMStreamingEvent if streaming else LLMEvent
        self.event: LLMEvent = event_type(
            provider=self._provider_override or Provider.UNKNOWN.value,
            model=model or "",
            operation=operation or "",
        )

    @staticmethod
    def _normalize_provider(provider: str | Provider | None) -> str | None:
        if provider is None:
            return None
        return provider.value if isinstance(provider, Provider) else provider

    def record_usage(self, response: LLMResponseType) -> bool:
        """Extract and merge usage from a supported provider response."""
        try:
            return self._record_usage(response)
        except Exception as exc:
            logger.warning(
                "Could not extract LLM usage from the response (%s); preserving the call.",
                type(exc).__name__,
            )
            return False

    def _record_usage(self, response: LLMResponseType) -> bool:
        response_kind = identify_response(response)
        if response_kind is None:
            return False

        adapter = _RESPONSE_ADAPTERS[response_kind.provider]
        fields = adapter.extract(
            response, response_kind.operation, response_kind.streaming
        )
        self._record_tool_calls(
            fields,
            provider=response_kind.provider,
            streaming=response_kind.streaming,
        )

        if self._provider_override is None:
            self.event.provider = response_kind.provider
        if self._operation_override is None:
            self.event.operation = response_kind.operation
        if self._model_override is None and fields.get("model") is not None:
            self.event.model = fields["model"]

        if response_kind.provider == "anthropic":
            for component_name in self._anthropic_input_components:
                value = fields.get(f"anthropic_{component_name}")
                if value is not None:
                    self._anthropic_input_components[component_name] = value
            known_components = [
                value
                for value in self._anthropic_input_components.values()
                if value is not None
            ]
            if known_components:
                self.event.input_tokens = sum(known_components)
            cached_tokens = self._anthropic_input_components[
                "cache_read_input_tokens"
            ]
            if cached_tokens is not None:
                self.event.cached_input_tokens = cached_tokens

        fields_to_apply = [
            "output_tokens",
            "total_tokens",
            "reasoning_output_tokens",
            "finish_reason",
            "provider_request_id",
        ]
        if response_kind.provider != "anthropic":
            fields_to_apply.extend(("input_tokens", "cached_input_tokens"))
        for field_name in fields_to_apply:
            field_value = fields.get(field_name)
            if field_value is not None:
                setattr(self.event, field_name, field_value)

        metadata = _safe_metadata(self.event.metadata)
        metadata.update(_safe_metadata(fields.get("metadata")))
        cache_creation_tokens = self._anthropic_input_components[
            "cache_creation_input_tokens"
        ]
        if response_kind.provider == "anthropic" and cache_creation_tokens is not None:
            metadata["anthropic.cache_creation_input_tokens"] = cache_creation_tokens
        self.event.metadata = metadata
        self._reconcile_total_tokens()
        return True

    def _record_tool_calls(
        self,
        fields: dict[str, Any],
        *,
        provider: str,
        streaming: bool,
    ) -> None:
        calls = fields.get("tool_calls", ())
        deltas = fields.get("tool_call_deltas", ())
        request_id = (
            self.event.id
            if streaming
            else _string_value(fields.get("provider_request_id")) or self.event.id
        )
        if streaming:
            for call in (*calls, *deltas):
                self._accumulate_stream_tool_call(
                    {
                        **call,
                        "key": f"{request_id}:{call.get('key', '')}",
                    }
                )
            return

        for call in calls:
            self._add_tool_event(
                {**call, "key": f"{request_id}:{call.get('key', '')}"},
                provider,
            )

    def _add_tool_event(self, call: dict[str, Any], provider: str) -> None:
        tool_name = _string_value(call.get("tool_name"))
        if tool_name is None:
            logger.warning("Skipping provider tool call without a tool name.")
            return

        self._tool_call_sequence += 1
        key = _string_value(call.get("key")) or f"tool:{self._tool_call_sequence}"
        arguments, argument_error = _tool_arguments(call.get("arguments"))
        metadata = {
            "provider": provider,
            "phase": "requested",
            **(call.get("metadata") or {}),
        }
        if argument_error is not None:
            metadata["arguments_status"] = argument_error

        self._tool_events[key] = ToolEvent(
            llm_call_id=self.event.id,
            tool_name=tool_name,
            tool_call_id=_string_value(call.get("tool_call_id")),
            arguments=arguments,
            status=Status.UNKNOWN,
            metadata=_safe_metadata(metadata),
        )

    def _accumulate_stream_tool_call(self, call: dict[str, Any]) -> None:
        key = _string_value(call.get("key"))
        if key is None:
            self._tool_call_sequence += 1
            key = f"tool:{self._tool_call_sequence}"

        accumulated = self._stream_tool_calls.setdefault(
            key,
            {
                "key": key,
                "tool_call_id": None,
                "tool_name": None,
                "arguments": None,
                "argument_fragments": [],
                "metadata": {},
            },
        )
        for field_name in ("tool_call_id", "tool_name"):
            field_value = _string_value(call.get(field_name))
            if field_value is not None:
                accumulated[field_name] = field_value

        arguments = call.get("arguments")
        if arguments is not None:
            accumulated["arguments"] = arguments
            if arguments not in ("", {}):
                accumulated["argument_fragments"] = []

        fragment = call.get("arguments_fragment")
        if isinstance(fragment, str):
            accumulated["argument_fragments"].append(fragment)

        accumulated["metadata"].update(call.get("metadata") or {})

    def _finish_stream_tool_calls(self) -> None:
        for call in self._stream_tool_calls.values():
            fragments = call["argument_fragments"]
            if fragments:
                call["arguments"] = "".join(fragments)
            self._add_tool_event(call, self.event.provider)
        self._stream_tool_calls.clear()

    def record_stream_chunk(self, chunk: LLMResponseType) -> bool:
        return self.record_usage(chunk)

    def record_call(self, response: LLMResponseType) -> bool:
        return self.record_usage(response)

    def set_status(self, status: Status | str) -> None:
        self.event.status = status if isinstance(status, Status) else Status(status)

    def register_error(self) -> None:
        self.event.status = Status.ERROR

    def _reconcile_total_tokens(self) -> None:
        input_tokens = self.event.input_tokens
        output_tokens = self.event.output_tokens
        if input_tokens is None or output_tokens is None:
            return
        calculated_total = input_tokens + output_tokens
        if self.event.total_tokens is None:
            self.event.total_tokens = calculated_total
        elif self.event.total_tokens != calculated_total:
            metadata = _safe_metadata(self.event.metadata)
            metadata["provider_reported_total_tokens"] = self.event.total_tokens
            metadata["calculated_total_tokens"] = calculated_total
            self.event.metadata = metadata
            self.event.total_tokens = calculated_total

    def _finish(self, failed: bool) -> bool:
        if self._started_at is not None:
            self.event.latency_seconds = max(0.0, time.perf_counter() - self._started_at)
        if failed:
            self.event.status = Status.FAILURE
        elif self.event.status == Status.UNKNOWN:
            self.event.status = Status.SUCCESS
        if self.streaming:
            self._finish_stream_tool_calls()
        self._reconcile_total_tokens()
        try:
            self.event = type(self.event).model_validate(self.event.model_dump())
        except Exception as exc:
            logger.warning(
                "Could not validate the LLM event (%s); skipping LLM event dispatch.",
                type(exc).__name__,
            )
            return False
        return True

    def _events_to_dispatch(self, llm_valid: bool) -> list[BaseSignal]:
        events: list[BaseSignal] = []
        if llm_valid and _is_signal_tracking_enabled(self.event.event_type):
            events.append(self.event)
        if _is_signal_tracking_enabled(SignalType.TOOL_CALL):
            events.extend(self._tool_events.values())
        return events

    async def _dispatch_async(self, llm_valid: bool) -> None:
        events = self._events_to_dispatch(llm_valid)
        if not events:
            return
        try:
            await registry.dispatch(events=events)
        except Exception as exc:
            logger.error(
                "Could not dispatch LLM and tool events (%s); leaving the provider outcome unchanged.",
                type(exc).__name__,
            )

    async def __aenter__(self) -> "LLMAsyncContextManager":
        if self._started_at is None:
            self._started_at = time.perf_counter()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> bool:
        valid = self._finish(failed=exc_type is not None)
        await self._dispatch_async(valid)
        return bool(
            self.capture_exceptions
            and exc_type is not None
            and issubclass(exc_type, Exception)
        )


class LLMSyncContextManager:
    def __init__(
        self,
        provider: str | None = None,
        model: str | None = None,
        operation: str | None = None,
        *,
        capture_exceptions: bool = False,
    ) -> None:
        self._context = LLMAsyncContextManager(
            provider=provider,
            model=model,
            operation=operation,
            capture_exceptions=capture_exceptions,
        )
        self.event = self._context.event

    def record_usage(self, response: LLMResponseType) -> bool:
        result = self._context.record_usage(response)
        self.event = self._context.event
        return result

    def record_call(self, response: LLMResponseType) -> bool:
        return self.record_usage(response)

    def set_status(self, status: Status | str) -> None:
        self._context.set_status(status)

    def register_error(self) -> None:
        self._context.register_error()

    def __enter__(self) -> "LLMSyncContextManager":
        if self._context._started_at is None:
            self._context._started_at = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        valid = self._context._finish(failed=exc_type is not None)
        self.event = self._context.event
        events = self._context._events_to_dispatch(valid)
        if events:
            try:
                registry.sync_dispatch(events=events)
            except Exception as dispatch_error:
                logger.error(
                    "Could not dispatch LLM and tool events (%s); leaving the provider outcome unchanged.",
                    type(dispatch_error).__name__,
                )
        return bool(
            self._context.capture_exceptions
            and exc_type is not None
            and issubclass(exc_type, Exception)
        )

class ObservabilityAPI:
    """Public entry point for emitting structured observability signals."""

    def __new__(cls):
        if not hasattr(cls, "instance"):
            cls.instance = super(ObservabilityAPI, cls).__new__(cls)
        return cls.instance

    async def emit_event(self, event: BaseSignal) -> None:
        """
        Default method to emit a custom event created by the user. Needs to inherit from BaseSignal and have a SignalType defined.
        """

        if not _is_signal_tracking_enabled(event.event_type):
            logger.error(
                """Events are not being tracked by aimonitor due to environment configuration. 
                Check env vars or .yaml/.json config file"""
            )
            return None
        await registry.dispatch(events=[event])
        logger.info(f"Event with id: '{event.id}' dispatched")

    async def emit_tool_execution_event(
        self,
        tool_name: str,
        args: dict | None = None,
        result: Any = None,
        status: str | Status = Status.SUCCESS,
        error: str = "",
        delta: float = 0.0,
        timestamp: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        version: str = "",
        trace_id: str | None = None,
    ) -> MCPToolsCallEvent | None:
        if not _is_signal_tracking_enabled(SignalType.MCP):
            logger.error(
                """Events are not being tracked by aimonitor due to environment configuration. 
                Check env vars or .yaml/.json config file"""
            )
            return None
        event = MCPToolsCallEvent(
            tool_name=tool_name,
            args=args or {},
            result=result,
            status=status if isinstance(status, Status) else Status(status),
            error=error,
            delta=delta,
            timestamp=timestamp or datetime.now(timezone.utc),
            metadata=metadata or {},
            event_type=SignalType.MCP,
            version=version,
            trace_id=trace_id or str(uuid4()),
        )
        self.register_error(event, error) if error and status == Status.ERROR else None
        await registry.dispatch(events=[event])
        logger.info(f"Tool execution event with id: '{event.id}' dispatched")
        return event

    async def log(
        self,
        message: str,
        environment: Optional[_VALID_ENV_CODE | str] = None,
        metadata: dict[str, Any] | None = None,
        level: LogStatus = LogStatus.INFO,
        source: str = "",
        version: str = "",
    ) -> LogEvent | None:
        if not _is_signal_tracking_enabled(SignalType.LOG):
            logger.error(
                """Logs are not being tracked by aimonitor due to environment configuration. 
                Check env vars or .yaml/.json config file"""
            )
            return None
        event = LogEvent(
            message = message,
            metadata = metadata or {},
            level = level,
            source = source,
            version = version,
            environment = environment
        )
        await registry.dispatch(events=[event])
        logger.info(f"Log event with id: '{event.id}' dispatched")
        return event

    async def record_metric(
        self,
        name: str,
        value: float | int,
        metric_type: MetricType | str,  
        environment: Optional[_VALID_ENV_CODE | str] = None,
        labels: dict[str, str] | None = None,
        metadata: dict[str, Any] | None = None,
        version: str = "",
        unit: str = "",
    ) -> MetricEvent | None:
        if not _is_signal_tracking_enabled(SignalType.METRIC):
            logger.error(
                """Metrics are not being tracked by aimonitor due to environment configuration. 
                Check env vars or .yaml/.json config file"""
            )
            return None
        if isinstance(metric_type, str):
            metric_type = MetricType(metric_type)
        event = MetricEvent(
            name=name,
            value=value,
            metric_type=metric_type,
            labels=labels or {},
            metadata=metadata or {},
            version=version,
            environment=environment,
            unit=unit,
        )
        await registry.dispatch(events=[event])
        logger.info(f"Metric event with id '{event.id}' dispatched")
        return event

    @asynccontextmanager
    async def aspan(
        self,
        operation_name: str,
        metadata: dict[str, Any] | None = None,
        capture_exceptions: bool = False,
    ) -> AsyncGenerator[SpanEvent | None, None]:
        """Asynchronous context manager for creating a span event."""

        if not _is_signal_tracking_enabled(SignalType.SPAN):
            logger.error(
                """Spans are not being tracked by aimonitor due to environment configuration. 
                Check env vars or .yaml/.json config file"""
            )
            yield
            return
        
        trace = _trace_context.get()
        root_span_event = trace.start_span(operation_name=operation_name, metadata=metadata)

        token = _trace_context.set(trace)
        start_time = datetime.now(timezone.utc)
        try:
            yield root_span_event
        except Exception as e:
            logger.error(f"Exception occurred during span '{operation_name}': {e}")
            end_time = datetime.now(timezone.utc)
            delta = (end_time - start_time).total_seconds()
            root_span_event.delta = delta
            root_span_event.status = Status.FAILURE
            if not capture_exceptions:
                raise e
        finally:
            end_time = datetime.now(timezone.utc)
            delta = (end_time - start_time).total_seconds()
            root_span_event.delta = delta
            if root_span_event.status not in {Status.FAILURE, Status.ERROR}:
                root_span_event.status = Status.SUCCESS

            if _is_signal_tracking_enabled(SignalType.SPAN):
                await registry.dispatch(events=[root_span_event])
                logger.info(f"Span event with id '{root_span_event.id}' dispatched")
            _trace_context.reset(token)

    @contextmanager
    def span(
        self,
        operation_name: str,
        metadata: dict[str, Any] | None = None,
        capture_exceptions: bool = False,
    ) -> Generator[SpanEvent | None]:
        """Synchronous context manager for creating a span event."""
        if not _is_signal_tracking_enabled(SignalType.SPAN):
            logger.error(
                """Spans are not being tracked by aimonitor due to environment configuration. 
                Check env vars or .yaml/.json config file"""
            )
            yield
            return
        
        trace = _trace_context.get()
        root_span_event = trace.start_span(operation_name=operation_name, metadata=metadata)

        token = _trace_context.set(trace)
        start_time = datetime.now(timezone.utc)
        try:
            yield root_span_event
        except Exception as e:
            logger.error(f"Exception occurred during span '{operation_name}': {e}")
            end_time = datetime.now(timezone.utc)
            delta = (end_time - start_time).total_seconds()
            root_span_event.delta = delta
            root_span_event.status = Status.FAILURE
            if not capture_exceptions:
                raise e
        finally:
            end_time = datetime.now(timezone.utc)
            delta = (end_time - start_time).total_seconds()
            root_span_event.delta = delta
            if root_span_event.status not in {Status.FAILURE, Status.ERROR}:
                root_span_event.status = Status.SUCCESS

            if _is_signal_tracking_enabled(SignalType.SPAN):
                registry.sync_dispatch(events=[root_span_event])
                logger.info(f"Span event with id '{root_span_event.id}' dispatched")
            _trace_context.reset(token)

    
    def get_current_trace(self) -> Trace:
        """Returns the current trace object from the context variable."""
        return _trace_context.get()
    
    def get_current_span(self) -> SpanEvent | None:
        """Returns the current active span event from the trace, if any."""
        trace = _trace_context.get()
        return trace.current_span() if trace else None
    
    def start_span(
        self,
        operation_name: str,
        metadata: dict[str, Any] | None = None,
    ) -> SpanEvent:
        """Starts a new span event and returns it. Use this when you want to manage the span manually."""
        trace = _trace_context.get()
        if not trace:
            trace = Trace(func_name=operation_name, metadata=metadata or {})
            _trace_context.set(trace)
        return trace.start_span(operation_name=operation_name, metadata=metadata)
    
    def end_span(self, span_id: str) -> None:
        """Ends the specified span event."""
        trace = _trace_context.get()
        if trace:
            trace.end_span(span_id=span_id)

    def get_parent_span(self) -> SpanEvent | None:
        """Returns the parent span of the current active span, if any."""
        trace = _trace_context.get()
        current_span = trace.current_span() if trace else None
        if current_span and current_span.parent_id:
            return trace.spans.get(current_span.parent_id)
        return None
    
    def register_error(self, event: MCPToolsCallEvent, msg: str) -> MCPToolsCallEvent:
        """
        When tool execution does not fail, but returns an 'error' or unwanted result, we can register it as an error in the span event.
        This method is meant to be used inside a decorator that tracks tool. an event must be parsed to this method, along with the error message. The method will then register the error in the current span event, if any.
        """
        logger.error(f"Error found in tool execution: {msg}. Event ID: {event.id}", exc_info=True)
        event.status = Status.ERROR
        event.error = msg
        trace = self.get_current_trace() 
        current_span = trace.current_span() if trace else None
        if current_span:
            current_span.status = Status.ERROR
            current_span.error = msg
        return event

    # LLM consumption

    async def record_llm_call(
        self,
        *,
        provider: str,
        model: str,
        operation: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None = None,
        status: Status | str = Status.SUCCESS,
        latency_seconds: float = 0.0,
        cached_input_tokens: int | None = None,
        reasoning_output_tokens: int | None = None,
        finish_reason: str | None = None,
        provider_request_id: str | None = None,
        cost_usd: float | None = None,
        credential_hint: str | None = None,
        resource_hint: str | None = None,
        metadata: dict[str, Any] | None = None,
        environment: Optional[_VALID_ENV_CODE | str] = None,
        version: str = "",
    ) -> LLMEvent | None:
        """Create and dispatch a normalized non-streaming LLM event."""
        if not _is_signal_tracking_enabled(SignalType.LLM_CALL):
            logger.error(
                "LLM calls are not being tracked due to environment configuration."
            )
            return None

        event = LLMEvent(
            provider=provider,
            model=model,
            operation=operation,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            status=status,
            latency_seconds=latency_seconds,
            cached_input_tokens=cached_input_tokens,
            reasoning_output_tokens=reasoning_output_tokens,
            finish_reason=finish_reason,
            provider_request_id=provider_request_id,
            cost_usd=cost_usd,
            credential_hint=credential_hint,
            resource_hint=resource_hint,
            metadata=_safe_metadata(metadata),
            environment=environment,
            version=version,
        )
        try:
            await registry.dispatch(events=[event])
        except Exception as exc:
            logger.error(
                "Could not dispatch the LLM event (%s); recording remains available to the caller.",
                type(exc).__name__,
            )
        return event

    def allm_call(
        self,
        provider: str | None = None,
        model: str | None = None,
        operation: str | None = None,
        *,
        capture_exceptions: bool = False,
    ) -> LLMAsyncContextManager:
        """Measure an asynchronous non-streaming LLM call."""
        return LLMAsyncContextManager(
            provider=provider,
            model=model,
            operation=operation,
            capture_exceptions=capture_exceptions,
        )

    def allm_stream(
        self,
        provider: str | None = None,
        model: str | None = None,
        operation: str | None = None,
        *,
        capture_exceptions: bool = False,
    ) -> LLMAsyncContextManager:
        """Measure an asynchronous streaming LLM call."""
        return LLMAsyncContextManager(
            provider=provider,
            model=model,
            operation=operation,
            capture_exceptions=capture_exceptions,
            streaming=True,
        )

    def llm_call(
        self,
        provider: str | None = None,
        model: str | None = None,
        operation: str | None = None,
        *,
        capture_exceptions: bool = False,
    ) -> LLMSyncContextManager:
        """Measure a synchronous non-streaming LLM call."""
        return LLMSyncContextManager(
            provider=provider,
            model=model,
            operation=operation,
            capture_exceptions=capture_exceptions,
        )


            


        


monitor = ObservabilityAPI()