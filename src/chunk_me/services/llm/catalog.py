"""Curated allowlist of Arena models and USD token pricing."""

from chunk_me.core.config import Settings
from chunk_me.services.llm.base import ModelSpec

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
    ),
    ModelSpec(
        id="openai/gpt-4o-mini",
        label="GPT-4o Mini",
        provider="openrouter",
        input_cost_per_1m=0.15,
        output_cost_per_1m=0.60,
        context_window=128_000,
    ),
    ModelSpec(
        id="meta-llama/llama-3.3-70b-instruct",
        label="Llama 3.3 70B Instruct",
        provider="openrouter",
        input_cost_per_1m=0.59,
        output_cost_per_1m=0.79,
        context_window=131_072,
    ),
    ModelSpec(
        id="deepseek/deepseek-v3.2",
        label="DeepSeek V3.2",
        provider="openrouter",
        input_cost_per_1m=0.28,
        output_cost_per_1m=0.42,
        context_window=163_840,
    ),
    ModelSpec(
        id="deepseek/deepseek-chat-v3-0324",
        label="DeepSeek V3 0324",
        provider="openrouter",
        input_cost_per_1m=0.25,
        output_cost_per_1m=1.00,
        context_window=163_840,
    ),
)

_MODELS_BY_ID: dict[str, ModelSpec] = {spec.id: spec for spec in MODEL_CATALOG}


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


def is_model_available(spec: ModelSpec, settings: Settings) -> bool:
    """Return whether the required API key is configured for ``spec.provider``."""
    if spec.provider == "gemini":
        return settings.gemini_api_key is not None and bool(
            settings.gemini_api_key.get_secret_value().strip()
        )
    return settings.openrouter_api_key is not None and bool(
        settings.openrouter_api_key.get_secret_value().strip()
    )
