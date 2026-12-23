# Phase 4: Framework Compatibility Adapters

## Purpose

This report describes the methodology for adding optional AIMonitor
integrations for FastMCP, LangChain, smolagents and the official
`a2a-sdk`. It follows the general [roadmap](./roadmap.md) sections 4 and 7.

The result must keep the core package framework-agnostic:

- Optional dependencies may be imported only by integration modules.
- Integration failures must never change the host application's result.
- Integration events must enter AIMonitor through `ObservabilityAPI` and
  `ExporterRegistry.dispatch()`.
- Adapters must not create queues, exporters or a second health model.
- Sensitive inputs and outputs are disabled or redacted before dispatch.
- Adapters preserve framework objects, typed results and original exceptions.

Research state: 21 December 2026. Package and API versions must be rechecked
before releasing a compatibility range.

## Compatibility targets

| Integration | Initial target | Preferred mechanism | Primary API risk |
| --- | --- | --- | --- |
| FastMCP | >=3.0,<5.0; 4.x primary, 3.x compatibility; 2.x unsupported | Native `Middleware` | Hook and request-context changes |
| LangChain | Current `langchain-core` callback API; CI matrix | `BaseCallbackHandler` | Parent/child runs and streaming |
| smolagents | >=1.6.0; verify current telemetry extras | OpenTelemetry/OpenInference | Span semantics vary by version |
| Official A2A SDK | 1.0 protocol plus SDK 0.3 compatibility | Client interceptors plus server request handlers | 0.3/1.0 migration and transport differences |

FastMCP 4.x is the primary middleware target, with a compatibility shim for
FastMCP 3.x. FastMCP 2.x is outside the supported range; the optional dependency
is constrained to `fastmcp>=3.0,<5.0`. The broader ecosystem also includes
LangChain callback handlers in `langchain_core`, an official smolagents
OpenInference/OpenTelemetry instrumentor, and official `a2a-sdk` support for
protocol 1.0 and 0.3 compatibility.

## Common integration contract

Framework adapters translate their lifecycle data into a framework-neutral run
model. It should include:

- `run_id`, `trace_id`, `span_id` and `parent_id`;
- framework name and operation name;
- agent, session, tenant and policy identifiers when available;
- start/end time and monotonic duration;
- status, error type, cancellation and retry metadata;
- model, provider, tool, resource or retriever identifiers;
- token usage only when the framework reports it;
- capture/redaction policy and payload size.

Recommended operation names are `agent.run`, `agent.step`, `tool.execute`,
`llm.invoke`, `chain.run`, `retriever.query`, `mcp.tool`,
`a2a.request`, `a2a.task`, `a2a.message`, `a2a.artifact` and `a2a.status`.

`contextvars` should propagate the current AIMonitor span across async tasks.
When a framework supplies `run_id`, `task_id`, `trace_id` or `parent_run_id`,
preserve it as source metadata rather than replacing it. Generate AIMonitor IDs
only where the framework exposes no identifier.

Every adapter should implement `instrument()` and `uninstrument()` lifecycle
methods. `instrument()` must be idempotent and `uninstrument()` must leave no
callback or span processor registered.

```mermaid
flowchart LR
    A[Framework lifecycle hook] --> B[Versioned adapter]
    B --> C[Redaction and capture policy]
    C --> D[Framework-neutral event]
    D --> E[ObservabilityAPI]
    E --> F[ExporterRegistry]
    F --> G[Configured exporters]
```

## FastMCP

### Research findings

FastMCP middleware forms a bidirectional pipeline: the first-added middleware
is first on entry and last on exit. `call_next(context)` continues the chain and
omitting it rejects or stops the operation.

The hook hierarchy is:

```mermaid
flowchart TD
    A[on_message] --> B[on_request]
    B --> C[on_call_tool]
    A --> D[on_notification]
```

Relevant hook levels are:

