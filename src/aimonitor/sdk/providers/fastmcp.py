from aimonitor.core.exceptions import (
    OptionalDependencyMissingError,
)
from aimonitor.core.event import (
    BaseMCPEvent,
    MCPMessageKind,
    Status,
    MCPToolsCallEvent,
    MCPGetPromptEvent,
    MCPReadResourceEvent,
    MCPToolsListEvent,
    MCPToolsDescribeEvent,
    MCPUnknownEvent,
    MCPInitializeEvent,
    MCPDiscoverEvent,
)
from aimonitor.utils.context import _mcp_message_context
from aimonitor.utils.security import redact_sensitive_data
from aimonitor.configs.config import get_settings
from aimonitor.core.registry import registry

from typing import Any, Sequence
from pydantic import BaseModel
import uuid
import time

try:
    from fastmcp.server.middleware import (
        CallNext,
        Middleware,
        MiddlewareContext,
    )
    from fastmcp.server.dependencies import get_http_headers
except ModuleNotFoundError as e:
    raise OptionalDependencyMissingError(e.name) from e


settings = get_settings()


def _jsonable_result(result: Any) -> Any:
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json", by_alias=True)
    return result


def _get_attribute(value: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(value, dict) and name in value:
            return value[name]
        try:
            return getattr(value, name)
        except AttributeError:
            continue
    return default


def _protocol_version(message: Any) -> str | None:
    params = _get_attribute(message, "params")
    for candidate in (message, params):
        version = _get_attribute(candidate, "protocol_version", "protocolVersion")
        if isinstance(version, str):
            return version

        metadata = _get_attribute(candidate, "meta", "_meta")
        if isinstance(metadata, BaseModel):
            metadata = _jsonable_result(metadata)
        if isinstance(metadata, dict):
            version = metadata.get(
                "io.modelcontextprotocol/protocolVersion"
            ) or metadata.get("protocol_version") or metadata.get("protocolVersion")
            if isinstance(version, str):
                return version
    return None


def _keep_allowed_headers(
    allowed_headers: list[str], headers: dict[str, str]
) -> dict[str, str]:
    allowed_names = {header.lower() for header in allowed_headers}
    return {
        name: value for name, value in headers.items()
        if name.lower() in allowed_names
    }


class AIMonitorFastMCPMiddleware(Middleware):

    def __init__(self) -> None:
        super().__init__()
        self.mcp_context = _mcp_message_context

    async def __call__(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        events = settings.providers.fastmcp.events
        match context.method:
            case "initialize":
                enabled = events.notifications
            case "server/discover":
                enabled = events.discovery
            case "tools/call" | "tools/list" | "tools/describe":
                enabled = events.tools
            case "resources/read":
                enabled = events.resources
            case "prompts/get":
                enabled = events.prompts
            case _:
                enabled = events.other_notifications

        if not enabled:
            return await call_next(context)
        return await super().__call__(context, call_next)

    async def on_message(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        timestamp = context.timestamp
        start_time = time.perf_counter()
        method = context.method
        event: BaseMCPEvent
        match method:
            # Pre 2025/11/25 stateless update
            # handshake not throught initialize, keep for backwards compatibility
            case "initialize":
                event = MCPInitializeEvent(timestamp=timestamp)
                event.operation_category = "handshake/discovery"
            case "server/discover":
                event = MCPDiscoverEvent(timestamp=timestamp)
                event.operation_category = "handshake/discovery"
            case "tools/call":
                event = MCPToolsCallEvent(timestamp=timestamp)
                event.operation_category = "tools"
            case "tools/list":
                event = MCPToolsListEvent(timestamp=timestamp)
                event.operation_category = "tools"
            case "resources/read":
                event = MCPReadResourceEvent(timestamp=timestamp)
                event.operation_category = "resources"
            case "prompts/get":
                event = MCPGetPromptEvent(timestamp=timestamp)
                event.operation_category = "prompts"
            case "tools/describe":
                event = MCPToolsDescribeEvent(timestamp=timestamp)
                event.operation_category = "tools"
            case _:
                event = MCPUnknownEvent(timestamp=timestamp)
                event.operation_category = "other"

        event.mcp_method = method
        event.protocolVersion = _protocol_version(context.message)
        event.message_kind = (
            MCPMessageKind.NOTIFICATION
            if context.type == "notification"
            else MCPMessageKind.REQUEST
        )
        token = self.mcp_context.set(event)
        try:
            result = await call_next(context)
            if isinstance(event, MCPToolsCallEvent):
                result_data = _jsonable_result(result)
                error = (
                    result_data.get("error")
                    if isinstance(result_data, dict)
                    else None
                )
                is_error = (
                    isinstance(result_data, dict)
                    and (
                        result_data.get("is_error")
                        or result_data.get("isError")
                    )
                )
                if error or is_error:
                    event.error = str(error or "Tool returned an error result")
                    event.status = Status.ERROR
                else:
                    event.error = ""
                    event.status = Status.SUCCESS
            return result
        except Exception as exc:
            if isinstance(event, MCPToolsCallEvent):
                event.error = str(exc)
                event.status = Status.FAILURE
            else:
                event.metadata["error"] = str(exc)
            raise
        finally:
            event.delta = time.perf_counter() - start_time
            try:
                await registry.dispatch(events=[event])
            finally:
                self.mcp_context.reset(token)

    async def on_initialize(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        """
        Observes the legacy initialize handshake.
        """
        mcp_context = self.mcp_context.get()
        if not isinstance(mcp_context, MCPInitializeEvent):
            raise RuntimeError("initialize middleware has no MCPInitializeEvent context")
        mcp_context.message_kind = MCPMessageKind.REQUEST
        mcp_context.mcp_method = context.method

        # No .set(), mcp_context is already a reference to all the chain
        # And is propagated to every function executed in the nesting
        result = await call_next(context)
        return result

    async def on_discover(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        result = await call_next(context)
        event = self.mcp_context.get()
        if not isinstance(event, MCPDiscoverEvent):
            raise RuntimeError("server/discover middleware has no MCPDiscoverEvent context")
        if settings.providers.fastmcp.capture.results:
            captured_result = _jsonable_result(result)
            event.result = (
                redact_sensitive_data(captured_result)
                if isinstance(captured_result, dict)
                else captured_result
            )
        return result

    async def on_request(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        """
        Catches headers, censors them, and populates them onto mcp message context
        """
        fastmcp_ctx = context.fastmcp_context
        mcp_context = self.mcp_context.get()
        mcp_context.message_kind = MCPMessageKind.REQUEST
        mcp_context.mcp_method = context.method
        if fastmcp_ctx:
            try:
                request_context = fastmcp_ctx.request_context
            except ValueError:
                request_context = None

            if mcp_context.protocolVersion is None:
                mcp_context.protocolVersion = _protocol_version(request_context)

            if request_context is not None:
                request_id = str(fastmcp_ctx.request_id)
                session_id = fastmcp_ctx.session_id or ""
            else:
                request_id = str(uuid.uuid4())
                session_id = ""

            mcp_context.id = request_id
            mcp_context.session_id = session_id
            metadata = mcp_context.metadata.copy()
            if settings.providers.fastmcp.capture.headers:
                headers = redact_sensitive_data(get_http_headers(include_all=True))
                metadata["headers"] = _keep_allowed_headers(
                    allowed_headers=settings.providers.fastmcp.capture.allowed_headers,
                    headers=headers,
                )
            mcp_context.metadata = metadata
        else:
            mcp_context.id = str(uuid.uuid4())

        # No .set(), mcp_context is already a reference to all the chain
        # And is propagated to every function executed in the nesting
        result = await call_next(context)
        return result

    async def on_call_tool(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        fastmcp_ctx = context.fastmcp_context
        event = self.mcp_context.get()
        if not isinstance(event, MCPToolsCallEvent):
            raise RuntimeError("tools/call middleware has no MCPToolsCallEvent context")
        event.tool_name = context.message.name
        event.operation_category = "tools"

        if fastmcp_ctx:
            tool = await fastmcp_ctx.fastmcp.get_tool(context.message.name)
            if tool:
                mcp_tool = tool.to_mcp_tool()
                event.metadata.update(
                    {
                        "input_schema": _get_attribute(
                            mcp_tool, "input_schema", "inputSchema"
                        ),
                        "output_schema": _get_attribute(
                            mcp_tool, "output_schema", "outputSchema"
                        ),
                        "description": _get_attribute(mcp_tool, "description"),
                    }
                )

        arguments = context.message.arguments
        if settings.providers.fastmcp.capture.arguments and arguments is not None:
            event.args = redact_sensitive_data(arguments)

        result = await call_next(context)
        if settings.providers.fastmcp.capture.results:
            captured_result = _jsonable_result(result)
            event.result = (
                redact_sensitive_data(captured_result)
                if isinstance(captured_result, dict)
                else captured_result
            )
        return result

    async def on_list_tools(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Sequence[Any]],
    ) -> Sequence[Any]:
        event = self.mcp_context.get()
        if not isinstance(event, MCPToolsListEvent):
            raise RuntimeError("tools/list middleware has no MCPToolsListEvent context")
        event.operation_category = "tools"
        tools = await super().on_list_tools(context, call_next)
        event.total_num_tools = len(tools)
        if settings.providers.fastmcp.capture.results:
            event.list_tools = [
                {
                    "name": _get_attribute(tool, "key", "name", default=""),
                    "description": _get_attribute(tool, "description") or "",
                    "input_schema": _get_attribute(
                        tool, "parameters", "input_schema", "inputSchema", default={}
                    ),
                    "output_schema": _get_attribute(
                        tool, "output_schema", "outputSchema", default={}
                    ) or {},
                }
                for tool in tools
            ]
        return tools

    async def on_read_resource(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        event = self.mcp_context.get()
        if not isinstance(event, MCPReadResourceEvent):
            raise RuntimeError(
                "resources/read middleware has no MCPReadResourceEvent context"
            )

        event.operation_category = "resources"
        event.uri = context.message.uri
        fastmcp_ctx = context.fastmcp_context
        if fastmcp_ctx is not None:
            resource = await fastmcp_ctx.fastmcp.get_resource(event.uri)
            if resource is not None:
                event.name = _get_attribute(resource, "name", default="")
                event.description = _get_attribute(resource, "description")
                event.mime_type = _get_attribute(
                    resource, "mime_type", "mimeType"
                )

        result = await super().on_read_resource(context, call_next)
        event.size = sum(
            len(content.content.encode("utf-8"))
            if isinstance(content.content, str)
            else len(content.content)
            for content in result.contents
        )
        if event.mime_type is None:
            event.mime_type = next(
                (content.mime_type for content in result.contents if content.mime_type),
                None,
            )
        return result

    async def on_get_prompt(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        event = self.mcp_context.get()
        if not isinstance(event, MCPGetPromptEvent):
            raise RuntimeError("prompts/get middleware has no MCPGetPromptEvent context")

        event.operation_category = "prompts"
        event.name = context.message.name
        arguments = context.message.arguments
        if settings.providers.fastmcp.capture.arguments and arguments is not None:
            event.arguments = redact_sensitive_data(arguments)

        fastmcp_ctx = context.fastmcp_context
        if fastmcp_ctx is not None:
            prompt = await fastmcp_ctx.fastmcp.get_prompt(event.name)
            if prompt is not None:
                event.title = prompt.title
                event.description = prompt.description

        result = await super().on_get_prompt(context, call_next)
        if event.description is None:
            event.description = result.description
        return result


