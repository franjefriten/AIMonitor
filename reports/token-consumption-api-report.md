# Token Consumption API Contract

## Purpose

This report defines the contract for recording token consumption across LLM providers in AIMonitor.

The contract follows these principles:

- The public API must be small and easy to use.
- The API must not depend on a specific LLM provider SDK.
- It must preserve provider-specific information that cannot be represented by the common fields.
- It must integrate with the existing `BaseSignal` model, `ObservabilityAPI`, exporter registry, tracing context, and tracking settings.

This is an API contract for an incremental implementation. It does not require
the SDK to wrap or replace a provider client.

## Signal model

A new `LLMEvent` signal will represent one completed or failed non-streaming LLM
call. A separate `LLMStreamingEvent` signal will represent one completed or
failed streaming call and inherit the common usage fields from `LLMEvent`.

`LLMEvent` will inherit from `BaseSignal` and use `SignalType.LLM_CALL`.
`LLMStreamingEvent` will inherit from `LLMEvent` and use
`SignalType.LLM_STREAMING_CALL`. Their identifiers will follow the existing
signal convention and be generated as `llm_call-<uuid>` and
`llm_streaming_call-<uuid>`, respectively.

The streaming subclass distinguishes streaming calls at the model and signal
levels while sharing the same normalized usage contract. It does not require
provider-specific fields in the common model; provider-only data remains in
`metadata`.

### Required fields

| Field | Type | Description |
|---|---|---|
| `provider` | `str` | Provider name, such as `openai` or `anthropic`. |
| `model` | `str` | Model identifier reported or selected by the caller. |
| `input_tokens` | `int` | Number of input or prompt tokens. |
| `output_tokens` | `int` | Number of output or completion tokens. |
| `total_tokens` | `int` | Total tokens consumed by the call. |
| `status` | `Status` | Call result: `success`, `error`, `failure`, or `warning`. |
| `operation` | `str` | Logical operation, such as `chat_completion`, `response`, or `embedding`. |
| `latency_seconds` | `float` | End-to-end call duration in seconds. |

The inherited fields provide `timestamp`, `metadata`, `environment`, `hostname`,
`version`, and `id`.

### Optional fields

| Field | Type | Description |
|---|---|---|
| `cached_input_tokens` | `int \| None` | Input tokens served from cache, when reported. |
| `reasoning_output_tokens` | `int \| None` | Reasoning or thinking tokens, when reported separately. |
| `finish_reason` | `str \| None` | Normalized provider finish reason. |
| `provider_request_id` | `str \| None` | Identifier returned by the provider. |
| `cost_usd` | `float \| None` | Calculated or provider-reported cost in USD. |
| `credential_hint` | `str \| None` | Non-secret identifier derived from the provider credential. |
| `resource_hint` | `str \| None` | Non-secret hint identifying the subscription, project, deployment, or Azure resource. |

Provider-specific values that do not have a common field must be placed in
`metadata`. This includes values such as `reasoning_effort`, provider response
headers, cache details, or provider-specific finish details.

Prompts, responses, API keys, and credentials must not be stored in the event
by default. Existing sensitive-field redaction rules must also apply to
`metadata`.

Credential and resource values must be transformed into safe hints before
creating the event. Sensitive portions must be replaced with `*`, while a short
prefix or suffix may remain only when it helps identify the resource later.
For example:

```text
credential_hint: "sk-****1234"
resource_hint: "subscription-prod-****west"
```

The full API key, secret, access token, connection string, subscription ID,
project identifier, deployment credential, or other credential-bearing value
must never appear in an event or its metadata. If no safe hint can be produced,
both hint fields must remain `None`; it is preferable to lose attribution than
to expose a credential.

Because provider SDKs are often configured outside AIMonitor, applications may
pass an already derived hint. AIMonitor must not attempt to recover credentials
from SDK internals or environment variables automatically.

### Validation rules

- Token counts must be non-negative integers.
- `latency_seconds` must be non-negative.
- `cost_usd` must be non-negative when present.
- `total_tokens` must equal `input_tokens + output_tokens` for calls where both
  values are available.
