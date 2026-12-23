# Integrations

## FastMCP middleware

AIMonitor provides `AIMonitorFastMCPMiddleware` to observe MCP requests handled
by a FastMCP server. FastMCP 4.x is the primary target; FastMCP 3.x is supported
through the compatibility shim. FastMCP 2.x is not supported.

### Install

Install AIMonitor with its FastMCP extra:

```bash
pip install "ai-monitor-sdk[fastmcp]"
```

### Attach the middleware

Add the middleware to the FastMCP server and initialize AIMonitor as part of the
server lifespan. The example uses the file exporter; configure another enabled
exporter if preferred.

```python
from contextlib import asynccontextmanager

from fastmcp import FastMCP

from aimonitor.bootstrap import initialize_monitor, shutdown_monitor
from aimonitor.sdk.providers.fastmcp import AIMonitorFastMCPMiddleware


@asynccontextmanager
async def lifespan(server: FastMCP):
    await initialize_monitor("aimonitor.yaml")
    try:
        yield {}
    finally:
        await shutdown_monitor()


mcp = FastMCP(
    name="ExampleServer",
    middleware=[AIMonitorFastMCPMiddleware()],
    lifespan=lifespan,
)


@mcp.tool
def add(a: int, b: int) -> int:
    return a + b
```

`initialize_monitor` loads the configuration and starts enabled exporters.
`shutdown_monitor` runs when the FastMCP server lifespan ends, so queued events
can be flushed during shutdown.

### Configure event capture

FastMCP event categories and payload capture are opt-in. For example, this
configuration records tool operations and modern protocol discovery, while
leaving arguments, results, and headers out of events:

```yaml
exporters:
  file:
    enabled: true
    file_path: "./aimonitor-logs"

providers:
  fastmcp:
    events:
      tools: true
      discovery: true
    capture:
      arguments: false
      results: false
      headers: false
```

The event options are:

| Setting | Requests observed |
| --- | --- |
| `events.tools` | `tools/call`, `tools/list`, and `tools/describe` |
| `events.resources` | `resources/read` |
| `events.prompts` | `prompts/get` |
| `events.discovery` | FastMCP 4's stateless `server/discover` request |
| `events.notifications` | The legacy `initialize` handshake event |
| `events.other_notifications` | Other methods that do not match a category above |

All event options default to `false`. The `other_notifications` category is a
fallback and can also include unclassified requests, not only notifications.
FastMCP 4 supports both `server/discover` and the legacy `initialize` handshake.
FastMCP 3 does not dispatch the `on_discover` hook, so discovery events are only
available when using FastMCP 4.

Payload capture is configured independently of event selection:

| Setting | Captured data |
| --- | --- |
| `capture.arguments` | Tool or prompt arguments when available |
| `capture.results` | Tool-call results, tool-list metadata, and discovery results |
| `capture.headers` | Allowlisted HTTP headers |
| `capture.allowed_headers` | Header names eligible for capture; defaults to an empty list |

For example, to capture a request ID header:

```yaml
providers:
  fastmcp:
    capture:
      headers: true
      allowed_headers:
        - x-request-id
```

Header capture is available only for HTTP requests. Sensitive headers are
redacted even if included in the allowlist. Tool outputs, schemas, discovery data, and headers can contain private or
deployment-specific data, so enable only the capture options needed by your
application.
