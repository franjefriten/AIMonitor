from aimonitor.core.event import SignalType, ToolEvent
from aimonitor.exporters.base import BaseExporter
from aimonitor.exporters.kafka import (
    _build_topic_map,
    _encode_partition_key,
    _topic_for_signal,
)


def test_partition_key_is_stable_and_bytes():
    first = _encode_partition_key("sample_tool")
    second = _encode_partition_key("sample_tool")

    assert first == second
    assert isinstance(first, bytes)
    assert first


def test_tool_call_event_uses_its_configured_topic():
    event = ToolEvent(llm_call_id="llm-call", tool_name="lookup")
    topics = _build_topic_map({SignalType.TOOL_CALL: "aimonitor.tool_calls"})

    assert (
        _topic_for_signal(event, BaseExporter.SUPPORTED_SIGNALS, topics)
        == "aimonitor.tool_calls"
    )


def test_llm_events_use_their_configured_topics():
    topics = _build_topic_map(
        {
            SignalType.LLM_CALL: "aimonitor.llm_calls",
            SignalType.LLM_STREAMING_CALL: "aimonitor.llm_streams",
        }
    )

    assert topics[SignalType.LLM_CALL] == "aimonitor.llm_calls"
    assert topics[SignalType.LLM_STREAMING_CALL] == "aimonitor.llm_streams"
