"""LLM provider abstractions, catalog, and concrete model clients."""

from chunk_me.services.llm.base import (
    LLMChunk,
    LLMProvider,
    LLMProviderError,
    LLMResult,
    LLMStreamEvent,
    MissingLLMApiKeyError,
    ModelSpec,
    StreamingLLMProvider,
)
from chunk_me.services.llm.catalog import (
    MODEL_CATALOG,
    calculate_cost_usd,
    get_model_spec,
    is_model_available,
)
from chunk_me.services.llm.gemini import GeminiProvider
from chunk_me.services.llm.openrouter import OpenRouterProvider

__all__ = [
    "MODEL_CATALOG",
    "GeminiProvider",
    "LLMChunk",
    "LLMProvider",
    "LLMProviderError",
    "LLMResult",
    "LLMStreamEvent",
    "MissingLLMApiKeyError",
    "ModelSpec",
    "OpenRouterProvider",
    "StreamingLLMProvider",
    "calculate_cost_usd",
    "get_model_spec",
    "is_model_available",
]
