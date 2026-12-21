from types import SimpleNamespace
import json

import pytest
from pydantic import ValidationError

import aimonitor.core.types as sdk_types
import aimonitor.sdk.native.observability as observability
from aimonitor.configs.config import get_settings
from aimonitor.core.event import (
    LLMEvent,
    LLMStreamingEvent,
    SignalType,
    Status,
    ToolEvent,
)
from aimonitor.core.types import ProviderTypes
from aimonitor.sdk.native.observability import monitor

pytestmark = pytest.mark.llm


@pytest.fixture(autouse=True)
def enable_llm_tracking():
    settings = get_settings()
    settings.tracking.track_tokens = True
    settings.tracking.track_tool_calls = True


class SpyRegistry:
    def __init__(self):
        self.async_events = []
        self.sync_events = []

    async def dispatch(self, events):
        self.async_events.extend(events if isinstance(events, list) else [events])

    def sync_dispatch(self, events):
        self.sync_events.extend(events if isinstance(events, list) else [events])


def _install_openai_types(monkeypatch, response_type, *, streaming=False):
    monkeypatch.setattr(
        sdk_types,
        "OPENAI",
        ProviderTypes(
            provider="openai",
            installed=True,
            responses={} if streaming else {"chat_completion": (response_type,)},
            streaming_responses={"chat_completion": (response_type,)} if streaming else {},
        ),
    )


def _install_anthropic_types(monkeypatch, response_type, *, streaming=False):
    monkeypatch.setattr(
        sdk_types,
        "ANTHROPIC",
        ProviderTypes(
            provider="anthropic",
            installed=True,
            responses={} if streaming else {"messages": (response_type,)},
            streaming_responses={"messages": (response_type,)} if streaming else {},
        ),
    )


def test_llm_events_validate_usage_and_have_signal_specific_ids():
    event = LLMEvent(
        provider="custom-provider",
        input_tokens=12,
        output_tokens=5,
    )
    streaming_event = LLMStreamingEvent()

    assert event.total_tokens == 17
    assert event.provider == "custom-provider"
    assert event.id.startswith(f"{SignalType.LLM_CALL.value}-")
    assert not hasattr(event, "trace_id")
    assert streaming_event.event_type == SignalType.LLM_STREAMING_CALL
    assert streaming_event.id.startswith(f"{SignalType.LLM_STREAMING_CALL.value}-")
    assert streaming_event.trace_id

    with pytest.raises(ValidationError):
        LLMEvent(input_tokens=-1)
    with pytest.raises(ValidationError):
        LLMEvent(input_tokens=12, output_tokens=5, total_tokens=18)


def test_tool_event_redacts_sensitive_arguments_during_creation_and_serialization():
    event = ToolEvent(
        llm_call_id="llm-call",
        tool_name="lookup",
        arguments={
            "api_key": "initial-secret",
            "nested": [{"password": "nested-secret"}],
        },
        metadata={"access_token": "metadata-secret"},
    )

    assert event.arguments == {
        "api_key": "********",
        "nested": [{"password": "********"}],
    }
    assert event.metadata == {"access_token": "********"}

    assert event.arguments is not None
    event.arguments["token"] = "mutated-secret"
    assert event.model_dump()["arguments"]["token"] == "********"
    serialized = json.loads(event.model_dump_json())
    assert serialized["arguments"]["token"] == "********"


def test_installed_openai_response_classes_are_detected_without_type_alias_checks():
    pytest.importorskip("openai", reason="Install the openai extra")
    from openai.types.chat import ChatCompletion
    from openai.types.create_embedding_response import CreateEmbeddingResponse
    from openai.types.responses import Response

    assert sdk_types.OPENAI.streaming_responses["response"]
    assert all(
        isinstance(response_type, type)
        for response_type in sdk_types.OPENAI.streaming_responses["response"]
    )

    chat_response = ChatCompletion.model_construct(
        id="chat-request",
        model="gpt-4.1",
        usage=SimpleNamespace(prompt_tokens=3, completion_tokens=2, total_tokens=5),
        choices=[],
    )
    response_api_result = Response.model_construct(
        id="response-request",
        model="gpt-4.1",
        usage=SimpleNamespace(input_tokens=4, output_tokens=2, total_tokens=6),
    )
    embedding_result = CreateEmbeddingResponse.model_construct(
        model="text-embedding-3-small",
        usage=SimpleNamespace(prompt_tokens=7, total_tokens=7),
    )
    chat_call = observability.LLMAsyncContextManager()
    response_call = observability.LLMAsyncContextManager()
    embedding_call = observability.LLMAsyncContextManager()

    assert chat_call.record_usage(chat_response)
    assert response_call.record_usage(response_api_result)
    assert embedding_call.record_usage(embedding_result)
    assert chat_call.event.operation == "chat_completion"
    assert response_call.event.operation == "response"
    assert embedding_call.event.operation == "embedding"


