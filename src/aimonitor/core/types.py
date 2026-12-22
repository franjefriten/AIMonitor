from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated, Any, TypeAlias, get_args, get_origin
from aimonitor.core.exceptions import OptionalDependencyMissingError

# 1. Static Type Aliases (only evaluated by mypy/pyright/IDE, zero runtime cost)
if TYPE_CHECKING:
    from openai import (
        AsyncAzureOpenAI as AsyncAzureOpenAI, 
        AsyncOpenAI, 
        AzureOpenAI, 
        OpenAI
    )
    from openai.types.chat import ChatCompletion, ChatCompletionChunk
    from openai.types.create_embedding_response import CreateEmbeddingResponse
    from openai.types.responses import Response as OpenAIResponse
    from openai.types.responses import ResponseStreamEvent as OpenAIResponseStreamEvent

    from anthropic import (
        Anthropic,
        AsyncAnthropic,
    )
    from anthropic.types import (
        Message as AnthropicMessage,
        RawContentBlockDeltaEvent,
        RawContentBlockStartEvent,
        RawContentBlockStopEvent,
        RawMessageDeltaEvent,
        RawMessageStartEvent,
        RawMessageStopEvent,
    )

    OpenAIResponseType: TypeAlias = (
        OpenAIResponse
        | ChatCompletion
        | CreateEmbeddingResponse
        | OpenAIResponseStreamEvent
        | ChatCompletionChunk
    )
    OpenAIClientType: TypeAlias = OpenAI | AsyncOpenAI | AzureOpenAI | AsyncAzureOpenAI

    AnthropicStreamEventType: TypeAlias = (
        RawMessageStartEvent
        | RawMessageDeltaEvent
        | RawMessageStopEvent
        | RawContentBlockStartEvent
        | RawContentBlockDeltaEvent
        | RawContentBlockStopEvent
    )
    AnthropicResponseType: TypeAlias = AnthropicMessage | AnthropicStreamEventType
    AnthropicClientType: TypeAlias = (
        Anthropic
        | AsyncAnthropic
        # | AnthropicBedrock
        # | AsyncAnthropicBedrock
        # | AnthropicVertex
        # | AsyncAnthropicVertex
        # | AnthropicFoundry
        # | AsyncAnthropicFoundry
    )
    LLMResponseType: TypeAlias = OpenAIResponseType | AnthropicResponseType
else:
    OpenAIResponseType: TypeAlias = Any
    OpenAIClientType: TypeAlias = Any
    AnthropicStreamEventType: TypeAlias = Any
    AnthropicResponseType: TypeAlias = Any
    AnthropicClientType: TypeAlias = Any
    LLMResponseType: TypeAlias = Any


# 2. Runtime SDK registry. The API layer uses this registry for isinstance checks;
# static aliases above are only for editor/type-checker annotations.
@dataclass(frozen=True)
class ProviderTypes:
    provider: str
    installed: bool
    responses: dict[str, tuple[type[Any], ...]] = field(default_factory=dict)
    streaming_responses: dict[str, tuple[type[Any], ...]] = field(default_factory=dict)
    clients: tuple[type[Any], ...] = ()
    async_clients: tuple[type[Any], ...] = ()


def _runtime_types(type_alias: Any) -> tuple[type[Any], ...]:
    if isinstance(type_alias, type):
        return (type_alias,)
    args = get_args(type_alias)
    if get_origin(type_alias) is Annotated and args:
        return _runtime_types(args[0])
    return tuple(dict.fromkeys(
        runtime_type
        for arg in args
        for runtime_type in _runtime_types(arg)
    ))


@dataclass(frozen=True)
class ResponseKind:
    provider: str
    operation: str
    streaming: bool = False


def identify_response(response: object) -> ResponseKind | None:
    for provider_types in (OPENAI, ANTHROPIC):
        if not provider_types.installed:
            continue
        for operation, response_types in provider_types.responses.items():
            if isinstance(response, response_types):
                return ResponseKind(provider_types.provider, operation)
        for operation, response_types in provider_types.streaming_responses.items():
            if isinstance(response, response_types):
                return ResponseKind(provider_types.provider, operation, streaming=True)
    return None


def _load_openai() -> ProviderTypes:
    try:
        from openai import AsyncAzureOpenAI, AsyncOpenAI, AzureOpenAI, OpenAI
        from openai.types.chat import ChatCompletion, ChatCompletionChunk
        from openai.types.create_embedding_response import CreateEmbeddingResponse
        from openai.types.responses import Response as OpenAIResponse

        from openai.types.responses import ResponseStreamEvent as OpenAIResponseStreamEvent

        stream_events = _runtime_types(OpenAIResponseStreamEvent)

        return ProviderTypes(
            provider="openai",
            installed=True,
            responses={
                "chat_completion": (ChatCompletion,),
                "response": (OpenAIResponse,),
                "embedding": (CreateEmbeddingResponse,),
            },
            streaming_responses={
                "chat_completion": (ChatCompletionChunk,),
                "response": stream_events,
            },
            clients=(OpenAI, AsyncOpenAI, AzureOpenAI, AsyncAzureOpenAI),
            async_clients=(AsyncOpenAI, AsyncAzureOpenAI),
        )
    except ModuleNotFoundError as exc:
        if exc.name != "openai":
            raise OptionalDependencyMissingError(exc.name) from exc
        return ProviderTypes(provider="openai", installed=False)


def _load_anthropic() -> ProviderTypes:
    try:
        import anthropic
        from anthropic import Anthropic, AsyncAnthropic
        from anthropic.types import (
            Message as AnthropicMessage,
            RawContentBlockDeltaEvent,
            RawContentBlockStartEvent,
            RawContentBlockStopEvent,
            RawMessageDeltaEvent,
            RawMessageStartEvent,
            RawMessageStopEvent,
        )

        sync_clients = tuple(
            cls
            for name in ("Anthropic", "AnthropicBedrock", "AnthropicVertex", "AnthropicFoundry")
            if isinstance((cls := getattr(anthropic, name, None)), type)
        )
        async_clients = tuple(
            cls
            for name in (
                "AsyncAnthropic",
                "AsyncAnthropicBedrock",
                "AsyncAnthropicVertex",
                "AsyncAnthropicFoundry",
            )
            if isinstance((cls := getattr(anthropic, name, None)), type)
        )

        return ProviderTypes(
            provider="anthropic",
            installed=True,
            responses={"messages": (AnthropicMessage,)},
            streaming_responses={
                "messages": (
                    RawMessageStartEvent,
                    RawMessageDeltaEvent,
                    RawMessageStopEvent,
                    RawContentBlockStartEvent,
                    RawContentBlockDeltaEvent,
                    RawContentBlockStopEvent,
                )
            },
            clients=tuple(sync_clients + async_clients),
            async_clients=async_clients,
        )
    except ModuleNotFoundError as exc:
        if exc.name != "anthropic":
            raise OptionalDependencyMissingError(exc.name) from exc
        return ProviderTypes(provider="anthropic", installed=False)


OPENAI = _load_openai()
ANTHROPIC = _load_anthropic()
