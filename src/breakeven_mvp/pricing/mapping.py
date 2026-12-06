"""Explicit model → first-party catalogue entry mapping.

Policy: first-party list prices only, never a reseller. A model mapped to `None` has no
first-party price and stays unpriced unless an override prices it. Keys are the model as
the source reports it, with the route prefix removed.
"""

from collections.abc import Mapping
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict


class CatalogueRef(BaseModel):
    """A genai-prices entry: the provider ID and the model ID within it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str
    model: str


def _ref(provider: str, model: str) -> CatalogueRef:
    return CatalogueRef(provider=provider, model=model)


MODEL_MAP: Mapping[str, CatalogueRef | None] = MappingProxyType(
    {
        # Claude only via `anthropic`, never google, aws or github-copilot.
        "claude-opus-4-7": _ref("anthropic", "claude-opus-4-7"),
        "claude-sonnet-4-6": _ref("anthropic", "claude-sonnet-4-6"),
        # `google` is Gemini's first-party home.
        "gemini-3.5-flash": _ref("google", "gemini-3.5-flash"),
        # Dated snapshots resolve to the family's list price.
        "gpt-5.4-2026-03-05": _ref("openai", "gpt-5.4"),
        "gpt-5-2025-08-07": _ref("openai", "gpt-5"),
        "deepseek-v4-pro": _ref("deepseek", "deepseek-v4-pro"),
        # No first-party (Alibaba) entry in the catalogue, only resellers. Priced by an
        # explicit reseller `price` override in data/price_overrides.yaml instead.
        "qwen3.7-max": None,
    }
)


def catalogue_ref(model: str) -> CatalogueRef | None:
    """The first-party catalogue entry for `model`, or None if it has none or is unmapped."""
    return MODEL_MAP.get(model)