def test_installed_anthropic_response_classes_are_detected_without_type_alias_checks():
    pytest.importorskip("anthropic", reason="Install the anthropic extra")
    from anthropic.types import Message

    anthropic_message = Message.model_construct(
        id="message-request",
        model="claude-sonnet",
        stop_reason="end_turn",
        usage=SimpleNamespace(input_tokens=3, output_tokens=2),
    )
    anthropic_call = observability.LLMAsyncContextManager()
    assert anthropic_call.record_usage(anthropic_message)
    assert anthropic_call.event.provider == "anthropic"
    assert anthropic_call.event.total_tokens == 5


@pytest.mark.asyncio
async def test_direct_llm_recording_dispatches_redacted_event(monkeypatch):
    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)

    event = await monitor.record_llm_call(
        provider="openai",
        model="gpt-4.1",
        operation="response",
        input_tokens=120,
        output_tokens=45,
        metadata={"password": "do-not-export", "tools": [{"api_key": "secret"}]},
    )

    assert event is not None
    assert event.total_tokens == 165
    assert event.metadata == {
        "password": "********",
        "tools": [{"api_key": "********"}],
    }
    assert spy.async_events == [event]


@pytest.mark.asyncio
async def test_direct_llm_recording_respects_tracking_setting(monkeypatch):
    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    get_settings().tracking.track_tokens = False

    event = await monitor.record_llm_call(
        provider="openai",
        model="gpt-4.1",
        operation="response",
        input_tokens=1,
        output_tokens=1,
    )

    assert event is None
    assert spy.async_events == []


@pytest.mark.parametrize(
    ("enabled", "tokens", "tools", "expected"),
    [
        (True, False, False, []),
        (True, True, False, [LLMEvent]),
        (True, False, True, [ToolEvent]),
        (True, True, True, [LLMEvent, ToolEvent]),
        (False, True, True, []),
    ],
)
@pytest.mark.parametrize("mode", ["async", "stream", "sync"])
@pytest.mark.asyncio
async def test_context_tracking_flags_are_independent(
    monkeypatch, enabled, tokens, tools, expected, mode
):
    class FakeResponse:
        model = "test"
        id = "request"
        usage = None
        choices = [
            SimpleNamespace(
                index=0,
                finish_reason="tool_calls",
                message=SimpleNamespace(
                    tool_calls=[
                        SimpleNamespace(
                            id="call-1",
                            function=SimpleNamespace(name="lookup", arguments="{}"),
                        )
                    ]
                ),
            )
        ]

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    _install_openai_types(monkeypatch, FakeResponse)
    tracking = get_settings().tracking
    tracking.enabled = enabled
    tracking.track_tokens = tokens
    tracking.track_tool_calls = tools
    tracking.track_mcptools = False

    if mode == "sync":
        with monitor.llm_call() as call:
            assert call.record_usage(FakeResponse())
        events = spy.sync_events
    else:
        context = monitor.allm_stream() if mode == "stream" else monitor.allm_call()
        async with context as call:
            assert call.record_usage(FakeResponse())
        events = spy.async_events

    expected_types = [
        LLMStreamingEvent if mode == "stream" and event_type is LLMEvent else event_type
        for event_type in expected
    ]
    assert [type(event) for event in events] == expected_types
    if tools and enabled:
        assert events[-1].llm_call_id == call.event.id


