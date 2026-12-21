import pytest

import aimonitor.sdk.native.observability as observability
from aimonitor.configs.config import get_settings
from aimonitor.core.event import LLMEvent, LLMStreamingEvent, Status, ToolEvent
from aimonitor.sdk.native.observability import monitor


pytestmark = [pytest.mark.integration, pytest.mark.llm, pytest.mark.asyncio]


class EventCollector:
    def __init__(self):
        self.events = []

    async def export(self, events):
        self.events.extend(events)


@pytest.fixture
async def collector():
    collector = EventCollector()
    registry = observability.registry
    registry.register(collector)
    try:
        yield collector
    finally:
        await registry.shutdown()


@pytest.fixture
def openai_response():
    pytest.importorskip("openai", reason="Install the openai extra")
    from openai.types.chat import ChatCompletion

    return ChatCompletion.model_validate(
        {
            "id": "chat-1",
            "object": "chat.completion",
            "created": 1,
            "model": "openai-test-model",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call-1",
                                "type": "function",
                                "function": {
                                    "name": "lookup",
                                    "arguments": '{"query":"weather","api_key":"secret"}',
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
        }
    )


@pytest.fixture
def anthropic_response():
    pytest.importorskip("anthropic", reason="Install the anthropic extra")
    from anthropic.types import Message

    return Message.model_validate(
        {
            "id": "msg-1",
            "type": "message",
            "role": "assistant",
            "model": "anthropic-test-model",
            "content": [
                {
                    "type": "tool_use",
                    "id": "call-1",
                    "name": "lookup",
                    "input": {"query": "weather", "api_key": "secret"},
                }
            ],
            "stop_reason": "tool_use",
            "stop_sequence": None,
            "usage": {"input_tokens": 5, "output_tokens": 3},
        }
    )


async def _check_response(collector, response, provider, tokens, tools):
    tracking = get_settings().tracking
    tracking.enabled = True
    tracking.track_tokens = tokens
    tracking.track_tool_calls = tools
    tracking.track_mcptools = False

    async with monitor.allm_call() as call:
        assert call.record_usage(response)

    await observability.registry.shutdown()
    llm_events = [event for event in collector.events if isinstance(event, LLMEvent)]
    tool_events = [event for event in collector.events if isinstance(event, ToolEvent)]
    assert len(collector.events) == int(tokens) + int(tools)
    assert len(llm_events) == int(tokens)
    assert len(tool_events) == int(tools)
    if tokens:
        event = llm_events[0]
        assert event.provider == provider
        assert event.operation == ("chat_completion" if provider == "openai" else "messages")
        assert event.model == f"{provider}-test-model"
        assert (event.input_tokens, event.output_tokens, event.total_tokens) == (5, 3, 8)
        assert event.status == Status.SUCCESS
    if tools:
        event = tool_events[0]
        assert event.llm_call_id == call.event.id
        assert event.tool_call_id == "call-1"
        assert event.tool_name == "lookup"
        assert event.arguments == {"query": "weather", "api_key": "********"}
        assert event.status == Status.UNKNOWN


@pytest.mark.openai
@pytest.mark.parametrize(("tokens", "tools"), [(True, True), (True, False), (False, True), (False, False)])
async def test_openai_response_tracking(collector, openai_response, tokens, tools):
    await _check_response(collector, openai_response, "openai", tokens, tools)


@pytest.mark.anthropic
@pytest.mark.parametrize(("tokens", "tools"), [(True, True), (True, False), (False, True), (False, False)])
async def test_anthropic_response_tracking(collector, anthropic_response, tokens, tools):
    await _check_response(collector, anthropic_response, "anthropic", tokens, tools)


@pytest.mark.openai
async def test_openai_responses_api_tracks_usage_and_tool_call(collector):
    pytest.importorskip("openai", reason="Install the openai extra")
    from openai.types.responses import Response

    response = Response.model_validate({
        "id": "resp-1",
        "object": "response",
        "created_at": 1,
        "model": "openai-test-model",
        "output": [{
            "id": "fc-1",
            "type": "function_call",
            "call_id": "call-1",
            "name": "lookup",
            "arguments": '{"query":"weather"}',
        }],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "usage": {
            "input_tokens": 5,
            "output_tokens": 3,
            "total_tokens": 8,
            "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
    })
    tracking = get_settings().tracking
    tracking.enabled = True
    tracking.track_tokens = True
    tracking.track_tool_calls = True

    async with monitor.allm_call() as call:
        assert call.record_usage(response)

    await observability.registry.shutdown()
    assert len(collector.events) == 2
    llm_event, tool_event = collector.events
    assert isinstance(llm_event, LLMEvent)
    assert llm_event.operation == "response"
    assert (llm_event.input_tokens, llm_event.output_tokens, llm_event.total_tokens) == (5, 3, 8)
    assert isinstance(tool_event, ToolEvent)
    assert tool_event.llm_call_id == llm_event.id
    assert tool_event.tool_call_id == "call-1"
    assert tool_event.arguments == {"query": "weather"}


@pytest.mark.openai
async def test_openai_embedding_response_tracks_prompt_tokens(collector):
    pytest.importorskip("openai", reason="Install the openai extra")
    from openai.types.create_embedding_response import CreateEmbeddingResponse

    response = CreateEmbeddingResponse.model_validate({
        "data": [],
        "model": "embedding-test-model",
        "object": "list",
        "usage": {"prompt_tokens": 5, "total_tokens": 5},
    })
    tracking = get_settings().tracking
    tracking.enabled = True
    tracking.track_tokens = True
    tracking.track_tool_calls = True

    async with monitor.allm_call() as call:
        assert call.record_usage(response)

    await observability.registry.shutdown()
    assert len(collector.events) == 1
    llm_event = collector.events[0]
    assert isinstance(llm_event, LLMEvent)
    assert llm_event.operation == "embedding"
    assert (llm_event.input_tokens, llm_event.output_tokens, llm_event.total_tokens) == (5, None, 5)


@pytest.mark.openai
async def test_openai_stream_tracks_usage_and_assembled_tool_call(collector):
    pytest.importorskip("openai", reason="Install the openai extra")
    from openai.types.chat import ChatCompletionChunk

    tracking = get_settings().tracking
    tracking.enabled = True
    tracking.track_tokens = True
    tracking.track_tool_calls = True
    base = {
        "id": "stream-1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "openai-test-model",
    }
    chunks = [
        ChatCompletionChunk.model_validate(
            {
                **base,
                "choices": [{
                    "index": 0,
                    "delta": {"tool_calls": [{
                        "index": 0,
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "lookup", "arguments": '{"query":'},
                    }]},
                    "finish_reason": None,
                }],
            }
        ),
        ChatCompletionChunk.model_validate(
            {
                **base,
                "choices": [{
                    "index": 0,
                    "delta": {"tool_calls": [{
                        "index": 0,
                        "function": {"arguments": '"weather"}'},
                    }]},
                    "finish_reason": "tool_calls",
                }],
            }
        ),
        ChatCompletionChunk.model_validate(
            {
                **base,
                "choices": [],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
            }
        ),
    ]

    async with monitor.allm_stream() as call:
        for chunk in chunks:
            assert call.record_stream_chunk(chunk)

    await observability.registry.shutdown()
    assert len(collector.events) == 2
    llm_event, tool_event = collector.events
    assert isinstance(llm_event, LLMStreamingEvent)
    assert (llm_event.input_tokens, llm_event.output_tokens, llm_event.total_tokens) == (5, 3, 8)
    assert isinstance(tool_event, ToolEvent)
    assert tool_event.llm_call_id == llm_event.id
    assert tool_event.tool_call_id == "call-1"
    assert tool_event.tool_name == "lookup"
    assert tool_event.arguments == {"query": "weather"}


@pytest.mark.anthropic
async def test_anthropic_stream_tracks_usage_and_assembled_tool_call(collector):
    pytest.importorskip("anthropic", reason="Install the anthropic extra")
    from anthropic.types import (
        RawContentBlockDeltaEvent,
        RawContentBlockStartEvent,
        RawMessageDeltaEvent,
        RawMessageStartEvent,
    )

    tracking = get_settings().tracking
    tracking.enabled = True
    tracking.track_tokens = True
    tracking.track_tool_calls = True
    chunks = [
        RawMessageStartEvent.model_validate({
            "type": "message_start",
            "message": {
                "id": "msg-1", "type": "message", "role": "assistant",
                "model": "anthropic-test-model", "content": [], "stop_reason": None,
                "stop_sequence": None, "usage": {"input_tokens": 5, "output_tokens": 0},
            },
        }),
        RawContentBlockStartEvent.model_validate({
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "tool_use", "id": "call-1", "name": "lookup", "input": {}},
        }),
        RawContentBlockDeltaEvent.model_validate({
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "input_json_delta", "partial_json": '{"query":"weather"}'},
        }),
        RawMessageDeltaEvent.model_validate({
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use", "stop_sequence": None},
            "usage": {"output_tokens": 3},
        }),
    ]

    async with monitor.allm_stream() as call:
        for chunk in chunks:
            assert call.record_stream_chunk(chunk)

    await observability.registry.shutdown()
    assert len(collector.events) == 2
    llm_event, tool_event = collector.events
    assert isinstance(llm_event, LLMStreamingEvent)
    assert (llm_event.input_tokens, llm_event.output_tokens, llm_event.total_tokens) == (5, 3, 8)
    assert isinstance(tool_event, ToolEvent)
    assert tool_event.llm_call_id == llm_event.id
    assert tool_event.tool_call_id == "call-1"
    assert tool_event.tool_name == "lookup"
    assert tool_event.arguments == {"query": "weather"}
