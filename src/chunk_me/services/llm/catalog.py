"""Curated allowlist of Arena models, USD token pricing, and availability checks."""

from chunk_me.core.config import Settings
from chunk_me.core.model_catalog import (
    MODEL_CATALOG,
    ModelSpec,
    calculate_cost_usd,
    get_model_spec,
)


def is_model_available(spec: ModelSpec, settings: Settings) -> bool:
    """Return whether the required API key is configured for ``spec.provider``."""
    if spec.provider == "gemini":
        return settings.gemini_api_key is not None and bool(
            settings.gemini_api_key.get_secret_value().strip()
        )
    return settings.openrouter_api_key is not None and bool(
        settings.openrouter_api_key.get_secret_value().strip()
    )


__all__ = [
    "MODEL_CATALOG",
    "ModelSpec",
    "calculate_cost_usd",
    "get_model_spec",
    "is_model_available",
]
