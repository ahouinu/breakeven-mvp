"""Schema for `data/price_overrides.yaml`: everything that changes a genai-prices list price.

Base decisions replace the catalogue price for matching configs: `price` (a negotiated rate,
or a model with no first-party list) and `unpriced`. Adjustments scale the price:
`discount` (enterprise discount, on catalogue prices only) and `premium` (in-region
inference, on every price). An adjustment without `match` applies to every config.

Every entry names its `source` and `effective_date`. Money and rates are quoted decimal
strings; a bare YAML float is refused so no price passes through binary floating point.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from breakeven_mvp.contract import RunConfig


def _no_float(value: Any) -> Any:
    if isinstance(value, float):
        raise ValueError("write money and rates as quoted strings, e.g. '2.50', not floats")
    return value


Money = Annotated[Decimal, BeforeValidator(_no_float), Field(ge=0, allow_inf_nan=False)]
Rate = Annotated[Decimal, BeforeValidator(_no_float), Field(gt=0, lt=1, allow_inf_nan=False)]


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
    source: str = Field(min_length=1, description="Contract, quote or page the entry rests on.")
    effective_date: date


class _BaseDecision(_Entry):
    match: ConfigMatch


class _Adjustment(_Entry):
    match: ConfigMatch | None = Field(default=None, description="Omitted: every config.")
    rate: Rate


class PriceOverride(_BaseDecision):
    """Replaces the catalogue price, e.g. a negotiated rate or a model with no first-party list."""

    kind: Literal["price"]
    prices: TokenPrices
    caveat: str | None = Field(
        default=None, min_length=1, description="Shown with the report's caveats when applied."
    )


class UnpricedOverride(_BaseDecision):
    """Records a deliberate decision to leave a config unpriced."""

    kind: Literal["unpriced"]


class DiscountOverride(_Adjustment):
    """Enterprise discount off the catalogue list price: rate 0.15 pays 85%.

    Not applied to a `price` override, which is already the rate actually paid.
    """

    kind: Literal["discount"]

    @property
    def multiplier(self) -> Decimal:
        return 1 - self.rate


class PremiumOverride(_Adjustment):
    """In-region inference premium on the resolved price: rate 0.10 pays 110%."""

    kind: Literal["premium"]

    @property
    def multiplier(self) -> Decimal:
        return 1 + self.rate


type Override = Annotated[
    PriceOverride | UnpricedOverride | DiscountOverride | PremiumOverride,
    Field(discriminator="kind"),
]


class Overrides(_Frozen):
    overrides: tuple[Override, ...] = ()

    @model_validator(mode="after")
    def _one_entry_per_kind_and_match(self) -> Overrides:
        # price and unpriced are both "the base price decision", so they share a slot.
        seen: set[tuple[str, ConfigMatch | None]] = set()
        for entry in self.overrides:
            slot = ("base" if entry.kind in ("price", "unpriced") else entry.kind, entry.match)
            if slot in seen:
                raise ValueError(f"conflicting {slot[0]} entries for {entry.match}")
            seen.add(slot)
        return self


def load_overrides(path: Path) -> Overrides:
    """Read and validate an overrides file. An empty file means no overrides."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Overrides.model_validate(raw or {})