| Level | Hook | Use |
| --- | --- | --- |
| Message | `on_message` | Every request and notification |
| Type | `on_request`, `on_notification` | Response requests vs fire-and-forget traffic |
| Operation | `on_call_tool`, `on_read_resource`, `on_get_prompt` | Tool, resource and prompt operations |

FastMCP 4.0.0 documents dispatch in the SDK middleware layer. Its `on_message`,
`on_request` and `on_notification` hooks observe malformed/unroutable requests,
cancellations and notifications that do not reach an operation hook. Operation
hooks fire once and continue to receive typed component results. Tool exceptions
propagate through the operation, request and message hooks.

Multi-round or elicitation tools can perform multiple complete middleware
rounds. A round that asks for input returns an `InputRequiredToolResult` and
must not be classified as an error. The adapter should correlate rounds without
assuming that every tool call has exactly one terminal result.

### Compatibility policy

FastMCP 4.x is the primary target; FastMCP 3.x is supported through the
compatibility shim, and FastMCP 2.x is not supported. FastMCP 4 middleware can
expose typed request parameters whose `meta` is empty while the request-level
metadata and negotiated protocol version are available from
`context.fastmcp_context.request_context`. The adapter therefore falls back to
the request context when the message itself has no protocol version. Legacy
`initialize` requests continue to supply their version through message params.
FastMCP 4 also provides `on_discover` for the stateless `server/discover`
request; FastMCP 3.x does not dispatch that hook. The adapter records discovery
only when its dedicated `events.discovery` setting is enabled and captures the
response only when result capture is enabled.

The focused middleware suite passes on FastMCP 3.0.0 (8 passed, 3 skipped),
FastMCP 3.4.17 (8 passed, 3 skipped), and FastMCP 4.2.10 (11 passed). Stateless
protocol and discovery tests use `pytest.mark.skipif` when the protocol version
or FastMCP hook is unavailable. On 4.2.10, integration tests verify stateless
tool calls and `server/discover`, including protocol-version capture and the
absence of a session ID.

### Pre-process

Pre-process responsibilities are authentication, authorization, rate limiting,
request logging and timing setup. The adapter should:

- measure with `time.perf_counter()` and record wall-clock duration;
- optionally collect process CPU time with `time.process_time()`;
- avoid logging raw headers or authorization values;
- extract only safe HTTP/request metadata on HTTP transports;
- obtain IP, origin, request ID and session ID only when the active FastMCP
  APIs expose them.

For HTTP request access, the reported FastMCP Python API exposes
`fastmcp.server.dependencies.get_http_request()` and request context fields.
Implement through public APIs rather than ASGI internals. The adapter must handle
stdio, where HTTP request data does not exist.

### Post-process

Post-process responsibilities are timing, result metadata and error
classification. Preserve the original `ToolResult` or other typed result. Catch
only to classify and re-raise the same exception instance or original exception
type. Monitoring code must not modify application results.

Classify outcomes as:

- `success`: the operation completed normally;
- `error`: the framework returned an error result or explicit tool error;
- `failure`: the call raised or monitoring could not classify the result;
- `warning`/`cancelled`: only when the framework exposes that distinction;
- `unknown`: malformed or unroutable traffic without a terminal result.

Do not classify every exception as a tool failure: transport, validation,
authentication and application exceptions are distinct failure categories.

### Implementation

```python
from fastmcp.server.middleware import Middleware

class AIMonitorMiddleware(Middleware):
    async def on_message(self, context, call_next):
        started = time.perf_counter()
        try:
            result = await call_next(context)
            return result
        except Exception as exc:
            await emit_safe(context, exc=exc)
            raise
        finally:
            await emit_safe(context, delta=time.perf_counter() - started)

    async def on_call_tool(self, context, call_next):
        return await record_tool_call(context, call_next)
```

The example is deliberately small. The real implementation should avoid duplicate
events: emit a tool event in `on_call_tool`, and use `on_message` only for
non-operation traffic or timing that cannot be duplicated.

