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

### Core fields

| Field | Type | Description |
|---|---|---|
| `provider` | `str` | Provider name, such as `openai` or `anthropic`. |
| `model` | `str` | Model identifier reported or selected by the caller. |
| `input_tokens` | `int \| None` | Number of input or prompt tokens; `None` when unavailable. |
| `output_tokens` | `int \| None` | Number of output or completion tokens; `None` when unavailable. |
| `total_tokens` | `int \| None` | Total tokens consumed by the call; `None` when unavailable. |
| `status` | `Status` | Call result: `success`, `error`, `failure`, or `warning`. |
| `operation` | `str` | Logical operation, such as `chat_completion`, `response`, or `embedding`. |
| `latency_seconds` | `float` | End-to-end call duration in seconds. |

The event always includes these fields; token counts remain `None` when the
provider does not report them and they cannot be calculated unambiguously. The
inherited fields provide `timestamp`, `metadata`, `environment`, `hostname`,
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

If `tracking.enabled` or `tracking.track_tokens` is disabled, the method must not
dispatch an event. It returns `None`, consistently with the existing public
event methods. Token tracking and outbound tool-call tracking are independently
enabled by `tracking.track_tokens` and `tracking.track_tool_calls`; both default
to `false`. A tool event emitted without its LLM event retains the generated
`llm_call_id`.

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

OpenAI and Anthropic response adapters belong to the native AIMonitor API
implementation, not to the framework middleware integrations under
`aimonitor.sdk.providers`. Keep response parsing out of the registry and
exporters.

### Response-shape inspection matrix

For supported SDKs, the concrete response type selects the extractor and
identifies the SDK family and operation. The model is read from the response
when available. Paths use attribute notation for SDK objects; mapping
responses may expose equivalent keys.

| Provider operation | Non-stream response and usage paths | Streaming response and usage paths | Related fields to inspect |
|---|---|---|---|
| OpenAI Chat Completions (`chat_completion`) | `response.model`; `response.usage.prompt_tokens`, `response.usage.completion_tokens`, `response.usage.total_tokens`. Optional details: `response.usage.prompt_tokens_details.cached_tokens`, `response.usage.completion_tokens_details.reasoning_tokens`. | `ChatCompletionChunk` objects contain deltas. Usage is available at `chunk.usage` on the final chunk only when requested with `stream_options={"include_usage": True}`; do not sum deltas. The final chunk can have an empty `choices` list. | `response.id`; `response.choices[*].finish_reason`. Tool requests: `response.choices[*].message.tool_calls[*]` (stream chunks use `chunk.choices[*].delta.tool_calls[*]`). |
| OpenAI Responses (`response`) | `response.model`; `response.usage.input_tokens`, `response.usage.output_tokens`, `response.usage.total_tokens`. Optional details: `response.usage.input_tokens_details.cached_tokens`, `response.usage.output_tokens_details.reasoning_tokens`. | Consume the terminal `response.completed` event and inspect `event.response.usage`; intermediate events are not a complete usage record. | `response.id`; output items in `response.output[*]`. Function tool requests are items with `type="function_call"` and expose `call_id`, `name`, and `arguments`. |
| Anthropic Messages (`messages`) | `message.model`; `message.usage.input_tokens`, `message.usage.output_tokens`, `message.usage.cache_creation_input_tokens`, `message.usage.cache_read_input_tokens`. | Prefer the SDK's accumulated final `message.usage` when available. For raw events, input usage starts at `event.message.usage` on `message_start`; inspect the latest `event.usage` on `message_delta` for final cumulative counts and do not add successive deltas together. | `message.id`; `message.stop_reason`. Tool requests are `message.content[*]` blocks with `type="tool_use"` and expose `id`, `name`, and `input`. |
| OpenAI Embeddings (`embedding`) | `response.model`; `response.usage.prompt_tokens`, `response.usage.total_tokens`. This operation has no generated completion-token count. | No streaming usage shape is assumed for this operation. | `response.data[*].embedding`; request ID when available. |

These are documented response shapes, not a promise that every model, SDK
version, or compatible endpoint returns every optional field. Extract only
recognized values; do not infer missing token counts from content or treat
unreported usage as a measured zero. If a response shape is unknown, preserve
the call and leave those normalized fields unavailable.