- If a provider does not report `total_tokens`, AIMonitor may calculate it from
  input and output tokens.
- If a provider reports only a subset of token counts, missing values must be
  represented as `None` or calculated only when this is unambiguous.
- Unknown provider or model values must remain strings; AIMonitor must not
  reject a call solely because provider SDK enums change.

## Public API

`LLMEvent` will be exposed through the existing `monitor` singleton.

### Direct recording

Callers may explicitly construct and dispatch an event:

```python
await monitor.record_llm_call(
    provider="openai",
    model="gpt-4.1",
    input_tokens=120,
    output_tokens=45,
    total_tokens=165,
    operation="response",
)
```

This method is useful when the caller already has provider usage data or does
not use a context manager. It must create the event, apply configured tracking
rules, and dispatch it through `registry.dispatch(...)`.

If `tracking.track_mcptools` is disabled, the method must not dispatch an event.
It should return `None`, consistently with the existing public event methods.

### Asynchronous context manager

A provider call can be measured and recorded automatically:

```python
async with monitor.allm_call(
    provider="openai",
    model="gpt-4.1",
    operation="response",
) as call:
    response = await openai_client.responses.create(...)
    call.record_usage(response)
```

`allm_call` must:

- Measure execution time.
- Mark the event as `success` when the body exits normally.
- Mark the event as `failure` when an exception escapes.
- Dispatch the event on exit unless event tracking is disabled.
- Re-raise exceptions unless `capture_exceptions=True`.

The context object must expose `record_usage(...)` for provider response data
and `set_status(...)` or `register_error(...)` for application-level outcomes.
The event's own `id` is the call identifier and can be used as `llm_call_id` by
related `ToolEvent` instances. A non-streaming `LLMEvent` does not have a
`trace_id`.
Provider parsing belongs in the context object or an optional adapter, not in
the registry or exporter implementations.

### Synchronous context manager

The corresponding synchronous API follows the existing `span` naming pattern:

```python
with monitor.llm_call(
    provider="anthropic",
    model="claude-sonnet",
    operation="messages",
) as call:
    response = anthropic_client.messages.create(...)
    call.record_usage(response)
```

`llm_call` must provide equivalent behavior and use `registry.sync_dispatch(...)`
when necessary. Both context managers should share event construction and
validation logic to avoid behavioral differences.

## Streaming calls

A streaming call must produce one `LLMStreamingEvent` for the complete call, when final
usage information is available. This keeps the event model consistent and avoids
one signal per transport chunk.

```python
async with monitor.allm_stream(
    provider="openai",
    model="gpt-4.1",
    operation="response",
) as call:
    async for chunk in stream:
        call.record_stream_chunk(chunk)
```

`allm_stream` must:

- Generate one `trace_id` for the streaming call and store it on its
  `LLMStreamingEvent`.
- Track duration from context entry to context exit.
- Accept chunks incrementally without dispatching a partial usage event for each
  chunk.
- Merge usage fields when the provider exposes usage only on the final chunk or
  response.
- Count streamed chunks for diagnostic purposes if needed.
- Dispatch one final `LLMStreamingEvent` when the stream exits successfully or
  unsuccessfully.
- Preserve partial usage if a stream fails after usage information is available.

`LLMStreamingEvent` inherits the common fields and validation rules of
`LLMEvent`; it exists as a distinct event model so exporters and consumers can
identify streaming calls without inferring the mode from metadata. It adds the
`trace_id` field; this field belongs only to `LLMStreamingEvent`, not `LLMEvent`.

Streaming execution should not derive `trace_id` from a chunk payload or encode
provider objects. AIMonitor must generate the identifier when the streaming
context starts. Non-streaming LLM calls do not create or require a `trace_id`.

## Provider adapters

Provider SDK usage objects do not share a stable format. To avoid wrapping SDK
types, the implementation may add a small adapter protocol:

```python
class LLMEventAdapter(Protocol):
    def extract(self, response: Any) -> dict[str, Any]:
        ...
```

The adapter contract is intentionally tolerant:

