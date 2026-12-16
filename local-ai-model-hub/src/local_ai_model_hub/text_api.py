from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class TextRequestError(ValueError):
    pass


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str


@dataclass(frozen=True)
class CompletionRequest:
    prompt: str
    max_tokens: int = 256
    temperature: float = 0.7
    stream: bool = False


@dataclass(frozen=True)
class StructuredOutputRequest:
    prompt: str
    schema: dict[str, Any]
    max_tokens: int = 256


@dataclass(frozen=True)
class StreamEvent:
    event_id: str
    event_type: str
    job_id: str
    data: dict[str, Any]


@dataclass(frozen=True)
class GenerationParameters:
    context_length: int
    max_output_tokens: int
    temperature: float = 0.7
    top_p: float = 1.0
    stop: tuple[str, ...] = ()


def validate_generation(parameters: GenerationParameters) -> GenerationParameters:
    if not 1 <= parameters.context_length <= 1_000_000:
        raise TextRequestError("context_length_invalid")
    if not 1 <= parameters.max_output_tokens < parameters.context_length:
        raise TextRequestError("max_output_tokens_invalid")
    if not 0 <= parameters.temperature <= 2:
        raise TextRequestError("temperature_invalid")
    if not 0 < parameters.top_p <= 1:
        raise TextRequestError("top_p_invalid")
    if len(parameters.stop) > 16 or any(not value or len(value) > 256 for value in parameters.stop):
        raise TextRequestError("stop_words_invalid")
    return parameters


def validate_chat(messages: list[dict[str, Any]]) -> tuple[ChatMessage, ...]:
    if not messages:
        raise TextRequestError("messages_required")
    parsed = []
    for message in messages:
        role = str(message.get("role", ""))
        content = str(message.get("content", ""))
        if role not in {"system", "user", "assistant"} or not content.strip():
            raise TextRequestError("chat_message_invalid")
        parsed.append(ChatMessage(role, content))
    return tuple(parsed)


def validate_completion(request: CompletionRequest) -> CompletionRequest:
    if not request.prompt.strip():
        raise TextRequestError("prompt_required")
    if not 1 <= request.max_tokens <= 32_768:
        raise TextRequestError("max_tokens_invalid")
    if not 0 <= request.temperature <= 2:
        raise TextRequestError("temperature_invalid")
    return request


def validate_structured(request: StructuredOutputRequest) -> StructuredOutputRequest:
    validate_completion(CompletionRequest(request.prompt, request.max_tokens))
    if not isinstance(request.schema, dict) or request.schema.get("type") != "object":
        raise TextRequestError("structured_schema_must_be_object")
    return request
