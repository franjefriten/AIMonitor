from collections.abc import Awaitable
from typing import Any, Generator, Sequence, List
from enum import Enum
import pytest
import asyncio
from dataclasses import dataclass, field

from aimonitor.core.event import BaseSignal
from aimonitor.sdk.providers.fastmcp import AIMonitorFastMCPMiddleware
from aimonitor.configs.config import get_settings
from aimonitor.core.registry import registry
from aimonitor.exporters.base import BaseExporter
from aimonitor.core.event import (
    BaseMCPEvent, 
    MCPMessageKind,
    MCPToolsCallEvent,
    MCPToolsListEvent
)

fastmcp = pytest.importorskip("fastmcp")

from fastmcp.server.middleware import MiddlewareContext, CallNext
from fastmcp.server.middleware import Middleware
from fastmcp.tools.base import Tool

@dataclass 
class Params:
    name: str
    arguments: dict

@dataclass
class Message:
    jsonrpc: str
    id: int
    method: str
    params: dict | Params


@pytest.mark.asyncio
@pytest.mark.fastmcp
async def test_on_message_hook():
    msg = Message(
        jsonrpc = "2.0",
        id = 1,
        method = "initialize",
        params = {
            "protocolVersion": "2025-11-25",
            "capabilities": { 
                "roots": {
                    "listChanged": True
                    }
                },
            "flag": True
        }
    )
    ctx: MiddlewareContext = MiddlewareContext(
        message = msg,
        method = "initialize"
    )
    event_sack: List[BaseSignal] = []

    class SpyCallNext(CallNext):
        def __call__(self, context: MiddlewareContext[Any]) -> Awaitable[Any]:
            class AwaitableClass(Awaitable):
                def __init__(self) -> None:
                    super().__init__()

                def __await__(self) -> Generator[Any, Any, Any]:
                    return self._call().__await__()

                async def _call(self):
                    if hasattr(context.message, "params") and context.message.params.get("flag", False) == True:
                        return True
                    else:
                        return False
            return AwaitableClass()

    class SpyExporter(BaseExporter):

        async def export(self, event_batch: Sequence[BaseSignal] | BaseSignal) -> None:
            if isinstance(event_batch, Sequence):
                event_sack.extend(event_batch)
            else:
                print("appending...")
                event_sack.append(event_batch)

        async def healthcheck(self) -> bool:
            return True

        async def describe(self) -> dict[str, Any]:
            return {}

        async def recover(self) -> bool:
            return True        


    spy_exporter = SpyExporter()
    registry.start_workers()
    registry.register(exporter=spy_exporter)
    fastmcp_middleware = AIMonitorFastMCPMiddleware()
    result = await fastmcp_middleware.on_message(
        context=ctx,
        call_next=SpyCallNext()
    )
    if registry._queue:
        await registry._queue.join()
    assert result is True
    assert len(event_sack) == 1
    assert isinstance(event_sack[0], BaseMCPEvent)
    assert event_sack[0].mcp_method == "initialize"
    assert event_sack[0].message_kind == MCPMessageKind.REQUEST


@pytest.mark.asyncio
@pytest.mark.fastmcp
async def test_on_call_tool_batch_standard_lifecycle():
    msg_discovery = Message(
        jsonrpc="2.0",
        id=0,
        method="tools/list",
        params=Params(
            name="",
            arguments={}
        )
    )
    msg1 = Message(
        jsonrpc="2.0",
        id=1,
        method="tools/call",
        params=Params(
            name="tool_1",
            arguments={
                "some_arg": 12
            }
        )
    )
    msg2 = Message(
        jsonrpc="2.0",
        id=2,
        method="tools/call",
        params=Params(
            name="tool_2",
            arguments={
                "some_arg": 52,
                "another_arg": "foo"
            }
        )
    )
    msg3 = Message(
        jsonrpc="2.0",
        id=2,
        method="tools/call",
        params=Params(
            name="tool_3",
            arguments={
                "some_arg": "bar"
            }
        )
    )

    ctx_list: MiddlewareContext = MiddlewareContext(
        message = msg_discovery,
        method = "tools/list"
    )
    ctx_1: MiddlewareContext = MiddlewareContext(
        message = msg1.params,
        method = "tools/call"
    )
    ctx_2: MiddlewareContext = MiddlewareContext(
        message = msg2.params,
        method = "tools/call"
    )
    ctx_3: MiddlewareContext = MiddlewareContext(
        message = msg3.params,
        method = "tools/call"
    )
    event_sack: List[BaseSignal] = []
    listed_tools = [
        Tool(name="listed_tool", parameters={"type": "object", "properties": {}})
    ]

    class SpyCallNext(CallNext):
        def __call__(self, context: MiddlewareContext[Any]) -> Awaitable[Any]:
            class AwaitableClass(Awaitable):
                def __init__(self) -> None:
                    super().__init__()

                def __await__(self) -> Generator[Any, Any, Any]:
                    return self._call().__await__()

                async def _call(self):
                    if context.method == "tools/list":
                        return listed_tools
                    return context.method
                
            return AwaitableClass()

    class SpyExporter(BaseExporter):

        async def export(self, event_batch: Sequence[BaseSignal] | BaseSignal) -> None:
            if isinstance(event_batch, Sequence):
                event_sack.extend(event_batch)
            else:
                print("appending...")
                event_sack.append(event_batch)

        async def healthcheck(self) -> bool:
            return True

        async def describe(self) -> dict[str, Any]:
            return {}

        async def recover(self) -> bool:
            return True        


    spy_exporter = SpyExporter()
    registry.register(exporter=spy_exporter)
    fastmcp_middleware = AIMonitorFastMCPMiddleware()
    # need this to set contextvar
    result_list = await fastmcp_middleware(
        context=ctx_list,
        call_next=SpyCallNext()
    )
    result_1 = await fastmcp_middleware(
        context=ctx_1,
        call_next=SpyCallNext()
    )
    result_2 = await fastmcp_middleware(
        context=ctx_2,
        call_next=SpyCallNext()
    )
    result_3 = await fastmcp_middleware(
        context=ctx_3,
        call_next=SpyCallNext()
    )
    if registry._queue:
        await registry._queue.join()
    assert result_list == listed_tools
    assert result_1 == "tools/call"
    assert result_2 == "tools/call"
    assert result_3 == "tools/call"
    assert len(event_sack) == 4
    assert isinstance(event_sack[0], MCPToolsListEvent)
    assert event_sack[0].total_num_tools == 1
    assert event_sack[0].list_tools[0]["name"] == "listed_tool"
    assert isinstance(event_sack[1], MCPToolsCallEvent)
    assert event_sack[1].args == {"some_arg": 12}
    assert isinstance(event_sack[2], MCPToolsCallEvent)
    assert event_sack[2].tool_name == "tool_2"
    assert event_sack[0].message_kind == MCPMessageKind.REQUEST


@pytest.mark.asyncio
@pytest.mark.fastmcp
async def test_disabled_event_skips_middleware_hooks():
    get_settings().providers.fastmcp.events.tools = False
    context = MiddlewareContext(
        message=Params(name="tool", arguments={}),
        method="tools/call",
    )
    response = object()

    async def call_next(context: MiddlewareContext[Any]):
        assert context.method == "tools/call"
        return response

    middleware = AIMonitorFastMCPMiddleware()
    result = await middleware(context, call_next)

    assert result is response
    assert registry._queue is None