Read optional usage fields defensively and preserve missing values as
unavailable. The adapter must not infer token counts from prompts or
completions, and an unrecognized response must not break the provider call.

See the official references for [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create),
[Chat Completions streaming](https://developers.openai.com/api/reference/resources/chat/subresources/completions/streaming-events),
[Responses](https://developers.openai.com/api/reference/resources/responses),
[Embeddings](https://developers.openai.com/api/reference/resources/embeddings),
[Anthropic Messages](https://platform.claude.com/docs/en/api/messages), and
[Anthropic streaming](https://platform.claude.com/docs/en/build-with-claude/streaming).

Provider-only fields should be copied into `metadata` unless they are promoted
to a common field by the `LLMEvent` contract. Examples include OpenAI
`reasoning_effort` and `service_tier`, Anthropic `stop_sequence` and
`thinking_type`, or Azure `deployment`, `api_version`, and `azure_region`.

Provider-specific fields must keep provider-neutral names only when their
meaning is unambiguous. Otherwise, names should remain namespaced, for example
`openai.reasoning_effort` or `anthropic.cache_read_input_tokens`.

The adapter must preserve a distinction between fields reported by the provider
and fields calculated by AIMonitor. Calculated values may use names such as
`calculated_total_tokens`; provider-reported values must keep their original or
normalized provider meaning.

## Strategy

The initial implementation will support the official OpenAI and Anthropic
Python SDKs. It will use their response classes to select a native response
adapter and extract fields from the response object. AIMonitor will not
maintain a parallel set of generic response protocols as the primary runtime
dispatch mechanism.

The `openai` and `anthropic` packages will be optional dependencies, exposed
through separate install extras. Importing AIMonitor without either SDK must
remain supported. If an SDK package is absent, its response types are
unavailable and the corresponding `isinstance` checks must be guarded. Do not
silently convert arbitrary import or SDK errors into an unavailable type:
only an absent optional package is an expected condition.

The proposed optional dependency ranges are `openai>=1.66.0,<4.0.0` and
`anthropic>=1.0.0,<3.0.0`. These ranges are a compatibility target, not proof
that every release in each range has identical response models. CI should test
the minimum and current supported releases before widening or retaining a
range.

For recognized responses, the context manager can infer the SDK family and
operation from the response type and the model from its `model` field where
available. These values need not be required context-manager arguments;
optional caller-supplied values may override inference when a response is not
returned, such as when a request fails before producing a response. The
context-manager API still determines whether the operation is streaming,
because an accumulated streaming result may have the same type as a
non-streaming response.

`isinstance` identifies a supported SDK response class and its API shape; it
does not necessarily identify the remote cloud that served the request. For
example, Azure OpenAI and OpenAI-compatible cloud endpoints can return OpenAI
SDK response classes. Treat the inferred provider as the SDK/API family unless
an explicit source hint is supplied.

The core response fields are expected to remain usable across the proposed
ranges, but exact model identity or every field is not guaranteed. Anthropic
preserves existing input and output parameters within an API version while
allowing optional fields and enum values to be added; its migration guides
also document breaking changes to other SDK surfaces. OpenAI's HTTPX2
migration notes that parsed response models are unchanged by that transport
migration, but later SDK releases continue to add response and usage fields.
Therefore each adapter will read fields defensively, tolerate optional
additions, and leave unknown response types unclassified rather than guessing
from class-name strings.

The Anthropic Python SDK documents integrations with Amazon Bedrock, Claude
Platform on AWS, Anthropic-managed and Google-managed Claude on Google Cloud,
and Microsoft Foundry. Its platform-specific package extras cover Bedrock,
AWS, Vertex, and Google Cloud; Microsoft Foundry support is included in the
base package. When these integrations are used through the Anthropic Python
SDK, the Anthropic response adapter can be reused. Separate cloud-native APIs,
such as Bedrock Converse, are not covered by that response-type support and
would need an adapter if added later. See the [Anthropic Python SDK
documentation](https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python).

The OpenAI SDK also provides `AzureOpenAI`; Google Vertex AI documents an
OpenAI-compatible Chat Completions endpoint, and Amazon Bedrock documents
OpenAI-compatible Responses and Chat Completions endpoints. These paths can
reuse OpenAI response adapters when called through the OpenAI SDK, subject to
each endpoint's feature support. AIMonitor does not need to add cloud SDKs to
its own dependency list for response parsing; cloud authentication and any
platform-specific extras remain the responsibility of the selected client
SDK or application. See [Azure OpenAI in the Python
SDK](https://github.com/openai/openai-python#azure-openai),
[OpenAI on Bedrock](https://developers.openai.com/api/docs/guides/amazon-bedrock),
and [Vertex AI's OpenAI-compatible endpoint](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/samples/generativeaionvertexai-gemini-chat-completions-non-streaming).

Response adapters and exporters are separate concerns. Exporters should target
signals and transport protocols rather than require one implementation per
cloud brand. For example, Azure Event Hubs' Kafka endpoint may be used with the
Kafka exporter once it supports LLM signal types; a direct Cosmos DB exporter
is only needed if direct writes to Cosmos DB become a requirement.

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
- `arguments`, after applying the configured sensitive-field redaction; it is
  `None` when the provider arguments are missing or invalid.
- `status`, which is `unknown` when only the provider's request is observed.
- `input_schema` and `output_schema` summaries or references, when available.
- `metadata` for provider-specific tool-call fields.

The first native API emits a request-phase `ToolEvent` with
`metadata["phase"] == "requested"`. It cannot claim that the application
accepted, executed, rejected, or failed the tool because the native API does
not instrument the application's tool dispatcher. Streaming tool-call fragments
are assembled and emitted once when the LLM context exits.

The event uses `SignalType.TOOL_CALL`. Console, File, HTTP/Webhook, SQLite, and
Kafka exporters accept it; Kafka deployments configure the `tool_call` topic.
These event exporters also persist `LLMEvent` and `LLMStreamingEvent`; Kafka
uses the `llm_call` and `llm_streaming_call` topics. OpenTelemetry exports
these three event types as spans when trace export is enabled. Prometheus
remains metric-only.

`ToolEvent` does not require a `trace_id`. If the caller is already using a trace
for a framework or application flow, that context may be copied into metadata,
but it must not become a requirement of the standalone tool-call contract.

A provider response requesting a tool is not proof that the tool was executed.
The `ToolEvent` records the request or outbound execution operation observed by
the client. The actual tool implementation may run locally, in a framework such
as LangGraph or smolagents, or in an external MCP server.

## Distinction between `ToolEvent` and `MCPToolsCallEvent`

`ToolEvent` and `MCPToolsCallEvent` describe operations in opposite roles:

- `ToolEvent` is a **client-side/outbound** signal.
- `MCPToolsCallEvent` is a **server-side/inbound** signal.

`ToolEvent` is intended for applications that call an LLM and receive a request
to execute a tool. It is used whether the tool is local, framework-managed, or
provided by an external MCP server. When present, `llm_call_id` associates the
tool call with the client-side `LLMEvent`.

`MCPToolsCallEvent` continues to represent a call received by an MCP server. It is emitted
by the server while handling a request sent by an external MCP client. It has
existing MCP fields and uses `trace_id` to correlate linked calls inside the
MCP server.

`MCPToolsCallEvent` does not require `llm_call_id` or `tool_call_id`. AIMonitor does not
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
└── MCPToolsCallEvent(s)
```

An MCP server does not need to emit `LLMEvent` merely because it received a call,
and a client does not need to emit `MCPToolsCallEvent` merely because it invoked a tool.

## `ToolEvent` and `MCPToolsCallEvent` link

There is no guaranteed link between a client-side `ToolEvent` and a server-side
`MCPToolsCallEvent` in the current implementation. AIMonitor cannot infer that an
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
MCP server would validate, preserve, and attach them to the inbound `MCPToolsCallEvent`
and nested spans. The propagated IDs should remain correlation identifiers; they
must not carry credentials or provider secrets.

This mechanism would enable an end-to-end view when both endpoints opt into the
same integration:

```text
LLMEvent
└── ToolEvent
    └── MCPToolsCallEvent
        └── nested MCP spans
```

It should remain an optional propagation integration. It must not change the
normal contracts of `LLMEvent`, `ToolEvent`, or `MCPToolsCallEvent`, and one side must
work correctly if the other side does not propagate the identifiers. The initial
implementation should therefore keep the two event families independent and
correlate them only by explicit future protocol metadata.