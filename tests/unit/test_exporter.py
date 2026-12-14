import pytest
from pathlib import Path
from datetime import datetime, timezone
import random

from aimonitor.core.event import SignalType
from aimonitor.exporters.file import FileExporter 
from aimonitor.exporters.sqlite import SQLiteExporter
from aimonitor.core.event import LLMEvent, LLMStreamingEvent, MCPEvent, ToolEvent
from aimonitor.core.exceptions import OptionalDependencyMissingError
from tests.conftest import _generate_mcp_event, _generate_span_event

## FileExporter

@pytest.mark.asyncio
async def test_file_exporter_creates_file_and_writes(tmp_path):    
    exporter = FileExporter(base_uri=tmp_path, max_bytes=1024 * 1024)
    await exporter.connect()
    
    try:
        event = _generate_mcp_event()
        await exporter.export([event])
    finally:
        await exporter.close()
    
    # --- Asserts ---
    files = list(tmp_path.glob("*.jsonl"))
    assert len(files) == 1
    
    content = files[0].read_text(encoding="utf-8")
    assert "success" in content


@pytest.mark.asyncio
async def test_file_exporter_writes_tool_events(tmp_path):
    exporter = FileExporter(base_uri=tmp_path, max_bytes=1024 * 1024)
    await exporter.connect()
    try:
        await exporter.export(
            [
                ToolEvent(
                    llm_call_id="llm-call",
                    tool_name="lookup",
                    tool_call_id="tool-call",
                    arguments={"query": "AIMonitor"},
                )
            ]
        )
    finally:
        await exporter.close()

    content = next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")
    assert '"event_type":"tool_call"' in content
    assert '"llm_call_id":"llm-call"' in content


@pytest.mark.asyncio
async def test_file_exporter_writes_llm_usage_events(tmp_path):
    exporter = FileExporter(base_uri=tmp_path, max_bytes=1024 * 1024)
    await exporter.connect()
    try:
        await exporter.export(
            [
                LLMEvent(
                    provider="openai",
                    model="gpt-4.1",
                    operation="response",
                    input_tokens=2,
                    output_tokens=3,
                )
            ]
        )
    finally:
        await exporter.close()

    content = next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")
    assert '"event_type":"llm_call"' in content
    assert '"input_tokens":2' in content


@pytest.mark.asyncio
async def test_file_exporter_count_events(tmp_path):
    # tmp_path made by asyncio
    file_exporter = FileExporter(base_uri=tmp_path, max_bytes=1024*1024)
    await file_exporter.connect()
    events_num = 1000
    try:
        events = [_generate_mcp_event() for _ in range(events_num)]
        await file_exporter.export(event_batch=events)
    finally:
        await file_exporter.close()

    files = list(tmp_path.glob("*.jsonl"))
    assert len(files) == 1

    content_lines = files[0].read_text(encoding="utf-8").splitlines()
    assert len(content_lines) == events_num


@pytest.mark.asyncio
async def test_file_exporter_rotation(tmp_path):
    # small size for rotation purposes, 1 KB
    file_exporter = FileExporter(base_uri=tmp_path, max_bytes=1024)
    await file_exporter.connect()
    try:
        for _ in range(20):
            batch = [_generate_mcp_event() for _ in range(50)]
            await file_exporter.export(event_batch=batch)
    finally:
        await file_exporter.close()    

    files = list(tmp_path.glob("*.jsonl"))
    assert len(files) >= 2


## SQLiteExporter

@pytest.mark.asyncio
async def test_writes_to_sqlite():
    try:
        import aiosqlite
        from sqlalchemy import func, select
    except ImportError:
        pytest.skip("SQLite optional dependencies are not installed.")
    sqlite_exporter = SQLiteExporter(dsn=":memory:", table_name="events")
    batches = 20
    batch_length = 50
    try:
        await sqlite_exporter.connect()
        for _ in range(batches):
            batch = [_generate_mcp_event() for _ in range(batch_length)]
            await sqlite_exporter.export(event_batch=batch)
        
        assert sqlite_exporter.client is not None
        async with sqlite_exporter.client.connect() as connection:
            count = await connection.scalar(
                select(func.count()).select_from(
                    sqlite_exporter.tables[SignalType.MCPTOOL]
                )
            )
            assert count == batch_length * batches
    finally:
        await sqlite_exporter.close()


def test_sqlite_missing_dependency_raises_sdk_exception(monkeypatch):
    import builtins

    original_import = builtins.__import__

    def import_without_sqlalchemy(name, *args, **kwargs):
        if name == "sqlalchemy":
            raise ImportError("simulated missing SQLAlchemy")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_sqlalchemy)

    with pytest.raises(OptionalDependencyMissingError, match="sqlite extra"):
        SQLiteExporter(dsn=":memory:")


