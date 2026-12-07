"""Provider-neutral chat model interface with a Gemini (OpenAI-compatible) adapter."""

import json
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


class ModelUnavailable(RuntimeError):
    """The configured provider could not answer; no fallback provider is used."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # The provider's tool-call object exactly as returned. Gemini 3 attaches a
    # thought_signature (extra_content) that must be echoed back unchanged.
    raw: dict[str, Any] | None = field(default=None, compare=False)

    def as_message_part(self) -> dict[str, Any]:
        if self.raw:
            return self.raw
        return {"id": self.id, "type": "function",
                "function": {"name": self.name, "arguments": json.dumps(self.arguments)}}


@dataclass(frozen=True)
class ModelReply:
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class ChatRequest:
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] = field(default_factory=list)
    max_output_tokens: int = 800
    timeout_seconds: int = 20


class ChatModel(Protocol):
    name: str

    def complete(self, request: ChatRequest) -> ModelReply: ...


class OpenAICompatibleModel:
    """Chat Completions with function calling; works for Gemini and OpenAI."""

    def __init__(self, api_key: str, model: str, base_url: str | None = None) -> None:
        from openai import OpenAI

        self.name = model
        self._client = OpenAI(api_key=api_key, base_url=base_url, max_retries=1)

    def complete(self, request: ChatRequest) -> ModelReply:
        from openai import OpenAIError

        kwargs: dict[str, Any] = {
            "model": self.name,
            "messages": request.messages,
            "max_tokens": request.max_output_tokens,
            "timeout": request.timeout_seconds,
        }
        if request.tools:
            kwargs["tools"] = request.tools
            kwargs["tool_choice"] = "auto"
        try:
            response = self._client.chat.completions.create(**kwargs)
        except OpenAIError as error:
            raise ModelUnavailable(type(error).__name__) from None
        message = response.choices[0].message
        calls = []
        for call in message.tool_calls or ():
            try:
                arguments = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                arguments = {}
            calls.append(ToolCall(
                call.id, call.function.name, arguments if isinstance(arguments, dict) else {},
                raw=call.model_dump(exclude_none=True),
            ))
        usage = getattr(response, "usage", None)
        return ModelReply(
            content=message.content or "",
            tool_calls=tuple(calls),
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
        )


def model_from_environment() -> ChatModel | None:
    """Return the configured model, or None when AI mode is off or unconfigured."""
    mode = os.getenv("BIZPILOT_AI_MODE", "offline").strip().casefold()
    if mode == "gemini":
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            return None
        return OpenAICompatibleModel(
            key, os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(), GEMINI_BASE_URL
        )
    if mode == "openai":
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key:
            return None
        return OpenAICompatibleModel(key, os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip())
    return None
