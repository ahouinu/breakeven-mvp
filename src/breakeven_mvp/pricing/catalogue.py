"""Load the pinned genai-prices catalogue and pick each entry's standard list price.

The committed file is a trimmed copy of `prices/new_data/v2/data_slim.json` at the commit
its `source` header names. A model's `prices` is either one price set or a list of
`{constraint, prices}`. A constraint is a `start_date` (a dated price change) or a time of
day (`start_time`/`end_time`, e.g. DeepSeek's weekday peak). The standard rate is the
latest dated set in force at the pin, ignoring time-of-day sets. A tiered price
`{base, tiers}` resolves to `base`. `price_variants` (batch, flex, priority) were trimmed:
the pipeline prices the standard tier only.

Numbers are parsed straight to `Decimal`, so no price passes through binary floating point.
"""

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from breakeven_mvp.pricing.mapping import CatalogueRef
from breakeven_mvp.pricing.overrides import TokenPrices

DEFAULT_CATALOGUE = Path("data/prices/genai_prices_196a8bf8.json")
PIN_DATE = date(2026, 12, 4)
"""The pinned commit's date: the one price date for every config (PRD §6)."""

_FIELDS = {
    "input": "input_mtok",
    "cache_read": "cache_read_mtok",
    "cache_write": "cache_write_mtok",
    "output": "output_mtok",
}
_TIME_OF_DAY = ("start_time", "end_time")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CatalogueEntry(_Frozen):
    prices: TokenPrices
    caveats: tuple[str, ...] = ()


class Catalogue(_Frozen):
    source: Mapping[str, str]
    entries: Mapping[CatalogueRef, CatalogueEntry]

    def get(self, ref: CatalogueRef) -> CatalogueEntry | None:
        return self.entries.get(ref)


def _start_date(item: Mapping[str, Any]) -> date:
    constraint = item.get("constraint") or {}
    start = constraint.get("start_date")
    return date.fromisoformat(start) if start else date.min


def _standard_set(name: str, prices: Any, pin: date) -> tuple[Mapping[str, Any], list[str]]:
    """The price set in force at `pin`, off-peak, and caveats about what was passed over."""
    if isinstance(prices, Mapping):
        return prices, []
    caveats: list[str] = []
    dated = []
    for item in prices:
        constraint = item.get("constraint") or {}
        if any(key in constraint for key in _TIME_OF_DAY):
            window = f"{constraint.get('start_time')} to {constraint.get('end_time')}"
            caveats.append(f"{name}: time-of-day rate {window} ignored; the base rate is used")
            continue
        unknown = set(constraint) - {"start_date"}
        if unknown:
            raise ValueError(f"{name}: unsupported price constraint {sorted(unknown)}")
        if _start_date(item) <= pin:
            dated.append(item)
    if not dated:
        raise ValueError(f"{name}: no price in force at {pin}")
    latest = max(dated, key=_start_date)
    if sum(_start_date(item) == _start_date(latest) for item in dated) > 1:
        raise ValueError(f"{name}: two price sets start on {_start_date(latest)}")
    return latest["prices"], caveats


def _entry(name: str, prices: Any, pin: date) -> CatalogueEntry:
    chosen, caveats = _standard_set(name, prices, pin)
    values: dict[str, Decimal] = {}
    for field, key in _FIELDS.items():
        value = chosen.get(key)
        if value is None:
            if field in ("input", "output"):
                raise ValueError(f"{name}: no {key}")
            caveats.append(f"{name}: catalogue lists no {key}; priced at 0")
            value = Decimal(0)
        elif isinstance(value, Mapping):
            for tier in value.get("tiers", ()):
                caveats.append(
                    f"{name}: {key} rises to {tier['price']} above {tier['start']} tokens "
                    "per request; the base tier is used"
                )
            value = value["base"]
        values[field] = value
    return CatalogueEntry(prices=TokenPrices.model_validate(values), caveats=tuple(caveats))


def load_catalogue(path: Path = DEFAULT_CATALOGUE, pin: date = PIN_DATE) -> Catalogue:
    """Read the trimmed catalogue, resolving every entry to its standard rate at `pin`."""
    raw = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal, parse_int=Decimal)
    entries: dict[CatalogueRef, CatalogueEntry] = {}
    for provider in raw["providers"]:
        for model in provider["models"]:
            ref = CatalogueRef(provider=provider["id"], model=model["id"])
            entries[ref] = _entry(f"{ref.provider}/{ref.model}", model["prices"], pin)
    return Catalogue(source=raw["source"], entries=entries)
