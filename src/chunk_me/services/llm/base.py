"""LLM provider protocol, shared types, and domain exceptions."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel


class LLMProviderError(RuntimeError):
    """Raised when an LLM call fails, times out, or produces invalid structured output."""


class MissingLLMApiKeyError(LLMProviderError):
    """Raised when an LLM request is attempted without the required provider API key."""


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Catalog metadata and token pricing for a supported LLM model."""

    id: str
    label: str
    provider: Literal["gemini", "openrouter"]
    input_cost_per_1m: float
    output_cost_per_1m: float
    context_window: int = 128_000
    supports_temperature: bool = True
    openrouter_reasoning: tuple[tuple[str, str | bool | int], ...] | None = None


@dataclass(frozen=True, slots=True)
class LLMChunk:
    """Incremental text delta or final token-usage summary from a streaming LLM call."""

    delta: str
    is_final: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True, slots=True)
class LLMStreamEvent:
    """Typed streaming event yielded by ``StreamingLLMProvider.stream``."""

    delta: str = ""
    is_final: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class LLMResult[T: BaseModel]:
    """Validated structured output and token metadata returned by ``generate_structured``."""

    parsed: T
    raw_text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMProvider(Protocol):
    """Protocol implemented by structured-output LLM providers."""

    async def generate_structured[T: BaseModel](
        self,
        *,
        prompt: str,
        system_prompt: str,
        response_model: type[T],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        """Generate a response validated strictly against ``response_model``."""
        ...


class StreamingLLMProvider(Protocol):
    """Protocol implemented by streaming LLM providers used by the Arena."""

    def stream(
        self,
        *,
        prompt: str,
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> AsyncIterator[LLMStreamEvent]:
        """Yield incremental text deltas and a final token-usage summary event."""
        ...
