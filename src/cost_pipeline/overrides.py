"""Schema for `data/price_overrides.yaml`: negotiated rates, unpriced decisions, premiums.

Every entry names its `source` and `effective_date`. Money is a quoted decimal string
in $/MTok; a bare YAML float is refused so no price passes through binary floating point.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from cost_pipeline.contract import RunConfig


def _no_float(value: Any) -> Any:
    if isinstance(value, float):
        raise ValueError("write money as a quoted string, e.g. '2.50', not a float")
    return value


Money = Annotated[Decimal, BeforeValidator(_no_float), Field(ge=0, allow_inf_nan=False)]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TokenPrices(_Frozen):
    """$/MTok for every canonical token kind. All four are required: 0 must be explicit."""

    input: Money
    cache_read: Money
    cache_write: Money
    output: Money


class ConfigMatch(_Frozen):
    """Selects configs. An omitted effort or harness matches any value."""

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    effort: str | None = None
    harness: str | None = None

    def matches(self, config: RunConfig) -> bool:
        return (
            self.provider == config.provider
            and self.model == config.model
            and self.effort in (None, config.effort)
            and self.harness in (None, config.harness)
        )


class _Entry(_Frozen):
    match: ConfigMatch
    source: str = Field(min_length=1, description="Contract, quote or page the entry rests on.")
    effective_date: date


class PriceOverride(_Entry):
    """Replaces the catalogue price, e.g. a negotiated rate or a model with no first-party list."""

    kind: Literal["price"]
    prices: TokenPrices


class UnpricedOverride(_Entry):
    """Records a deliberate decision to leave a config unpriced."""

    kind: Literal["unpriced"]


class PremiumOverride(_Entry):
    """Multiplies the resolved price, e.g. 1.10 for in-region inference."""

    kind: Literal["premium"]
    multiplier: Annotated[Decimal, BeforeValidator(_no_float), Field(gt=0, allow_inf_nan=False)]


type Override = Annotated[
    PriceOverride | UnpricedOverride | PremiumOverride, Field(discriminator="kind")
]


class Overrides(_Frozen):
    overrides: tuple[Override, ...] = ()

    @model_validator(mode="after")
    def _one_entry_per_kind_and_match(self) -> Overrides:
        # price and unpriced are both "the base price decision", so they share a slot.
        seen: set[tuple[str, ConfigMatch]] = set()
        for entry in self.overrides:
            slot = ("premium" if entry.kind == "premium" else "base", entry.match)
            if slot in seen:
                raise ValueError(f"conflicting {slot[0]} entries for {entry.match}")
            seen.add(slot)
        return self


def load_overrides(path: Path) -> Overrides:
    """Read and validate an overrides file. An empty file means no overrides."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Overrides.model_validate(raw or {})