- It receives a provider response and extracts normalized fields.
- It does not execute the LLM call.
- It does not create or dispatch AIMonitor events.
- It returns only fields it can extract; missing fields are omitted.
- Provider SDK dependencies should remain optional.
- Unknown response shapes must not prevent the LLM call or AIMonitor dispatch
  when tracking is best-effort.

Adapters may initially be external integrations or simple built-in helpers.
OpenAI and Anthropic support should not be added as provider-specific branches
inside `ObservabilityAPI`, the registry, or the exporters.

### Typical provider fields

This section summarizes common provider-specific values. It is a starting set,
not a provider compatibility matrix. Provider-only fields should be copied into
`metadata` unless they are promoted to a common field by the `LLMEvent` contract.

| Provider or call type | Typical fields | Metadata examples |
|---|---|---|
| OpenAI chat or Responses API | Input, output, cached input, reasoning output, finish reason, request ID | `reasoning_effort`, `service_tier`, `response_model`, cache details |
| Anthropic Messages API | Input, output, cache creation, cache read, stop reason, request ID | `cache_creation_type`, `stop_sequence`, `thinking_type` |
| Azure OpenAI or Azure AI Foundry | Input, output, deployment, endpoint region, request ID | `deployment`, `api_version`, `azure_region`, `resource_hint` |
| Embeddings APIs | Input tokens, provider model, request ID | `dimensions`, `encoding_format`, `embedding_type` |
| Provider-specific or custom models | Whatever usage object is available | Original usage field names, provider response type, normalized fields |

Provider-specific fields must keep provider-neutral names only when their
meaning is unambiguous. Otherwise, names should remain namespaced, for example
`openai.reasoning_effort` or `anthropic.cache_read_input_tokens`.

The adapter must preserve a distinction between fields reported by the provider
and fields calculated by AIMonitor. Calculated values may use names such as
`calculated_total_tokens`; provider-reported values must keep their original or
normalized provider meaning.

## Integration with the registry

`LLMEvent` must follow the existing export path:

1. The context or direct API method creates and validates the event.
2. The event is passed to `registry.dispatch(...)` or `registry.sync_dispatch(...)`.
3. Registered exporters receive the event in the normal batch.
4. Each exporter decides whether it supports `SignalType.LLM_CALL` and
   `SignalType.LLM_STREAMING_CALL`.
5. Exporters that do not support the signal must ignore it according to existing
   exporter filtering behavior.

The exporter contract remains unchanged. Exporters should not parse provider SDK
objects and must receive AIMonitor signals only.

Native exporters that support metrics may represent common usage values as
`MetricEvent` values without changing the `LLMEvent` contract. This mapping
is exporter-specific and may be added incrementally.

## Error and tracking behavior

- Failure in an exporter must not change the outcome of an LLM call.
- Monitoring failures must be isolated from application execution.
- `LLMEvent` dispatch should respect existing event tracking settings.
- Exceptions raised inside `record_usage(...)` should not break provider calls;
  usage extraction should be best-effort unless explicitly requested otherwise.
- Provider usage extraction must not log prompts, responses, API keys, or raw
  credential-bearing objects.

## Implementation order

The initial implementation should be limited to:

1. Add `LLMEvent`, `LLMStreamingEvent`, `SignalType.LLM_CALL`, and
   `SignalType.LLM_STREAMING_CALL`.
2. Add direct `record_llm_call(...)` support.
3. Add asynchronous `allm_call(...)` and synchronous `llm_call(...)` contexts.
4. Add the provider-adapter protocol and basic response normalization.
5. Add focused unit tests for validation, dispatch, context lifecycle, and
   streaming aggregation.
6. Update exporter signal documentation and SQLite/OpenTelemetry behavior only
   if the repository implementation requires it.

Wrapped provider SDK classes should not be part of the initial API. Context
managers are sufficient for preserving provider control while normalizing usage
data at the AIMonitor boundary.

## Tool call integration

An LLM call may include tool definitions and tool calls. Tool definitions describe
the tools made available to the provider, while tool calls describe the tools that
the provider requests during a response.

The common `LLMEvent.metadata` field may store a normalized list of tools declared
for the call. This metadata should include the tool name and may include the
provider-defined input and output schemas:

