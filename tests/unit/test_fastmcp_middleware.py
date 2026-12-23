from collections.abc import Awaitable
from typing import Any, Generator, Sequence, List, Literal
from enum import Enum
import pytest
import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace
import uuid
import importlib

fastmcp = pytest.importorskip("fastmcp")

from aimonitor.core.event import BaseSignal
from aimonitor.sdk.providers.fastmcp import AIMonitorFastMCPMiddleware
from aimonitor.configs.config import get_settings
from aimonitor.core.registry import registry
from aimonitor.exporters.base import BaseExporter
from aimonitor.core.event import (
    BaseMCPEvent, 
    MCPMessageKind,
    MCPToolsCallEvent,
    MCPToolsListEvent,
    MCPInitializeEvent,
    MCPDiscoverEvent,
)

from fastmcp.server.middleware import MiddlewareContext, CallNext
from fastmcp.server.middleware import Middleware

try:
    from mcp_types import LATEST_PROTOCOL_VERSION
except ImportError:
    LATEST_PROTOCOL_VERSION = ""

_STATELESS_PROTOCOL_VERSION = "2026-07-28"
_STATELESS_DISCOVERY_SUPPORTED = (
    LATEST_PROTOCOL_VERSION >= _STATELESS_PROTOCOL_VERSION
    and hasattr(Middleware, "on_discover")
)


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


@dataclass
class StatefulHeaders:
    method: Literal["POST", "PUT", "GET", "DELETE"]
    host: str
    authorization: str
    mcp_protocol_version: str = "2025-11-25"
    mcp_session_id: str | None = field(default_factory=lambda: str(uuid.uuid4()))
    content_type: str = "application/json"
    accept: str = "application/json, text/event-stream"

    def to_headers(self) -> dict[str, str]:
        headers = {
            "Host": self.host,
            "Authorization": self.authorization,
            "MCP-Protocol-Version": self.mcp_protocol_version,
            "Accept": self.accept,
        }
        if self.method in ("POST", "PUT"):
            headers["Content-Type"] = self.content_type
        if self.mcp_session_id is not None:
            headers["MCP-Session-Id"] = self.mcp_session_id
        return headers

# BEWARE: In 2025-11-25 a major change occured that changed MCP protocol a lot
# We have to keep compatibility for both cases stateful and stateless

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class StatelessHeaders:
    method: Literal["POST"]
    host: str
    authorization: str
    mcp_method: str
    mcp_name: str | None = None
    mcp_params: dict[str, str] = field(default_factory=dict)
    mcp_protocol_version: str = "2026-07-28"
    content_type: str = "application/json"
    accept: str = "application/json, text/event-stream"

    def to_headers(self) -> dict[str, str]:
        headers = {
            "Host": self.host,
            "Content-Type": self.content_type,
            "Accept": self.accept,
            "Authorization": self.authorization,
            "MCP-Protocol-Version": self.mcp_protocol_version,
            "Mcp-Method": self.mcp_method,
        }
        if self.mcp_name is not None:
            headers["Mcp-Name"] = self.mcp_name
        for key, value in self.mcp_params.items():
            headers[f"Mcp-Param-{key}"] = value
        return headers


settings = get_settings()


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
        SimpleNamespace(
            name="listed_tool",
            description=None,
            parameters={"type": "object", "properties": {}},
            output_schema={},
        )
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


@pytest.mark.asyncio
@pytest.mark.fastmcp
async def test_on_request_headers_allowed_censored(monkeypatch):
    settings.providers.fastmcp.capture.allowed_headers = ["content-type", "authorization"]
    headers = StatefulHeaders(
        method="POST",
        authorization="Bearer {0}".format(str(uuid.uuid4())),
        host="localhost"
    )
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
        method = "initialize",
        fastmcp_context=SimpleNamespace(
            request_context=object(),
            request_id="test-request",
            session_id="test-session",
        ),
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
    fastmcp_dependencies = importlib.import_module("aimonitor.sdk.providers.fastmcp")
    monkeypatch.setattr(
        fastmcp_dependencies,
        "get_http_headers",
        lambda *, include_all=False: headers.to_headers(),
    )
    registry.start_workers()
    registry.register(exporter=spy_exporter)
    fastmcp_middleware = AIMonitorFastMCPMiddleware()
    result = await fastmcp_middleware(
        context=ctx,
        call_next=SpyCallNext()
    )
    if registry._queue:
        await registry._queue.join()
    assert result is True
    assert len(event_sack) == 1
    assert isinstance(event_sack[0], MCPInitializeEvent)
    assert event_sack[0].mcp_method == "initialize"
    assert event_sack[0].message_kind == MCPMessageKind.REQUEST
    captured_headers = event_sack[0].metadata["headers"]
    assert {key.lower(): value for key, value in captured_headers.items()} == {
        "authorization": "********",
        "content-type": "application/json",
    }


