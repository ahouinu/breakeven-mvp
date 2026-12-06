from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from breakeven_mvp.contract import RunConfig, Tokens
from breakeven_mvp.pricing.catalogue import Catalogue, load_catalogue
from breakeven_mvp.pricing.mapping import MODEL_MAP
from breakeven_mvp.pricing.overrides import Overrides, TokenPrices
from breakeven_mvp.pricing.price import (
    AmbiguousOverrideError,
    Basis,
    ResolvedPrice,
    Unpriced,
    UnpricedReason,
    cost,
    resolve,
)

CATALOGUE_PATH = Path(__file__).parents[2] / "data/prices/genai_prices_196a8bf8.json"
NONE = Overrides()


@pytest.fixture(scope="module")
def catalogue() -> Catalogue:
    return load_catalogue(CATALOGUE_PATH)


def config(model: str, provider: str = "epoch", effort: str = "high") -> RunConfig:
    return RunConfig(provider=provider, model=model, effort=effort, harness="swe_bench")


def prices(i: str, cr: str, cw: str, o: str) -> TokenPrices:
    return TokenPrices(
        input=Decimal(i), cache_read=Decimal(cr), cache_write=Decimal(cw), output=Decimal(o)
    )


def overrides(*entries: dict[str, Any]) -> Overrides:
    stamped = [{"source": "test", "effective_date": "2026-12-01"} | e for e in entries]
    return Overrides.model_validate({"overrides": stamped})


def match(model: str, **extra: str) -> dict[str, str]:
    return {"provider": "epoch", "model": model} | extra


QWEN_PRICE = {"input": "1.20", "cache_read": "0.24", "cache_write": "1.50", "output": "6"}


def resolved(result: ResolvedPrice | Unpriced) -> ResolvedPrice:
    assert isinstance(result, ResolvedPrice), result
    return result


# --- the committed catalogue -------------------------------------------------------------

EXPECTED = {
    "claude-opus-4-7": prices("5", "0.50", "6.25", "25"),
    "claude-sonnet-4-6": prices("3", "0.30", "3.75", "15"),
    "gemini-3.5-flash": prices("1.50", "0.15", "0", "9"),
    "gpt-5.4-2026-03-05": prices("2.50", "0.25", "0", "15"),
    "gpt-5-2025-08-07": prices("1.25", "0.125", "0", "10"),
    "deepseek-v4-pro": prices("0.66", "0.022", "0", "1.98"),
}


@pytest.mark.parametrize("model", sorted(EXPECTED))
def test_committed_catalogue_resolves_every_priced_fixture_model(
    catalogue: Catalogue, model: str
) -> None:
    result = resolved(resolve(config(model), catalogue, NONE))
    assert result.basis is Basis.CATALOGUE
    assert result.prices == EXPECTED[model]
    for value in result.prices.model_dump().values():
        assert type(value) is Decimal


def test_every_mapped_model_is_priced_or_deliberately_unmapped(catalogue: Catalogue) -> None:
    assert {m for m, ref in MODEL_MAP.items() if ref is not None} == set(EXPECTED)


def test_catalogue_records_its_source(catalogue: Catalogue) -> None:
    assert catalogue.source["commit"] == "196a8bf8"
    assert catalogue.source["path"] == "prices/new_data/v2/data_slim.json"
    assert len(catalogue.source["sha256"]) == 64


def test_catalogue_caveats(catalogue: Catalogue) -> None:
    gpt54 = resolved(resolve(config("gpt-5.4-2026-03-05"), catalogue, NONE)).caveats
    assert any("272000" in c for c in gpt54)
    deepseek = resolved(resolve(config("deepseek-v4-pro"), catalogue, NONE)).caveats
    assert any("time-of-day" in c for c in deepseek)
    assert any("cache_write" in c for c in deepseek)
    opus = resolved(resolve(config("claude-opus-4-7"), catalogue, NONE)).caveats
    assert opus == ()