@pytest.mark.asyncio
async def test_direct_and_generic_llm_events_respect_master_and_signal_flags(monkeypatch):
    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    tracking = get_settings().tracking
    tracking.track_mcptools = False

    await monitor.emit_event(LLMEvent())
    await monitor.emit_event(ToolEvent(llm_call_id="call", tool_name="lookup"))
    assert [type(event) for event in spy.async_events] == [LLMEvent, ToolEvent]

    spy.async_events.clear()
    tracking.track_tokens = False
    tracking.track_tool_calls = False
    await monitor.emit_event(LLMEvent())
    await monitor.emit_event(ToolEvent(llm_call_id="call", tool_name="lookup"))
    assert spy.async_events == []

    tracking.track_tokens = True
    tracking.track_tool_calls = True
    tracking.enabled = False
    assert await monitor.record_llm_call(
        provider="test", model="test", operation="test", input_tokens=1, output_tokens=1
    ) is None
    await monitor.emit_event(LLMEvent())
    await monitor.emit_event(ToolEvent(llm_call_id="call", tool_name="lookup"))
    assert spy.async_events == []


@pytest.mark.asyncio
async def test_invalid_llm_event_does_not_discard_enabled_tool_event(monkeypatch):
    class FakeResponse:
        model = "test"
        id = "request"
        usage = None
        choices = [
            SimpleNamespace(
                index=0,
                message=SimpleNamespace(
                    tool_calls=[
                        SimpleNamespace(
                            id="call-1",
                            function=SimpleNamespace(name="lookup", arguments="{}"),
                        )
                    ]
                ),
            )
        ]

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    _install_openai_types(monkeypatch, FakeResponse)
    async with monitor.allm_call() as call:
        assert call.record_usage(FakeResponse())
        call.event.input_tokens = -1

    assert len(spy.async_events) == 1
    assert isinstance(spy.async_events[0], ToolEvent)
    assert spy.async_events[0].llm_call_id == call.event.id


@pytest.mark.asyncio
async def test_async_context_extracts_usage_and_dispatches_once(monkeypatch):
    class FakeChatCompletion:
        model = "gpt-4.1"
        id = "request-123"
        usage = SimpleNamespace(
            prompt_tokens=4,
            completion_tokens=3,
            total_tokens=7,
            prompt_tokens_details=SimpleNamespace(cached_tokens=1),
            completion_tokens_details=SimpleNamespace(reasoning_tokens=2),
        )
        choices = [SimpleNamespace(finish_reason="stop")]

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    _install_openai_types(monkeypatch, FakeChatCompletion)

    async with monitor.allm_call() as call:
        assert call.record_usage(FakeChatCompletion())

    assert len(spy.async_events) == 1
    event = spy.async_events[0]
    assert isinstance(event, LLMEvent)
    assert not isinstance(event, LLMStreamingEvent)
    assert event.provider == "openai"
    assert event.operation == "chat_completion"
    assert event.model == "gpt-4.1"
    assert event.input_tokens == 4
    assert event.output_tokens == 3
    assert event.total_tokens == 7
    assert event.cached_input_tokens == 1
    assert event.reasoning_output_tokens == 2
    assert event.finish_reason == "stop"
    assert event.provider_request_id == "request-123"
    assert event.status == Status.SUCCESS
    assert event.latency_seconds >= 0


@pytest.mark.asyncio
async def test_responses_api_usage_paths_are_normalized(monkeypatch):
    class FakeResponse:
        model = "gpt-4.1"
        id = "response-123"
        usage = SimpleNamespace(
            input_tokens=10,
            output_tokens=6,
            total_tokens=16,
            input_tokens_details=SimpleNamespace(cached_tokens=4),
            output_tokens_details=SimpleNamespace(reasoning_tokens=2),
        )

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    core_registry = ProviderTypes(
        provider="openai",
        installed=True,
        responses={"response": (FakeResponse,)},
    )
    monkeypatch.setattr(sdk_types, "OPENAI", core_registry)

    async with monitor.allm_call() as call:
        assert call.record_usage(FakeResponse())

    event = spy.async_events[0]
    assert event.operation == "response"
    assert (event.input_tokens, event.output_tokens, event.total_tokens) == (10, 6, 16)
    assert event.cached_input_tokens == 4
    assert event.reasoning_output_tokens == 2
    assert event.provider_request_id == "response-123"