@pytest.mark.asyncio
@pytest.mark.fastmcp
async def test_on_request_does_not_read_headers_when_capture_disabled(monkeypatch):
    settings.providers.fastmcp.capture.headers = False
    middleware = AIMonitorFastMCPMiddleware()
    event = MCPInitializeEvent()
    token = middleware.mcp_context.set(event)
    context = MiddlewareContext(
        message=Message(jsonrpc="2.0", id=1, method="initialize", params={}),
        method="initialize",
        fastmcp_context=SimpleNamespace(
            request_context=object(),
            request_id="test-request",
            session_id="test-session",
        ),
    )

    def fail_if_headers_are_read(*, include_all=False):
        pytest.fail("get_http_headers should not be called when capture is disabled")

    monkeypatch.setattr(
        importlib.import_module("aimonitor.sdk.providers.fastmcp"),
        "get_http_headers",
        fail_if_headers_are_read,
    )

    async def call_next(context):
        return "continued"

    try:
        result = await middleware.on_request(context, call_next)
    finally:
        middleware.mcp_context.reset(token)

    assert result == "continued"
    assert "headers" not in event.metadata


@pytest.mark.asyncio
@pytest.mark.fastmcp
async def test_on_request_empty_header_allowlist_captures_nothing(monkeypatch):
    settings.providers.fastmcp.capture.headers = True
    settings.providers.fastmcp.capture.allowed_headers = []
    middleware = AIMonitorFastMCPMiddleware()
    event = MCPInitializeEvent()
    token = middleware.mcp_context.set(event)
    context = MiddlewareContext(
        message=Message(jsonrpc="2.0", id=1, method="initialize", params={}),
        method="initialize",
        fastmcp_context=SimpleNamespace(
            request_context=object(),
            request_id="test-request",
            session_id="test-session",
        ),
    )
    headers_requested = []
    headers = {
        "Authorization": "Bearer test-token",
        "X-Not-Allowed": "not-captured",
    }

    def get_headers(*, include_all=False):
        headers_requested.append(include_all)
        return headers

    monkeypatch.setattr(
        importlib.import_module("aimonitor.sdk.providers.fastmcp"),
        "get_http_headers",
        get_headers,
    )

    async def call_next(context):
        return "continued"

    try:
        result = await middleware.on_request(context, call_next)
    finally:
        middleware.mcp_context.reset(token)

    assert result == "continued"
    assert headers_requested == [True]
    assert event.metadata["headers"] == {}


@pytest.mark.asyncio
@pytest.mark.fastmcp
async def test_discovery_event_is_opt_in():
    settings.providers.fastmcp.events.discovery = False
    middleware = AIMonitorFastMCPMiddleware()
    context = MiddlewareContext(
        message=SimpleNamespace(),
        method="server/discover",
        type="request",
    )
    calls = []

    async def call_next(context):
        calls.append(context.method)
        return "continued"

    result = await middleware(context, call_next)

    assert result == "continued"
    assert calls == ["server/discover"]


@pytest.mark.asyncio
@pytest.mark.fastmcp
@pytest.mark.skipif(
    not _STATELESS_DISCOVERY_SUPPORTED,
    reason="Requires FastMCP discovery middleware and the stateless MCP protocol",
)
async def test_on_discover_captures_result_without_modifying_it():
    settings.providers.fastmcp.capture.results = True
    middleware = AIMonitorFastMCPMiddleware()
    event = MCPDiscoverEvent()
    token = middleware.mcp_context.set(event)
    context = MiddlewareContext(
        message=SimpleNamespace(),
        method="server/discover",
    )
    discovery_result = {
        "supportedVersions": [LATEST_PROTOCOL_VERSION],
        "capabilities": {"tools": {}},
    }

    async def call_next(context):
        return discovery_result

    try:
        result = await middleware.on_discover(context, call_next)
    finally:
        middleware.mcp_context.reset(token)

    assert result is discovery_result
    assert event.result == discovery_result