### FastMCP tests

Cover success, tool exception, validation failure, authentication rejection,
cancellation, notification, legacy initialization, stateless discovery,
malformed request, resource and prompt operations, mounted servers, HTTP and
stdio contexts, multi-round input, nested calls, typed-result preservation and
duplicate instrumentation.

## LangChain

### Research findings

LangChain Python callback handlers expose chain, LLM/chat-model, tool, agent,
retriever and custom event start/end/error callbacks in
`langchain_core.callbacks.BaseCallbackHandler`. `run_inline=True` is useful for
tests or low-latency paths because it executes callback methods in-line instead
of scheduling them in a background thread. `raise_error` is not an appropriate
default for AIMonitor: callbacks must isolate application failures.

The callback contract varies across LangChain major/minor releases. The adapter
must adapt to its installed version, test exact callback signatures and make
optional fields available only when present.

### Correlation

Preserve `run_id` and `parent_run_id`. Use callback start methods to create a
run context and end/error methods to close it. `on_*_end` callbacks can arrive
more than once for a streamed or retried run, so deduplicate by:

`(framework, run_id, operation, terminal_kind)`.

A terminal run should emit once, while streaming token/chunk callbacks should
update or supplement the run rather than creating duplicate terminal events.
LangChain usage metadata should be consumed when present; AIMonitor must not
estimate missing token counts.

### Capture and usage

Capture provider/model from available invocation parameters or response metadata.
Do not assume the key name or structure across providers. Preserve:

- input/output token counts;
- cached and reasoning token counts when available;
- finish reason;
- provider request ID;
- model and operation;
- cost only from an authoritative source.

Inputs, outputs, prompts and retrieved documents require explicit opt-in.
Truncate and redact before constructing AIMonitor events.

### LangChain tests

Cover nested chains, agents, model success/failure, chat models, tools,
retrievers, streaming, retries, callbacks in background and inline modes,
usage metadata variants, missing usage, parent/child IDs, callback exceptions
and duplicate terminal callbacks.

## smolagents

### Research findings

smolagents documents OpenTelemetry instrumentation with the OpenInference
`SmolagentsInstrumentor`. The official instrumentation path is preferred over
private monkey-patches or callbacks. It can observe agent runs, managed agents,
model calls and tool calls when the installed instrumentor exposes them.

The initial implementation should configure or consume a tracer provider and
translate OpenInference/OpenTelemetry spans into AIMonitor events. It should not
replace the application's provider or exporter. If AIMonitor already provides an
OTLP exporter, avoid configuring a second pipeline that duplicates or conflicts
with its provider.

Native smolagents callbacks can be considered only after stable public lifecycle
APIs are proven. Version-specific private internals are out of scope.

### Translation

Translate spans by stable OpenInference semantic-convention attributes where
available. Use span kind, operation name and agent/step/tool attributes to select
the AIMonitor operation. Reconstruct parent/child relationships from
`trace_id`, `span_id` and `parent_span_id`; do not invent run IDs if the source
span lacks them.

Record missing model usage explicitly. Do not estimate usage from text length or
provider-specific response fields without a documented extraction rule.

### smolagents tests

Cover a single agent run, managed agents, code-agent steps, tool-calling agent
steps, tool/model errors, multi-step traces, missing usage, nested spans and
coexistence with an application-provided tracer provider.

## Official A2A SDK

The first A2A scope is the official `a2a-project/a2a-python` package. Alternative
implementations such as `fastA2A` remain out of scope.

### SDK boundary

The SDK exposes client interceptors for outbound requests and server request
handlers for inbound traffic. Public client APIs include `ClientFactory`,
`Client`, `BaseClient`, `send_message()`, `subscribe()` and task operations.
Server APIs include request handlers for send, stream, subscribe, get, cancel
and notification operations.

