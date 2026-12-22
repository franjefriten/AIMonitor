from contextvars import ContextVar
from aimonitor.core.trace import Trace
from aimonitor.core.event import BaseMCPEvent

_trace_context: ContextVar[Trace] = ContextVar("span_context", default=Trace())
_mcp_message_context: ContextVar[BaseMCPEvent] = ContextVar("mcp_context")