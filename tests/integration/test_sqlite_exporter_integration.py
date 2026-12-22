import pytest

from aimonitor.core.event import (
    LLMEvent,
    LLMStreamingEvent,
    LogEvent,
    MCPToolsCallEvent,
    MetricEvent,
    SignalType,
    SpanEvent,
    ToolEvent,
)
from aimonitor.exporters.sqlite import SQLiteExporter


@pytest.mark.integration
@pytest.mark.sqlite
@pytest.mark.asyncio
async def test_sqlite_persists_all_signal_types_across_reconnect(tmp_path):
    pytest.importorskip("aiosqlite", reason="Install the sqlite extra to run this test")
    sqlalchemy = pytest.importorskip(
        "sqlalchemy",
        reason="Install the sqlite extra to run this test",
    )
    database_path = tmp_path / "integration.sqlite"
    table_names = {
        SignalType.MCP: "integration_mcp",
        SignalType.TOOL_CALL: "integration_tool_calls",
        SignalType.LLM_CALL: "integration_llm_calls",
        SignalType.LLM_STREAMING_CALL: "integration_llm_streams",
        SignalType.LOG: "integration_logs",
        SignalType.METRIC: "integration_metrics",
        SignalType.SPAN: "integration_spans",
    }
    signals = [
        MCPToolsCallEvent(tool_name="integration-tool"),
        ToolEvent(
            llm_call_id="llm-call",
            tool_name="lookup",
            arguments={"query": "SQLite"},
        ),
        LLMEvent(
            provider="openai",
            model="integration-model",
            input_tokens=2,
            output_tokens=3,
        ),
        LLMStreamingEvent(
            provider="openai",
            model="integration-model",
            input_tokens=4,
            output_tokens=5,
        ),
        LogEvent(message="persisted log", source="integration-test"),
        MetricEvent(name="integration_metric", value=1.5),
        SpanEvent(operation_name="integration-span"),
    ]
    exporter = SQLiteExporter(database_path, table_names=table_names)

    await exporter.connect()
    try:
        await exporter.export(signals)
    finally:
        await exporter.close()

    await exporter.connect()
    try:
        assert await exporter.healthcheck()
        assert exporter.client is not None
        async with exporter.client.connect() as connection:
            for signal_type, table in exporter.tables.items():
                count = await connection.scalar(
                    sqlalchemy.select(sqlalchemy.func.count()).select_from(table)
                )
                assert count == 1, signal_type

            llm_table = exporter.tables[SignalType.LLM_CALL]
            row = (
                await connection.execute(
                    sqlalchemy.select(
                        llm_table.c.provider,
                        llm_table.c.model,
                        llm_table.c.input_tokens,
                        llm_table.c.output_tokens,
                    )
                )
            ).one()
            assert row == ("openai", "integration-model", 2, 3)
    finally:
        await exporter.close()
