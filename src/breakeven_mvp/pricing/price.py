"""Price a config and its tokens. Every number is `Decimal`.

`resolve` applies, in order: the base decision (a `price` override, else the first-party
catalogue entry via the mapping table, else unpriced; an `unpriced` override wins over the
catalogue too), then the enterprise `discount` (catalogue basis only, since a `price`
override is already the rate paid), then the in-region `premium` (every resolved price).

Within one kind, the most specific matching entry wins: one naming effort or harness beats
one that doesn't, and any config-level entry beats a global one. Two equally specific
matches are an error, never a silent pick.
"""

from collections.abc import Sequence
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from breakeven_mvp.contract import RunConfig, Tokens
from breakeven_mvp.pricing.catalogue import Catalogue
from breakeven_mvp.pricing.mapping import MODEL_MAP, catalogue_ref
from breakeven_mvp.pricing.overrides import (
    DiscountOverride,
    Override,
    Overrides,
    PremiumOverride,
    PriceOverride,
    TokenPrices,
    UnpricedOverride,
)

MTOK = Decimal(1_000_000)


class Basis(StrEnum):
    CATALOGUE = "catalogue"
    OVERRIDE = "override"


class UnpricedReason(StrEnum):
    NO_FIRST_PARTY = "no_first_party"
    EXPLICIT = "explicit_unpriced"
    UNMAPPED = "unmapped_model"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ResolvedPrice(_Frozen):
    prices: TokenPrices
    basis: Basis
    applied: tuple[Override, ...] = ()
    """Every override entry that shaped this price, in the order applied."""
    caveats: tuple[str, ...] = ()


class Unpriced(_Frozen):
    reason: UnpricedReason
    applied: tuple[Override, ...] = ()


class AmbiguousOverrideError(ValueError):
    """Two equally specific override entries of one kind match the same config."""


def _specificity(entry: Override) -> int:
    match = entry.match
    if match is None:
        return 0
    return 1 + (match.effort is not None) + (match.harness is not None)


def _most_specific[T: Override](entries: Sequence[T], config: RunConfig, kind: str) -> T | None:
    matching = [e for e in entries if e.match is None or e.match.matches(config)]
    if not matching:
        return None
    best = max(_specificity(e) for e in matching)
    top = [e for e in matching if _specificity(e) == best]
    if len(top) > 1:
        raise AmbiguousOverrideError(
            f"{len(top)} equally specific {kind} entries match {config}: "
            + "; ".join(str(e.match) for e in top)
        )
    return top[0]


def _scale(prices: TokenPrices, multiplier: Decimal) -> TokenPrices:
    return TokenPrices(
        input=prices.input * multiplier,
        cache_read=prices.cache_read * multiplier,
        cache_write=prices.cache_write * multiplier,
        output=prices.output * multiplier,
    )


def resolve(
    config: RunConfig, catalogue: Catalogue, overrides: Overrides
) -> ResolvedPrice | Unpriced:
    entries = overrides.overrides
    base = _most_specific(
        [e for e in entries if isinstance(e, PriceOverride | UnpricedOverride)], config, "base"
    )
    if isinstance(base, UnpricedOverride):
        return Unpriced(reason=UnpricedReason.EXPLICIT, applied=(base,))

    applied: list[Override] = []
    caveats: tuple[str, ...] = ()
    if isinstance(base, PriceOverride):
        prices, basis = base.prices, Basis.OVERRIDE
        caveats = (base.caveat,) if base.caveat else ()
        applied.append(base)
    else:
        ref = catalogue_ref(config.model)
        if ref is None:
            known = config.model in MODEL_MAP
            return Unpriced(
                reason=UnpricedReason.NO_FIRST_PARTY if known else UnpricedReason.UNMAPPED
            )
        entry = catalogue.get(ref)
        if entry is None:
            raise LookupError(f"mapped catalogue entry {ref} is missing from the catalogue")
        prices, basis, caveats = entry.prices, Basis.CATALOGUE, entry.caveats

    if basis is Basis.CATALOGUE:
        discount = _most_specific(
            [e for e in entries if isinstance(e, DiscountOverride)], config, "discount"
        )
        if discount is not None:
            prices = _scale(prices, discount.multiplier)
            applied.append(discount)

    premium = _most_specific(
        [e for e in entries if isinstance(e, PremiumOverride)], config, "premium"
    )
    if premium is not None:
        prices = _scale(prices, premium.multiplier)
        applied.append(premium)

    return ResolvedPrice(prices=prices, basis=basis, applied=tuple(applied), caveats=caveats)


def cost(tokens: Tokens, prices: TokenPrices) -> Decimal:
    """Dollars for `tokens`. Reasoning is inside `output` and is never added again."""
    return (
        tokens.input_uncached * prices.input
        + tokens.cache_read * prices.cache_read
        + tokens.cache_write * prices.cache_write
        + tokens.output * prices.output
    ) / MTOK
