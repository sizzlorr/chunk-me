"""Foundational allowlists and pricing metadata for LLM and reranker models."""

from dataclasses import dataclass
from typing import Literal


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


MODEL_CATALOG: tuple[ModelSpec, ...] = (
    ModelSpec(
        id="gemini-3.5-flash-lite",
        label="Gemini 3.5 Flash-Lite",
        provider="gemini",
        input_cost_per_1m=0.10,
        output_cost_per_1m=0.40,
        context_window=1_000_000,
    ),
    ModelSpec(
        id="gemini-3.5-flash",
        label="Gemini 3.5 Flash",
        provider="gemini",
        input_cost_per_1m=0.30,
        output_cost_per_1m=2.50,
        context_window=1_000_000,
    ),
    ModelSpec(
        id="gemini-3.8-flash",
        label="Gemini 3.8 Flash",
        provider="gemini",
        input_cost_per_1m=0.50,
        output_cost_per_1m=3.00,
        context_window=1_000_000,
    ),
    ModelSpec(
        id="anthropic/claude-haiku-5.5",
        label="Claude Haiku 5.5",
        provider="openrouter",
        input_cost_per_1m=0.10,
        output_cost_per_1m=0.50,
        context_window=1_000_000,
        supports_temperature=False,
        openrouter_reasoning=(("effort", "none"),),
    ),
    ModelSpec(
        id="openai/gpt-4.1-mini",
        label="GPT-4.1 Mini",
        provider="openrouter",
        input_cost_per_1m=0.40,
        output_cost_per_1m=1.60,
        context_window=1_047_576,
    ),
    ModelSpec(
        id="openai/gpt-5-mini",
        label="GPT-5 Mini",
        provider="openrouter",
        input_cost_per_1m=0.25,
        output_cost_per_1m=2.00,
        context_window=400_000,
        supports_temperature=False,
        openrouter_reasoning=(("effort", "minimal"),),
    ),
    ModelSpec(
        id="deepseek/deepseek-v4.1-flash",
        label="DeepSeek V4.1 Flash",
        provider="openrouter",
        input_cost_per_1m=0.05,
        output_cost_per_1m=0.48,
        context_window=1_048_576,
        openrouter_reasoning=(("effort", "none"),),
    ),
    ModelSpec(
        id="deepseek/deepseek-v3.2",
        label="DeepSeek V3.2",
        provider="openrouter",
        input_cost_per_1m=0.26,
        output_cost_per_1m=0.38,
        context_window=163_840,
    ),
    ModelSpec(
        id="qwen/qwen3.7-flash",
        label="Qwen 3.7 Flash",
        provider="openrouter",
        input_cost_per_1m=0.03,
        output_cost_per_1m=0.13,
        context_window=1_000_000,
        openrouter_reasoning=(("enabled", False),),
    ),
    ModelSpec(
        id="z-ai/glm-5.3-flash",
        label="GLM 5.3 Flash",
        provider="openrouter",
        input_cost_per_1m=0.042,
        output_cost_per_1m=0.184,
        context_window=1_048_576,
        openrouter_reasoning=(("effort", "low"),),
    ),
)

_MODELS_BY_ID: dict[str, ModelSpec] = {spec.id: spec for spec in MODEL_CATALOG}

FlashRankModel = Literal[
    "ms-marco-MiniLM-L-12-v2",
    "ms-marco-TinyBERT-L-2-v2",
    "rank-T5-flan",
    "ce-esci-MiniLM-L12-v2",
    "ms-marco-MultiBERT-L-12",
]
RerankerModel = Literal[
    "ms-marco-MiniLM-L-12-v2",
    "ms-marco-TinyBERT-L-2-v2",
    "rank-T5-flan",
    "ce-esci-MiniLM-L12-v2",
    "ms-marco-MultiBERT-L-12",
    "llm_listwise",
]

CURATED_FLASHRANK_MODELS: frozenset[str] = frozenset(
    {
        "ms-marco-MiniLM-L-12-v2",
        "ms-marco-TinyBERT-L-2-v2",
        "rank-T5-flan",
        "ce-esci-MiniLM-L12-v2",
        "ms-marco-MultiBERT-L-12",
    }
)
CURATED_RERANKER_MODELS: frozenset[str] = CURATED_FLASHRANK_MODELS | {"llm_listwise"}


def get_model_spec(model_id: str) -> ModelSpec | None:
    """Return the ``ModelSpec`` for an allowlisted model ID, or ``None``."""
    return _MODELS_BY_ID.get(model_id)


def calculate_cost_usd(
    model_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
) -> float:
    """Compute estimated USD spend from catalog per-1M token rates."""
    spec = _MODELS_BY_ID.get(model_id)
    if spec is None:
        return 0.0
    cost = (max(0, input_tokens) / 1_000_000.0) * spec.input_cost_per_1m + (
        max(0, output_tokens) / 1_000_000.0
    ) * spec.output_cost_per_1m
    return round(cost, 8)