```python
metadata={
    "tools": [
        {
            "name": "get_weather",
            "input_schema": {
                "type": "object",
                "properties": {
                    "city": {"type": "string"},
                },
                "required": ["city"],
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "temperature": {"type": "number"},
                },
            },
        }
    ],
}
```

Schemas can be large or may contain descriptions and provider-specific extensions.
AIMonitor must not duplicate or embed secrets in these schemas. Exporters and
applications should use the existing redaction configuration and may store
schema hashes or identifiers when the complete schema is not required.

When an LLM response requests one or more tool calls, AIMonitor should emit one
`ToolEvent` per requested tool. The event represents the tool request as observed
by the client application. It should include at least:

- `llm_call_id`, linking it to the `LLMEvent` that requested it.
- `tool_name`.
- `tool_call_id`, when supplied by the provider.
- `arguments`, after applying the configured sensitive-field redaction.
- `status`, indicating whether the tool was accepted, executed, rejected, or failed.
- `input_schema` and `output_schema` summaries or references, when available.
- `metadata` for provider-specific tool-call fields.

`ToolEvent` does not require a `trace_id`. If the caller is already using a trace
for a framework or application flow, that context may be copied into metadata,
but it must not become a requirement of the standalone tool-call contract.

A provider response requesting a tool is not proof that the tool was executed.
The `ToolEvent` records the request or outbound execution operation observed by
the client. The actual tool implementation may run locally, in a framework such
as LangGraph or smolagents, or in an external MCP server.

## Distinction between `ToolEvent` and `MCPEvent`

`ToolEvent` and `MCPEvent` describe operations in opposite roles:

- `ToolEvent` is a **client-side/outbound** signal.
- `MCPEvent` is a **server-side/inbound** signal.

`ToolEvent` is intended for applications that call an LLM and receive a request
to execute a tool. It is used whether the tool is local, framework-managed, or
provided by an external MCP server. When present, `llm_call_id` associates the
tool call with the client-side `LLMEvent`.

`MCPEvent` continues to represent a call received by an MCP server. It is emitted
by the server while handling a request sent by an external MCP client. It has
existing MCP fields and uses `trace_id` to correlate linked calls inside the
MCP server.

`MCPEvent` does not require `llm_call_id` or `tool_call_id`. AIMonitor does not
assume which LLM, provider, model, or tool framework initiated the external
request. It is also not guaranteed to receive such information in the MCP
request. HTTP headers may provide a future request context, but that integration
is not part of the initial MCP contract.

These signals should not be collapsed into one event type. The two roles have
different owners, scopes, and propagation guarantees:

```text
Client application
├── LLMEvent
└── ToolEvent(s)

MCP server
└── MCPEvent(s)
```

An MCP server does not need to emit `LLMEvent` merely because it received a call,
and a client does not need to emit `MCPEvent` merely because it invoked a tool.

## `ToolEvent` and `MCPEvent` link

There is no guaranteed link between a client-side `ToolEvent` and a server-side
`MCPEvent` in the current implementation. AIMonitor cannot infer that an
outbound tool call reached a particular MCP server or that a received MCP call
was produced by a specific `LLMEvent`.

When we as application developers control both sides, a future integration could
propagate correlation identifiers through HTTP or gRPC metadata. For example:

```text
X-AIMonitor-Trace-ID: <trace-id>
X-AIMonitor-LLM-Call-ID: <llm-call-id>
X-AIMonitor-Tool-Call-ID: <tool-call-id>
```

The MCP client would add these headers or metadata when invoking the server. The
MCP server would validate, preserve, and attach them to the inbound `MCPEvent`
and nested spans. The propagated IDs should remain correlation identifiers; they
must not carry credentials or provider secrets.

This mechanism would enable an end-to-end view when both endpoints opt into the
same integration:

```text
LLMEvent
└── ToolEvent
    └── MCPEvent
        └── nested MCP spans
```

It should remain an optional propagation integration. It must not change the
normal contracts of `LLMEvent`, `ToolEvent`, or `MCPEvent`, and one side must
work correctly if the other side does not propagate the identifiers. The initial
implementation should therefore keep the two event families independent and
correlate them only by explicit future protocol metadata.