from aimonitor.exporters.base import BaseDatabaseExporter
from aimonitor.utils.logger import logger
from aimonitor.core.exceptions import OptionalDependencyMissingError
from aimonitor.core.event import (
    BaseSignal,
    SignalType,
    MCPToolsCallEvent,
    LogEvent,
    MetricEvent,
    SpanEvent,
    LLMEvent,
    LLMStreamingEvent,
    ToolEvent,
)

from collections.abc import Sequence
import json
from datetime import datetime
from enum import Enum

SIGNAL_TABLE_SUFFIX = {
    SignalType.MCP: "mcp",
    SignalType.TOOL_CALL: "tool_call",
    SignalType.LLM_CALL: "llm_call",
    SignalType.LLM_STREAMING_CALL: "llm_streaming_call",
    SignalType.LOG: "log",
    SignalType.METRIC: "metric",
    SignalType.SPAN: "span",
}
from pathlib import Path
import types
from typing import Any, Mapping, Union, get_args, get_origin

SIGNAL_MODEL_MAP = {
    SignalType.MCP: MCPToolsCallEvent,
    SignalType.TOOL_CALL: ToolEvent,
    SignalType.LLM_CALL: LLMEvent,
    SignalType.LLM_STREAMING_CALL: LLMStreamingEvent,
    SignalType.LOG: LogEvent,
    SignalType.METRIC: MetricEvent,
    SignalType.SPAN: SpanEvent
}

class SQLiteExporter(BaseDatabaseExporter):

    SUPPORTED_SIGNALS = {
        SignalType.MCP,
        SignalType.TOOL_CALL,
        SignalType.LLM_CALL,
        SignalType.LLM_STREAMING_CALL,
        SignalType.LOG,
        SignalType.METRIC,
        SignalType.SPAN,
    }

    def __init__(
        self,
        dsn: str | Path,
        table_name: str = "aimonitor",
        table_names: Mapping[SignalType, str] | Mapping[str, str] | None = None,
    ):
        super().__init__(dsn=dsn)
        try:
            import aiosqlite
            import sqlalchemy
            from sqlalchemy.dialects.sqlite import insert as sqlite_insert
            from sqlalchemy.ext.asyncio import create_async_engine
        except ImportError as error:
            logger.error(
                f"SQLite dependencies are not installed for {self.__class__.__name__}"
            )
            raise OptionalDependencyMissingError(
                "sqlite extra (install with `pip install .[sqlite]`)"
            ) from error

        self._aiosqlite = aiosqlite
        self._sqlalchemy = sqlalchemy
        self._sqlite_insert = sqlite_insert
        self._create_async_engine = create_async_engine
        self.client = None
        configured_names = {
            signal_type: f"{table_name}_{suffix}"
            for signal_type, suffix in SIGNAL_TABLE_SUFFIX.items()
        }
        if table_names is not None:
            for signal_type, name in table_names.items():
                configured_names[SignalType(signal_type)] = name
        if any(
            not isinstance(name, str) or not name.strip()
            for name in configured_names.values()
        ):
            raise ValueError("SQLite table names must not be empty.")
        if len({name.lower() for name in configured_names.values()}) != len(
            configured_names
        ):
            raise ValueError("SQLite table names must be unique.")
        self.table_names = configured_names
        self.metadata = sqlalchemy.MetaData()
        self.tables = {
            signal_type: self._build_table(model, self.table_names[signal_type])
            for signal_type, model in SIGNAL_MODEL_MAP.items()
        }

    def _serialize_value(self, value):
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, (dict, list)):
            return json.dumps(value)
        if isinstance(value, Enum):
            return value.value
        return value

    def _sqlite_column_type(self, annotation: Any) -> Any:
        sqlalchemy = self._sqlalchemy
        args = get_args(annotation)
        if get_origin(annotation) in (Union, types.UnionType):
            candidates = tuple(arg for arg in args if arg is not type(None))
        else:
            candidates = (annotation,)
        if bool in candidates:
            return sqlalchemy.Boolean()
        if float in candidates:
            return sqlalchemy.Float()
        if int in candidates:
            return sqlalchemy.Integer()
        return sqlalchemy.Text()

    def _build_table(self, model: type[BaseSignal], table_name: str) -> Any:
        columns = [
            self._sqlalchemy.Column(
                field_name,
                self._sqlite_column_type(field.annotation),
                primary_key=field_name == "id",
            )
            for field_name, field in model.model_fields.items()
        ]
        return self._sqlalchemy.Table(table_name, self.metadata, *columns)

    async def _open_connection(self) -> None:
        url = self._sqlalchemy.engine.URL.create(
            "sqlite+aiosqlite",
            database=str(self.dsn),
        )
        self.client = self._create_async_engine(url)
        client = self.client
        async with client.connect() as connection:
            await connection.exec_driver_sql("PRAGMA journal_mode=WAL")

    async def _create_table_if_not_exists(self) -> None:
        client = self.client
        if client is None:
            raise RuntimeError("SQLite exporter engine is not initialized.")
        async with client.begin() as connection:
            await connection.run_sync(self.metadata.create_all)

    async def close(self) -> None:
        if self.client:
            await self.client.dispose()
            self.client = None

    async def export(self, event_batch: Sequence[BaseSignal]) -> None:
        client = self.client
        if client is None:
            raise RuntimeError(f"client for {self.__class__.__name__} not initialized")

        batches: dict[SignalType, list[dict[str, Any]]] = {}
        for event in event_batch:
            if event.event_type not in self.tables:
                raise ValueError(
                    f"Unsupported signal type for SQLiteExporter: {event.event_type.value}"
                )
            fields = set(self.tables[event.event_type].c.keys())
            unknown_fields = set(event.__class__.model_fields) - fields
            if unknown_fields:
                raise ValueError(
                    f"Signal model contains fields not present in the SQLite schema: "
                    f"{', '.join(sorted(unknown_fields))}"
                )
            batches.setdefault(event.event_type, []).append(
                {
                    field_name: self._serialize_value(value)
                    for field_name, value in event.model_dump().items()
                }
            )

        async with client.begin() as connection:
            for signal_type, rows in batches.items():
                table = self.tables[signal_type]
                statement = self._sqlite_insert(table)
                statement = statement.on_conflict_do_update(
                    index_elements=[table.c.id],
                    set_={
                        column.name: statement.excluded[column.name]
                        for column in table.columns
                        if column.name != "id"
                    },
                )
                await connection.execute(statement, rows)

    
    async def healthcheck(self) -> bool:
        """
        Health check for the SQLiteExporter. This exporter is considered healthy if it can connect to the SQLite database.
        """
        if not self.client:
            return False
        try:
            async with self.client.connect() as connection:
                await connection.execute(self._sqlalchemy.select(1))
        except Exception as e:
            logger.error(f"Health check failed for SQLiteExporter: {e}")
            return False
        return True
    
    async def describe(self) -> dict[str, object]:
        """
        Return diagnostic details for the SQLiteExporter, including its database path.
        """
        if not self.client:
            return {"status": "unhealthy", "message": "SQLiteExporter is not connected."}

        return {
            "status": "healthy",
            "message": "SQLiteExporter is operational.",
            "database": self.dsn,
            "table_names": {
                signal_type.value: name
                for signal_type, name in self.table_names.items()
            },
        }

    async def recover(self) -> bool:
        """
        Attempt to recover the SQLiteExporter. Recovery is considered successful if the SQLite client can be reinitialized.
        """
        try:
            await self.close()
            await self.connect()
            return True
        except Exception as e:
            logger.error(f"Recovery failed for SQLiteExporter: {e}")
            return False