For a first release, support protocol 1.0 as well as 0.3 compatibility only
where a2a-sdk publishes that compatibility. Verify JSON-RPC, HTTP+JSON/REST and
gRPC separately. Do not advertise transport support until each transport passes
conformance tests.

### Event model

A2A events should be distinct from `MCPToolsCallEvent` and generic framework runs:

- `a2a.request`;
- `a2a.task`;
- `a2a.message`;
- `a2a.artifact`;
- `a2a.status`;
- `a2a.delegation`.

Capture source/target agent identity, task ID, context ID, message ID, agent-card
or capability reference, protocol version, transport, operation, task status,
duration, error/cancellation type and artifact metadata.

Preserve SDK identifiers and standard distributed-tracing context where the
transport allows it. Correlate locally when remote propagation is unavailable.

### Client and server integration

Client interceptors are suitable for outbound logging, tracing and credential
context, but must not mutate payloads unless explicitly designed to do so.
Server instrumentation belongs in a public request handler or transport
adapter. It must observe task state transitions without modifying the SDK state
machine.

Streaming should create one correlated task plus ordered message, status and
artifact updates. Emit exactly one terminal event for completed, failed,
cancelled or timed-out tasks. Partial stream loss must remain visible rather
than becoming a false success.

### Privacy and governance

Do not capture complete messages or artifact content by default. Capture IDs,
status, timing, size and safe metadata. Full capture must be opt-in, bounded,
redacted and limited by maximum payload size.

Governance fields should include source/target agent, trust boundary, delegation
depth, allowed capability, data classification, tenant/policy ID and cross-agent
payload policy. Use hashes or references for payloads that cannot cross trust
boundaries.

### A2A tests

Build an in-memory transport. Test successful send/stream, remote/local
validation and transport errors, retries, cancellation, timeout, partial stream
failure, artifacts, delegation, 0.3 compatibility, 1.0 protocol behavior,
sensitive redaction, trace/task correlation and duplicate instrumentation.

## Shared failure policy

Monitoring must be best-effort:

- Capture failures are logged and counted separately.
- Callback/middleware exceptions never escape into the host application.
- `dispatch()` receives only valid AIMonitor event models.
- Queue failure and exporter failure follow existing registry semantics.
- Cancellation is terminal only when the framework reports it.
- No adapter retries application operations.
- No adapter owns exporter lifecycle or health.

Add a per-adapter health metric/counter only to existing SDK observability,
never as a separate readiness model.

## Packaging and configuration

Suggested optional dependencies:

```toml
[project.optional-dependencies]
fastmcp = ["fastmcp>=2.9,<5"]
langchain = ["langchain-core>=0.3"]
smolagents = ["smolagents>=1.6", "openinference-instrumentation-smolagents"]
a2a = ["a2a-sdk>=1.0"]
```

Only retain a lower bound after successful CI compatibility tests. Extra names
and versions must match the final packaging matrix.

Suggested provider configuration:

```yaml
providers:
  fastmcp:
    enabled: true
    events:
      tools: true
      resources: true
      prompts: true
      notifications: false
      other_requests: true
    capture:
      arguments: false
      results: false
      headers: false
      allowed_headers: []
    max_payload_bytes: 65536

  langchain:
    enabled: false
    capture_inputs: false
    capture_outputs: false
    capture_prompts: false
    capture_usage: true
    max_payload_bytes: 65536

  smolagents:
    enabled: false
    capture_inputs: false
    capture_outputs: false
    capture_usage: true
    max_payload_bytes: 65536

  a2a:
    enabled: false
    capture_messages: false
    capture_artifacts: false
    capture_usage: true
    max_payload_bytes: 65536
```

Each provider owns only its enabled state and provider-specific capture policy.
Shared validation and redaction settings should remain in the existing AIMonitor
configuration models. The existing sensitive-key redaction policy must run
before every provider event reaches the registry dispatch. Capture limits must be
validated and documented rather than silently clamped.

### FastMCP configuration semantics