def test_latest_dated_price_wins_and_time_of_day_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "cat.json"
    path.write_text(
        """{"source": {}, "providers": [{"id": "x", "models": [{"id": "m", "prices": [
          {"prices": {"input_mtok": 1, "cache_read_mtok": 0.1, "output_mtok": 2}},
          {"constraint": {"start_date": "2026-08-17"},
           "prices": {"input_mtok": 3, "cache_read_mtok": 0.3, "output_mtok": 4}},
          {"constraint": {"start_date": "2027-01-01"},
           "prices": {"input_mtok": 9, "cache_read_mtok": 0.9, "output_mtok": 9}},
          {"constraint": {"start_time": "01:00:00Z", "end_time": "04:00:00Z"},
           "prices": {"input_mtok": 6, "cache_read_mtok": 0.6, "output_mtok": 8}}
        ]}]}]}"""
    )
    entry = next(iter(load_catalogue(path).entries.values()))
    assert entry.prices == prices("3", "0.3", "0", "4")


# --- unpriced ----------------------------------------------------------------------------


def test_model_without_first_party_price_is_unpriced(catalogue: Catalogue) -> None:
    result = resolve(config("qwen3.7-max"), catalogue, NONE)
    assert result == Unpriced(reason=UnpricedReason.NO_FIRST_PARTY)


def test_unmapped_model_is_unpriced(catalogue: Catalogue) -> None:
    result = resolve(config("mystery-model-9"), catalogue, NONE)
    assert result == Unpriced(reason=UnpricedReason.UNMAPPED)


def test_explicit_unpriced_beats_the_catalogue(catalogue: Catalogue) -> None:
    ov = overrides({"kind": "unpriced", "match": match("claude-opus-4-7")})
    result = resolve(config("claude-opus-4-7"), catalogue, ov)
    assert isinstance(result, Unpriced)
    assert result.reason is UnpricedReason.EXPLICIT
    assert result.applied == ov.overrides


# --- overrides ---------------------------------------------------------------------------


def test_price_override_prices_an_unpriced_model(catalogue: Catalogue) -> None:
    ov = overrides({"kind": "price", "match": match("qwen3.7-max"), "prices": QWEN_PRICE})
    result = resolved(resolve(config("qwen3.7-max"), catalogue, ov))
    assert result.basis is Basis.OVERRIDE
    assert result.prices == prices("1.20", "0.24", "1.50", "6")
    assert result.applied == ov.overrides
    assert result.caveats == ()


def test_price_override_caveat_reaches_the_resolved_price(catalogue: Catalogue) -> None:
    entry = {"kind": "price", "match": match("qwen3.7-max"), "prices": QWEN_PRICE}
    ov = overrides(entry | {"caveat": "reseller list price"})
    result = resolved(resolve(config("qwen3.7-max"), catalogue, ov))
    assert result.caveats == ("reseller list price",)


def test_price_override_replaces_a_catalogue_price(catalogue: Catalogue) -> None:
    ov = overrides({"kind": "price", "match": match("claude-sonnet-4-6"), "prices": QWEN_PRICE})
    result = resolved(resolve(config("claude-sonnet-4-6"), catalogue, ov))
    assert result.basis is Basis.OVERRIDE
    assert result.prices.input == Decimal("1.20")


def test_enterprise_discount_on_catalogue_price(catalogue: Catalogue) -> None:
    ov = overrides({"kind": "discount", "rate": "0.15"})
    result = resolved(resolve(config("claude-opus-4-7"), catalogue, ov))
    assert result.prices == prices("4.25", "0.425", "5.3125", "21.25")
    assert [e.kind for e in result.applied] == ["discount"]


def test_enterprise_discount_skips_a_price_override(catalogue: Catalogue) -> None:
    ov = overrides(
        {"kind": "price", "match": match("qwen3.7-max"), "prices": QWEN_PRICE},
        {"kind": "discount", "rate": "0.15"},
    )
    result = resolved(resolve(config("qwen3.7-max"), catalogue, ov))
    assert result.prices == prices("1.20", "0.24", "1.50", "6")
    assert [e.kind for e in result.applied] == ["price"]


def test_region_premium_on_a_price_override(catalogue: Catalogue) -> None:
    ov = overrides(
        {"kind": "price", "match": match("qwen3.7-max"), "prices": QWEN_PRICE},
        {"kind": "premium", "rate": "0.10"},
    )
    result = resolved(resolve(config("qwen3.7-max"), catalogue, ov))
    assert result.prices == prices("1.320", "0.264", "1.650", "6.60")
    assert [e.kind for e in result.applied] == ["price", "premium"]


def test_discount_then_premium_on_catalogue_price(catalogue: Catalogue) -> None:
    ov = overrides({"kind": "premium", "rate": "0.10"}, {"kind": "discount", "rate": "0.15"})
    result = resolved(resolve(config("claude-opus-4-7"), catalogue, ov))
    assert result.prices.input == Decimal("4.675")
    assert [e.kind for e in result.applied] == ["discount", "premium"]