@pytest.mark.asyncio
async def test_tool_events_write_to_sqlite():
    try:
        from sqlalchemy import select
    except ImportError:
        pytest.skip("SQLite optional dependencies are not installed.")
    sqlite_exporter = SQLiteExporter(dsn=":memory:", table_name="aimonitor")
    tool_event = ToolEvent(
        llm_call_id="llm-call",
        tool_name="lookup",
        tool_call_id="tool-call",
        arguments={"query": "AIMonitor"},
    )
    assert tool_event.arguments is not None
    tool_event.arguments["api_key"] = "mutated-secret"
    await sqlite_exporter.connect()
    try:
        await sqlite_exporter.export(
            [
                LLMEvent(
                    provider="openai",
                    model="gpt-4.1",
                    operation="response",
                    input_tokens=2,
                    output_tokens=3,
                ),
                LLMStreamingEvent(
                    provider="openai",
                    model="gpt-4.1",
                    operation="stream",
                    input_tokens=4,
                    output_tokens=6,
                ),
                tool_event,
            ]
        )
        assert sqlite_exporter.client is not None
        async with sqlite_exporter.client.connect() as connection:
            tool_table = sqlite_exporter.tables[SignalType.TOOL_CALL]
            tool_row = (
                await connection.execute(
                    select(
                        tool_table.c.llm_call_id,
                        tool_table.c.tool_name,
                        tool_table.c.tool_call_id,
                        tool_table.c.arguments,
                    )
                )
            ).one()
            llm_table = sqlite_exporter.tables[SignalType.LLM_CALL]
            llm_row = (
                await connection.execute(
                    select(
                        llm_table.c.provider,
                        llm_table.c.model,
                        llm_table.c.input_tokens,
                        llm_table.c.output_tokens,
                    )
                )
            ).one()
            streaming_table = sqlite_exporter.tables[
                SignalType.LLM_STREAMING_CALL
            ]
            streaming_row = (
                await connection.execute(
                    select(
                        streaming_table.c.provider,
                        streaming_table.c.model,
                        streaming_table.c.input_tokens,
                        streaming_table.c.output_tokens,
                    )
                )
            ).one()
        assert tool_row == (
            "llm-call",
            "lookup",
            "tool-call",
            '{"query": "AIMonitor", "api_key": "********"}',
        )
        assert llm_row == ("openai", "gpt-4.1", 2, 3)
        assert streaming_row == ("openai", "gpt-4.1", 4, 6)
    finally:
        await sqlite_exporter.close()


@pytest.mark.asyncio
async def test_span_events_wrote_to_sqlite():
    try:
        import aiosqlite
        from sqlalchemy import func, select
    except ImportError:
        pytest.skip("SQLite optional dependencies are not installed.")
    
    sqlite_exporter = SQLiteExporter(dsn=":memory:", table_name="aimonitor")
    await sqlite_exporter.connect()
    try:
        batch = [
            _generate_span_event(
                parent_id="root_parent",
                trace_id="tool_call_trace",
                span_id="tool_1_call",
                operation_name=f"tool_1_call_operation_name"
            ),
            _generate_span_event(
                parent_id="tool_1_call",
                trace_id="tool_call_trace",
                span_id="tool_2_call",
                operation_name=f"tool_2_call_operation_name"
            ),
            _generate_span_event(
                parent_id="tool_2_call",
                trace_id="tool_call_trace",
                span_id="tool_3_call",
                operation_name=f"tool_3_call_operation_name"
            )
        ]
        await sqlite_exporter.export(event_batch=batch)
    except Exception as e:
        pytest.fail(f"SQLiteExporter failed to write span events: {e}")

    try:
        table = sqlite_exporter.tables[SignalType.SPAN]
        assert sqlite_exporter.client is not None
        async with sqlite_exporter.client.connect() as connection:
            count = await connection.scalar(
                select(func.count()).select_from(table)
            )
            rows = (
                await connection.execute(
                    select(
                        table.c.parent_id,
                        table.c.trace_id,
                        table.c.span_id,
                        table.c.operation_name,
                    )
                )
            ).all()
            assert len(rows) == 3
            assert count == 3
            for parent_id, trace_id, span_id, operation_name in rows:
                assert parent_id in ["root_parent", "tool_1_call", "tool_2_call"]
                assert trace_id == "tool_call_trace"
                assert span_id in ["tool_1_call", "tool_2_call", "tool_3_call"]
                assert operation_name in [
                    "tool_1_call_operation_name",
                    "tool_2_call_operation_name",
                    "tool_3_call_operation_name"
                ]
    except Exception as e:
        pytest.fail(f"Failed to query span events from SQLite: {e}")
    finally:
        await sqlite_exporter.close()


@pytest.mark.asyncio
async def test_sqlite_quotes_custom_table_names_and_binds_signal_values():
    try:
        from sqlalchemy import func, select
    except ImportError:
        pytest.skip("SQLite optional dependencies are not installed.")

    custom_table_name = 'events"; DROP TABLE aimonitor_log;--'
    exporter = SQLiteExporter(
        dsn=":memory:",
        table_names={SignalType.MCPTOOL: custom_table_name},
    )
    event = _generate_mcp_event().model_copy(
        update={"tool_name": "value'); DROP TABLE aimonitor_log;--"}
    )
    try:
        await exporter.connect()
        await exporter.export([event])

        assert exporter.client is not None
        async with exporter.client.connect() as connection:
            stored_tool_name = await connection.scalar(
                select(exporter.tables[SignalType.MCPTOOL].c.tool_name)
            )
            log_table_row_count = await connection.scalar(
                select(func.count()).select_from(exporter.tables[SignalType.LOG])
            )

        assert stored_tool_name == event.tool_name
        assert log_table_row_count == 0
        assert exporter.table_names[SignalType.MCPTOOL] == custom_table_name
    finally:
        await exporter.close()


@pytest.mark.asyncio
async def test_sqlite_accepts_a_path_dsn(tmp_path):
    database_path = tmp_path / "signals.sqlite"
    exporter = SQLiteExporter(dsn=database_path)
    try:
        await exporter.connect()
        await exporter.export([_generate_mcp_event()])
        assert database_path.exists()
    finally:
        await exporter.close()
    