@pytest.mark.asyncio
async def test_chat_completion_emits_redacted_tool_events(monkeypatch):
    class FakeChatCompletion:
        model = "gpt-4.1"
        id = "tool-request"
        usage = None
        choices = [
            SimpleNamespace(
                index=0,
                finish_reason="tool_calls",
                message=SimpleNamespace(
                    tool_calls=[
                        SimpleNamespace(
                            id="call-1",
                            function=SimpleNamespace(
                                name="get_weather",
                                arguments='{"city":"Paris","api_key":"secret"}',
                            ),
                        ),
                        SimpleNamespace(
                            id="call-2",
                            function=SimpleNamespace(
                                name="get_time",
                                arguments='{"city":"Rome"}',
                            ),
                        ),
                    ]
                ),
            )
        ]

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    _install_openai_types(monkeypatch, FakeChatCompletion)

    async with monitor.allm_call() as call:
        assert call.record_usage(FakeChatCompletion())

    llm_event, first_tool, second_tool = spy.async_events
    assert isinstance(llm_event, LLMEvent)
    assert isinstance(first_tool, ToolEvent)
    assert isinstance(second_tool, ToolEvent)
    assert first_tool.llm_call_id == llm_event.id
    assert first_tool.tool_call_id == "call-1"
    assert first_tool.tool_name == "get_weather"
    assert first_tool.arguments == {"city": "Paris", "api_key": "********"}
    assert first_tool.status == Status.UNKNOWN
    assert first_tool.metadata["phase"] == "requested"
    assert second_tool.tool_name == "get_time"


@pytest.mark.asyncio
async def test_responses_api_emits_function_tool_event(monkeypatch):
    class FakeResponse:
        model = "gpt-4.1"
        id = "response-tool-request"
        usage = None
        output = [
            SimpleNamespace(
                type="function_call",
                id="fc-1",
                call_id="call-1",
                name="lookup",
                arguments='{"query":"AIMonitor"}',
            )
        ]

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    monkeypatch.setattr(
        sdk_types,
        "OPENAI",
        ProviderTypes(
            provider="openai",
            installed=True,
            responses={"response": (FakeResponse,)},
        ),
    )

    async with monitor.allm_call() as call:
        assert call.record_usage(FakeResponse())

    llm_event, tool_event = spy.async_events
    assert isinstance(tool_event, ToolEvent)
    assert tool_event.llm_call_id == llm_event.id
    assert tool_event.tool_call_id == "call-1"
    assert tool_event.arguments == {"query": "AIMonitor"}


