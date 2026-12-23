from collections.abc import Sequence

import httpx
import pytest

pytest.importorskip("fastmcp")

from fastmcp import FastMCP

from aimonitor.configs.config import get_settings
from aimonitor.core.event import (
    BaseSignal,
    MCPInitializeEvent,
    MCPToolsCallEvent,
    Status,
)
from aimonitor.core.registry import registry
from aimonitor.exporters.base import BaseExporter
from aimonitor.sdk.providers.fastmcp import AIMonitorFastMCPMiddleware


_STATELESS_PROTOCOL_VERSION = "2026-07-28"


def _installed_latest_protocol_version() -> str | None:
    try:
        from mcp_types import LATEST_PROTOCOL_VERSION
    except ImportError:
        return None
    return LATEST_PROTOCOL_VERSION


class SpyExporter(BaseExporter):
    def __init__(self) -> None:
        self.events: list[BaseSignal] = []

    async def export(self, event_batch: Sequence[BaseSignal] | BaseSignal) -> None:
        if isinstance(event_batch, BaseSignal):
            self.events.append(event_batch)
        else:
            self.events.extend(event_batch)

    async def healthcheck(self) -> bool:
        return True

    async def describe(self) -> dict[str, str]:
        return {"status": "healthy"}

    async def recover(self) -> bool:
        return True


@pytest.mark.asyncio
@pytest.mark.integration
@pytest.mark.fastmcp
async def test_http_request_headers_reach_middleware_and_are_redacted():
    latest_protocol_version = _installed_latest_protocol_version()
    if (
        latest_protocol_version is not None
        and latest_protocol_version >= _STATELESS_PROTOCOL_VERSION
    ):
        pytest.skip("The initialize handshake is deprecated by the installed MCP protocol")

    settings = get_settings()
    settings.providers.fastmcp.capture.allowed_headers = [
        "authorization",
        "x-integration-header",
    ]

    exporter = SpyExporter()
    server = FastMCP(
        name="aimonitor-fastmcp",
        middleware=[AIMonitorFastMCPMiddleware()],
    )
    app = server.http_app(transport="streamable-http", stateless_http=True)

    try:
        registry.start_workers()
        registry.register(exporter)

        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                response = await client.post(
                    "/mcp",
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-11-25",
                            "capabilities": {},
                            "clientInfo": {"name": "integration-test", "version": "1"},
                        },
                    },
                    headers={
                        "Authorization": "Bearer integration-test-secret",
                        "X-Integration-Header": "captured",
                        "Accept": "application/json, text/event-stream",
                        "MCP-Protocol-Version": "2025-11-25",
                    },
                )

        assert response.status_code == 200
        if registry._queue is not None:
            await registry._queue.join()

        initialize_events = [
            event for event in exporter.events if isinstance(event, MCPInitializeEvent)
        ]
        assert len(initialize_events) == 1
        captured_headers = {
            name.lower(): value
            for name, value in initialize_events[0].metadata["headers"].items()
        }
        assert captured_headers == {
            "authorization": "********",
            "x-integration-header": "captured",
        }
    finally:
        await registry.shutdown()


@pytest.mark.asyncio
@pytest.mark.integration
@pytest.mark.fastmcp
async def test_latest_stateless_tools_call_is_captured_without_session_id():
    try:
        from mcp_types import (
            CLIENT_CAPABILITIES_META_KEY,
            LATEST_PROTOCOL_VERSION,
            PROTOCOL_VERSION_META_KEY,
        )
    except ImportError:
        pytest.skip("The installed MCP types do not expose the stateless protocol metadata")

    if LATEST_PROTOCOL_VERSION < _STATELESS_PROTOCOL_VERSION:
        pytest.skip(
            f"The installed MCP types predate the {_STATELESS_PROTOCOL_VERSION} protocol"
        )

    settings = get_settings()
    settings.providers.fastmcp.capture.allowed_headers = [
        "authorization",
        "x-integration-header",
        "mcp-protocol-version",
        "mcp-method",
        "mcp-name",
        "mcp-param-value",
    ]

    def echo(value: str) -> str:
        return f"echo:{value}"

    exporter = SpyExporter()
    server = FastMCP(
        name="aimonitor-fastmcp-stateless",
        middleware=[AIMonitorFastMCPMiddleware()],
    )
    server.tool(echo)
    app = server.http_app(transport="streamable-http", stateless_http=True)

    try:
        registry.start_workers()
        registry.register(exporter)

        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                response = await client.post(
                    "/mcp",
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "echo",
                            "arguments": {"value": "world"},
                            "_meta": {
                                PROTOCOL_VERSION_META_KEY: LATEST_PROTOCOL_VERSION,
                                CLIENT_CAPABILITIES_META_KEY: {},
                            },
                        },
                    },
                    headers={
                        "Authorization": "Bearer stateless-test-secret",
                        "X-Integration-Header": "captured",
                        "Accept": "application/json, text/event-stream",
                        "MCP-Protocol-Version": LATEST_PROTOCOL_VERSION,
                        "MCP-Method": "tools/call",
                        "MCP-Name": "echo",
                        "MCP-Param-value": "world",
                    },
                )

        assert response.status_code == 200
        assert response.headers.get("MCP-Session-Id") is None
        if registry._queue is not None:
            await registry._queue.join()

        tool_events = [
            event for event in exporter.events if isinstance(event, MCPToolsCallEvent)
        ]
        assert len(tool_events) == 1
        event = tool_events[0]
        assert event.tool_name == "echo"
        assert event.args == {"value": "world"}
        assert event.status == Status.SUCCESS
        captured_headers = {
            name.lower(): value for name, value in event.metadata["headers"].items()
        }
        assert captured_headers == {
            "authorization": "********",
            "x-integration-header": "captured",
            "mcp-protocol-version": LATEST_PROTOCOL_VERSION,
            "mcp-method": "tools/call",
            "mcp-name": "echo",
            "mcp-param-value": "world",
        }
    finally:
        await registry.shutdown()