The example is a proposed configuration, not an implemented setting.
`enabled` controls the provider as a whole; setting it to `false` disables all
FastMCP events regardless of the other options.

`events` selects **what to observe**, independently of the FastMCP hooks used:

- `tools`, `resources` and `prompts` select their respective operation events.
- `notifications` selects notifications, which do not expect responses.
- `discovery` selects the FastMCP 4 `server/discover` request used by stateless
  clients. It is distinct from legacy `initialize` and defaults to disabled.
- `other_requests` selects requests outside those operation categories and
  requests that fail before an enabled operation can be reached, such as a
  validation failure. Coverage depends on the FastMCP version.

An enabled operation produces one operation event per request, not separate
message, request and operation events. A disabled operation must not generate
an `other_requests` event as a fallback. Notifications are controlled only by
`notifications`. Multi-round operations consist of separate requests; correlation
across rounds is a separate concern.

`capture` selects **which optional data to include** in events already selected:

- `arguments`: tool and prompt arguments when available.
- `results`: tool results, resource contents and prompt messages when available.
- `headers`: HTTP headers, only when explicitly enabled and available.
- `allowed_headers`: explicit, case-insensitive header-name allowlist; an empty
  list captures no headers. Never capture sensitive headers, even if allowlisted.

Capturing arguments or results can expose sensitive free text; key-based
redaction alone cannot guarantee its safety. Captured values must be filtered and
redacted before dispatch. `max_payload_bytes` bounds the encoded captured
payload for each event, including captured headers; it must be a positive
integer. The implementation must document how it truncates oversized content
without altering application inputs or results. Event selection does not enable
payload capture, and capture settings do not enable event categories.

## Implementation order

1. Add and test a framework-neutral run event/context contract.
2. Implement FastMCP middleware around `on_call_tool` and safe message coverage.
3. Implement LangChain callbacks and parent/child deduplication.
4. Implement smolagents through OpenTelemetry/OpenInference.
5. Implement official a2a-sdk client/server adapters and streaming tests.
6. Add optional extras, import checks and documentation examples.
7. Run minimum/maximum supported package matrices and scheduled compatibility
   jobs.

## Exit criteria

- `import aimonitor` succeeds without framework dependencies.
- Each adapter preserves return values and exceptions.
- Every event has source and correlation metadata.
- Redaction and payload limits are enforced and tested.
- Streaming and multi-round operations emit exactly one terminal outcome.
- Nested parent/child runs are correlated without duplicate terminal events.
- Callback, middleware and instrumentation failures never break applications.
- Minimum and maximum supported package versions pass in CI.
- Supported features and known limitations are documented for each integration.

## Official sources

- [FastMCP Middleware documentation](https://gofastmcp.com/docs/servers/middleware)
- [MCP 2026 Discovery method](https://modelcontextprotocol.io/specification/2026-07-28/server/discover)
- [FastMCP Python Context API](https://gofastmcp.com/docs/python-sdk/fastmcp-server-context)
- [LangChain `BaseCallbackHandler` reference](https://reference.langchain.com/python/langchain-core/callbacks/base/BaseCallbackHandler)
- [LangChain callback source](https://github.com/langchain-ai/langchain/blob/master/libs/core/langchain_core/callbacks/base.py)
- [smolagents OpenTelemetry tutorial](https://huggingface.co/docs/smolagents/v1.22.0/en/tutorials/inspect_runs)
- [smolagents telemetry source documentation](https://github.com/huggingface/smolagents/blob/main/docs/source/en/tutorials/inspect_runs.md)
- [Official A2A Python SDK](https://a2aproject.github.io/a2a-python/)
- [A2A Python API reference](https://a2a-protocol.org/dev/sdk/python/api/a2a.html)
- [A2A server request handlers](https://a2a-protocol.org/v1.0.0/sdk/python/api/a2a.server.request_handlers.request_handler.html)
- [A2A SDK compatibility matrix](https://a2aproject.github.io/a2a-python/#-compatibility)