@pytest.mark.asyncio
async def test_anthropic_message_usage_includes_cache_tokens(monkeypatch):
    class FakeMessage:
        model = "claude-sonnet"
        id = "message-123"
        stop_reason = "end_turn"
        content = [
            SimpleNamespace(
                type="tool_use",
                id="toolu-123",
                name="lookup",
                input={"password": "do-not-export", "query": "AIMonitor"},
            )
        ]
        usage = SimpleNamespace(
            input_tokens=3,
            cache_creation_input_tokens=2,
            cache_read_input_tokens=4,
            output_tokens=5,
        )

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    _install_anthropic_types(monkeypatch, FakeMessage)

    async with monitor.allm_call() as call:
        assert call.record_usage(FakeMessage())

    event = spy.async_events[0]
    assert event.provider == "anthropic"
    assert event.operation == "messages"
    assert event.input_tokens == 9
    assert event.cached_input_tokens == 4
    assert event.output_tokens == 5
    assert event.total_tokens == 14
    assert event.finish_reason == "end_turn"
    assert event.metadata["anthropic.cache_creation_input_tokens"] == 2
    tool_event = spy.async_events[1]
    assert isinstance(tool_event, ToolEvent)
    assert tool_event.tool_call_id == "toolu-123"
    assert tool_event.arguments == {
        "password": "********",
        "query": "AIMonitor",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("track_tokens", [False, True])
async def test_openai_stream_assembles_tool_call_fragments(monkeypatch, track_tokens):
    class FakeChunk:
        model = "gpt-4.1"
        id = "stream-tool-request"
        usage = None

        def __init__(self, tool_call):
            self.choices = [
                SimpleNamespace(
                    index=0,
                    finish_reason=None,
                    delta=SimpleNamespace(tool_calls=[tool_call]),
                )
            ]

    first_chunk = FakeChunk(
        SimpleNamespace(
            index=0,
            id="call-stream",
            function=SimpleNamespace(
                name="get_weather",
                arguments='{"city":"',
            ),
        )
    )
    second_chunk = FakeChunk(
        SimpleNamespace(
            index=0,
            id=None,
            function=SimpleNamespace(name=None, arguments='Paris"}'),
        )
    )
    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    get_settings().tracking.track_tokens = track_tokens
    _install_openai_types(monkeypatch, FakeChunk, streaming=True)

    async with monitor.allm_stream() as call:
        assert call.record_stream_chunk(first_chunk)
        assert call.record_stream_chunk(second_chunk)

    if track_tokens:
        llm_event, tool_event = spy.async_events
        assert isinstance(llm_event, LLMStreamingEvent)
    else:
        (tool_event,) = spy.async_events
        assert tool_event.llm_call_id == call.event.id
    assert isinstance(tool_event, ToolEvent)
    assert tool_event.tool_call_id == "call-stream"
    assert tool_event.tool_name == "get_weather"
    assert tool_event.arguments == {"city": "Paris"}


@pytest.mark.asyncio
async def test_anthropic_stream_emits_tool_event_after_input_is_assembled(monkeypatch):
    class FakeContentBlockStart:
        type = "content_block_start"
        index = 0
        content_block = SimpleNamespace(
            type="tool_use",
            id="toolu-stream",
            name="lookup",
            input={},
        )

    class FakeContentBlockDelta:
        type = "content_block_delta"
        index = 0
        delta = SimpleNamespace(
            type="input_json_delta",
            partial_json='{"token":"secret","query":"weather"}',
        )

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    monkeypatch.setattr(
        sdk_types,
        "ANTHROPIC",
        ProviderTypes(
            provider="anthropic",
            installed=True,
            streaming_responses={
                "messages": (FakeContentBlockStart, FakeContentBlockDelta),
            },
        ),
    )

    async with monitor.allm_stream() as call:
        assert call.record_stream_chunk(FakeContentBlockStart())
        assert call.record_stream_chunk(FakeContentBlockDelta())

    llm_event, tool_event = spy.async_events
    assert isinstance(llm_event, LLMStreamingEvent)
    assert isinstance(tool_event, ToolEvent)
    assert tool_event.tool_call_id == "toolu-stream"
    assert tool_event.arguments == {
        "token": "********",
        "query": "weather",
    }


@pytest.mark.asyncio
async def test_anthropic_stream_merges_cumulative_usage_components(monkeypatch):
    class FakeMessageStart:
        message = SimpleNamespace(
            id="message-stream",
            model="claude-sonnet",
            usage=SimpleNamespace(
                input_tokens=3,
                cache_creation_input_tokens=0,
                cache_read_input_tokens=0,
                output_tokens=0,
            ),
        )

    class FakeMessageDelta:
        delta = SimpleNamespace(stop_reason="end_turn")
        usage = SimpleNamespace(
            cache_creation_input_tokens=2,
            cache_read_input_tokens=4,
            output_tokens=5,
        )

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    monkeypatch.setattr(
        sdk_types,
        "ANTHROPIC",
        ProviderTypes(
            provider="anthropic",
            installed=True,
            streaming_responses={
                "messages": (FakeMessageStart, FakeMessageDelta),
            },
        ),
    )

    async with monitor.allm_stream() as call:
        assert call.record_stream_chunk(FakeMessageStart())
        assert call.record_stream_chunk(FakeMessageDelta())

    event = spy.async_events[0]
    assert isinstance(event, LLMStreamingEvent)
    assert event.input_tokens == 9
    assert event.output_tokens == 5
    assert event.total_tokens == 14
    assert event.cached_input_tokens == 4
    assert event.finish_reason == "end_turn"


@pytest.mark.asyncio
async def test_async_context_dispatches_failure_and_reraises(monkeypatch):
    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)

    with pytest.raises(RuntimeError, match="provider failed"):
        async with monitor.allm_call(provider="openai", model="gpt-4.1"):
            raise RuntimeError("provider failed")

    assert len(spy.async_events) == 1
    assert spy.async_events[0].status == Status.FAILURE
    assert "provider failed" not in str(spy.async_events[0].metadata)