def test_adjustments_never_price_an_unpriced_config(catalogue: Catalogue) -> None:
    ov = overrides({"kind": "premium", "rate": "0.10"}, {"kind": "discount", "rate": "0.15"})
    assert isinstance(resolve(config("qwen3.7-max"), catalogue, ov), Unpriced)


# --- specificity -------------------------------------------------------------------------


def test_config_level_adjustment_beats_global(catalogue: Catalogue) -> None:
    ov = overrides(
        {"kind": "premium", "rate": "0.10"},
        {"kind": "premium", "rate": "0.20", "match": match("claude-opus-4-7")},
    )
    opus = resolved(resolve(config("claude-opus-4-7"), catalogue, ov))
    assert opus.prices.input == Decimal("6.00")
    sonnet = resolved(resolve(config("claude-sonnet-4-6"), catalogue, ov))
    assert sonnet.prices.input == Decimal("3.30")


def test_entry_naming_effort_beats_one_that_does_not(catalogue: Catalogue) -> None:
    ov = overrides(
        {"kind": "price", "match": match("qwen3.7-max"), "prices": QWEN_PRICE},
        {"kind": "unpriced", "match": match("qwen3.7-max", effort="high")},
    )
    assert isinstance(resolve(config("qwen3.7-max", effort="high"), catalogue, ov), Unpriced)
    low = resolved(resolve(config("qwen3.7-max", effort="low"), catalogue, ov))
    assert low.basis is Basis.OVERRIDE


def test_equally_specific_matches_raise(catalogue: Catalogue) -> None:
    ov = overrides(
        {"kind": "discount", "rate": "0.15", "match": match("claude-opus-4-7", effort="high")},
        {
            "kind": "discount",
            "rate": "0.20",
            "match": match("claude-opus-4-7", harness="swe_bench"),
        },
    )
    with pytest.raises(AmbiguousOverrideError):
        resolve(config("claude-opus-4-7"), catalogue, ov)


# --- cost --------------------------------------------------------------------------------


def test_reasoning_is_not_double_charged() -> None:
    p = prices("1", "1", "1", "10")
    with_reasoning = Tokens(input_uncached=100, output=1_000, reasoning=800)
    without = Tokens(input_uncached=100, output=1_000)
    assert cost(with_reasoning, p) == cost(without, p) == Decimal("0.0101")


# Hand-worked at the list prices: tokens * $/MTok / 1e6, per kind.
CROSS_CHECK = [
    # Opus 4.7: 100k * 5 + 2M * 0.50 + 50k * 6.25 + 30k * 25 = 2,562,500 → $2.5625
    (
        "claude-opus-4-7",
        Tokens(
            input_uncached=100_000,
            cache_read=2_000_000,
            cache_write=50_000,
            output=30_000,
            reasoning=10_000,
        ),
        "2.5625",
    ),
    # GPT-5.4: 200k * 2.50 + 1M * 0.25 + 40k * 15 = 1,350,000 → $1.35
    (
        "gpt-5.4-2026-03-05",
        Tokens(input_uncached=200_000, cache_read=1_000_000, output=40_000, reasoning=25_000),
        "1.35",
    ),
    # Gemini 3.5 Flash: 300k * 1.50 + 500k * 0.15 + 20k * 9 = 705,000 → $0.705
    (
        "gemini-3.5-flash",
        Tokens(input_uncached=300_000, cache_read=500_000, output=20_000, reasoning=12_000),
        "0.705",
    ),
    # DeepSeek V4 Pro: 1M * 0.66 + 3M * 0.022 + 50k * 1.98 = 825,000 → $0.825
    (
        "deepseek-v4-pro",
        Tokens(input_uncached=1_000_000, cache_read=3_000_000, output=50_000, reasoning=40_000),
        "0.825",
    ),
]


@pytest.mark.parametrize(("model", "tokens", "dollars"), CROSS_CHECK)
def test_cost_cross_check_per_provider(
    catalogue: Catalogue, model: str, tokens: Tokens, dollars: str
) -> None:
    result = resolved(resolve(config(model), catalogue, NONE))
    total = cost(tokens, result.prices)
    assert type(total) is Decimal
    assert total == Decimal(dollars)
