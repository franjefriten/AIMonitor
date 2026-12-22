from fastmcp.server.middleware.middleware import CallNext, MiddlewareContext
from fastmcp.tools.base import Tool
from mcp_types import ListToolsRequest

from aimonitor.core.exceptions import OptionalDependencyMissingError
from aimonitor.core.event import MCPToolsCallEvent, MCPMessageKind, Status
from aimonitor.utils.context import _mcp_message_context
from aimonitor.utils.security import redact_sensitive_data
from aimonitor.configs.config import get_settings
from aimonitor.core.registry import registry

from collections.abc import Awaitable, Callable
from typing import Any, Sequence
from pydantic import BaseModel
import uuid
import time

try:
    from fastmcp.server.middleware import (
        Middleware,
        MiddlewareContext,
    )
    from fastmcp.server.dependencies import get_http_headers
except ModuleNotFoundError as e:
    raise OptionalDependencyMissingError(e.name) from e


settings = get_settings()
_CallNext = Callable[[MiddlewareContext[Any]], Awaitable[Any]]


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

    async def on_message(
        self,
        context: MiddlewareContext[Any],
        call_next: _CallNext,
    ) -> Any:
        timestamp = context.timestamp
        start_time = time.perf_counter()
        event = MCPToolsCallEvent(
            timestamp=timestamp,
        )
        token = self.mcp_context.set(event)
        # use try/except/finally
        # on finally reset token since it went through all the dependency tree
        try:
            result = await call_next(context)
            if isinstance(result, dict) and result.get("error", None):
                event.error = str(result["error"])
                event.status = Status.ERROR
            else:
                event.error = ""
                event.status = Status.SUCCESS
        except Exception as exc:
            event.error = str(exc)
            event.status = Status.FAILURE
            raise
        finally:
            end_time = time.perf_counter()
            event.delta = abs(end_time-start_time)
            # emit MCPToolsCallEvent here
            await registry.dispatch(events=[event])
            self.mcp_context.reset(token)
        return result

    async def on_request(
        self,
        context: MiddlewareContext[Any],
        call_next: _CallNext,
    ) -> Any:
        """
        Catches headers, censors them, and populates them onto mcp message context
        """
        fastmcp_ctx = context.fastmcp_context
        mcp_context = self.mcp_context.get()
        mcp_context.message_kind = MCPMessageKind.REQUEST
        mcp_context.mcp_method = context.message.method
        if fastmcp_ctx:
            try:
                request_context = fastmcp_ctx.request_context
            except ValueError:
                request_context = None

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
        call_next: _CallNext,
    ) -> Any:
        fastmcp_ctx = context.fastmcp_context
        event = self.mcp_context.get()
        event.tool_name = context.message.name
        event.operation_category = "tools"

        if fastmcp_ctx:
            tool = await fastmcp_ctx.fastmcp.get_tool(context.message.name)
            if tool:
                mcp_tool = tool.to_mcp_tool()
                event.metadata.update(
                    {
                        "input_schema": getattr(
                            mcp_tool,
                            "input_schema",
                            getattr(mcp_tool, "inputSchema", None),
                        ),
                        "output_schema": getattr(
                            mcp_tool,
                            "output_schema",
                            getattr(mcp_tool, "outputSchema", None),
                        ),
                        "description": mcp_tool.description,
                    }
                )

        arguments = context.message.arguments
        if settings.providers.fastmcp.capture.arguments and arguments is not None:
            event.args = redact_sensitive_data(arguments)

        result = await call_next(context)
        if settings.providers.fastmcp.capture.results:
            captured_result = (
                result.model_dump(mode="json")
                if isinstance(result, BaseModel)
                else result
            )
            event.result = (
                redact_sensitive_data(captured_result)
                if isinstance(captured_result, dict)
                else captured_result
            )
        return result


    async def on_list_tools(
            self, 
            context: MiddlewareContext[ListToolsRequest], call_next: CallNext[ListToolsRequest, Sequence[Tool]]
        ) -> Sequence[Tool]:
        event = self.mcp_context.get()
        event.operation_category = "tools"
        return await super().on_list_tools(context, call_next)