@pytest.mark.asyncio
async def test_async_context_can_capture_exceptions_without_losing_failure_event(monkeypatch):
    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)

    async with monitor.allm_call(capture_exceptions=True):
        raise RuntimeError("captured provider failure")

    assert len(spy.async_events) == 1
    assert spy.async_events[0].status == Status.FAILURE


@pytest.mark.asyncio
async def test_dispatch_failure_does_not_change_provider_outcome(monkeypatch):
    class FailingRegistry:
        async def dispatch(self, events):
            raise RuntimeError("exporter failure")

    monkeypatch.setattr(observability, "registry", FailingRegistry())

    async with monitor.allm_call() as call:
        call.set_status(Status.SUCCESS)

    assert call.event.status == Status.SUCCESS


@pytest.mark.asyncio
async def test_streaming_context_merges_final_usage_into_one_event(monkeypatch):
    class FakeChunk:
        def __init__(self, usage=None):
            self.model = "gpt-4.1"
            self.id = "stream-request"
            self.usage = usage
            self.choices = []

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    _install_openai_types(monkeypatch, FakeChunk, streaming=True)

    async with monitor.allm_stream() as call:
        assert call.record_stream_chunk(FakeChunk())
        assert call.record_stream_chunk(
            FakeChunk(
                SimpleNamespace(
                    prompt_tokens=8,
                    completion_tokens=4,
                    total_tokens=12,
                    prompt_tokens_details=None,
                    completion_tokens_details=None,
                )
            )
        )

    assert len(spy.async_events) == 1
    event = spy.async_events[0]
    assert isinstance(event, LLMStreamingEvent)
    assert event.event_type == SignalType.LLM_STREAMING_CALL
    assert event.trace_id
    assert (event.input_tokens, event.output_tokens, event.total_tokens) == (8, 4, 12)


@pytest.mark.asyncio
async def test_streaming_context_preserves_partial_usage_on_failure(monkeypatch):
    class FakeChunk:
        model = "gpt-4.1"
        id = "stream-request"
        usage = SimpleNamespace(
            prompt_tokens=8,
            completion_tokens=2,
            total_tokens=10,
            prompt_tokens_details=None,
            completion_tokens_details=None,
        )
        choices = []

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    _install_openai_types(monkeypatch, FakeChunk, streaming=True)

    with pytest.raises(RuntimeError, match="stream interrupted"):
        async with monitor.allm_stream() as call:
            assert call.record_stream_chunk(FakeChunk())
            raise RuntimeError("stream interrupted")

    event = spy.async_events[0]
    assert isinstance(event, LLMStreamingEvent)
    assert event.status == Status.FAILURE
    assert event.total_tokens == 10


def test_sync_context_uses_sync_dispatch(monkeypatch):
    class FakeChatCompletion:
        model = "claude-test"
        id = "sync-request"
        usage = SimpleNamespace(
            prompt_tokens=2,
            completion_tokens=3,
            total_tokens=5,
            prompt_tokens_details=None,
            completion_tokens_details=None,
        )
        choices = [
            SimpleNamespace(
                finish_reason="tool_calls",
                message=SimpleNamespace(
                    tool_calls=[
                        SimpleNamespace(
                            id="sync-tool-call",
                            function=SimpleNamespace(
                                name="lookup",
                                arguments='{"query":"sync"}',
                            ),
                        )
                    ]
                ),
            )
        ]

    spy = SpyRegistry()
    monkeypatch.setattr(observability, "registry", spy)
    _install_openai_types(monkeypatch, FakeChatCompletion)

    with monitor.llm_call("openai", "ignored", "ignored") as call:
        assert call.record_usage(FakeChatCompletion())

    assert len(spy.sync_events) == 2
    assert spy.sync_events[0].model == "ignored"
    assert spy.sync_events[0].operation == "ignored"
    assert spy.sync_events[0].input_tokens == 2
    assert isinstance(spy.sync_events[1], ToolEvent)
    assert spy.sync_events[1].tool_call_id == "sync-tool-call"
