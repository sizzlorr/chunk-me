"""LLM provider protocol, shared types, and domain exceptions."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from chunk_me.core.model_catalog import ModelSpec as ModelSpec


class LLMProviderError(RuntimeError):
    """Raised when an LLM call fails, times out, or produces invalid structured output."""


class MissingLLMApiKeyError(LLMProviderError):
    """Raised when an LLM request is attempted without the required provider API key."""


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


@dataclass(frozen=True, slots=True)
class VisionResult:
    """Text description and token metadata returned by ``generate_from_image``."""

    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class VisionLLMProvider(Protocol):
    """Protocol implemented by multimodal LLM providers supporting image captioning."""

    async def generate_from_image(
        self,
        *,
        image_bytes: bytes,
        media_type: str,
        prompt: str,
        system_prompt: str,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        timeout_seconds: float | None = None,
    ) -> VisionResult:
        """Describe an image alongside a grounded prompt and return token usage."""
        ...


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
