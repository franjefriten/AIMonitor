from contextvars import ContextVar
from aimonitor.core.trace import Trace
from aimonitor.core.event import MCPToolsCallEvent

_trace_context: ContextVar[Trace] = ContextVar("span_context", default=Trace())
_mcp_message_context: ContextVar[MCPToolsCallEvent] = ContextVar("mcp_context", default=MCPToolsCallEvent())