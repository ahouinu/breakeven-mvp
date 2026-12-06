from datetime import date
from decimal import Decimal
from pathlib import Path
from textwrap import dedent

import pytest
from pydantic import ValidationError

from breakeven_mvp.contract import RunConfig
from breakeven_mvp.pricing.overrides import ConfigMatch, Overrides, PriceOverride, load_overrides

PRICES = {"input": "1.25", "cache_read": "0.25", "cache_write": "0", "output": "5"}


def entry(kind: str = "price", **changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "kind": kind,
        "match": {"provider": "epoch", "model": "qwen3.7-max"},
        "source": "vendor quote",
        "effective_date": "2026-12-01",
    }
    if kind == "price":
        base["prices"] = PRICES
    if kind in ("premium", "discount"):
        base["rate"] = "0.10"
    return base | changes


def test_loads_each_kind_from_yaml(tmp_path: Path) -> None:
    path = tmp_path / "overrides.yaml"
    path.write_text(
        dedent("""\
        overrides:
          - kind: price
            match: {provider: epoch, model: qwen3.7-max}
            source: vendor quote
            effective_date: 2026-12-01
            prices: {input: "1.25", cache_read: "0.25", cache_write: "0", output: "5"}
          - kind: premium
            match: {provider: epoch, model: qwen3.7-max}
            source: in-region inference
            effective_date: 2026-12-01
            rate: "0.10"
          - kind: discount
            source: enterprise agreement
            effective_date: 2026-12-01
            rate: "0.15"
          - kind: unpriced
            match: {provider: epoch, model: glm-5.2}
            source: no first-party price
            effective_date: 2026-12-01
        """)
    )
    first, premium, discount, unpriced = load_overrides(path).overrides
    assert isinstance(first, PriceOverride)
    assert first.prices.input == Decimal("1.25")
    assert first.effective_date == date(2026, 12, 1)
    assert premium.kind == "premium" and premium.multiplier == Decimal("1.10")
    assert discount.kind == "discount" and discount.multiplier == Decimal("0.85")
    assert discount.match is None
    assert unpriced.kind == "unpriced"


def test_empty_file_means_no_overrides(tmp_path: Path) -> None:
    path = tmp_path / "overrides.yaml"
    path.write_text("")
    assert load_overrides(path) == Overrides()


def test_float_money_is_refused() -> None:
    with pytest.raises(ValidationError, match="quoted string"):
        Overrides.model_validate({"overrides": [entry(prices=PRICES | {"output": 5.0})]})


def test_every_token_kind_must_be_priced() -> None:
    missing = {k: v for k, v in PRICES.items() if k != "cache_write"}
    with pytest.raises(ValidationError, match="cache_write"):
        Overrides.model_validate({"overrides": [entry(prices=missing)]})


@pytest.mark.parametrize("field", ["source", "effective_date"])
def test_source_and_date_are_required(field: str) -> None:
    bad = entry()
    del bad[field]
    with pytest.raises(ValidationError):
        Overrides.model_validate({"overrides": [bad]})


def test_conflicting_base_decisions_are_refused() -> None:
    with pytest.raises(ValidationError, match="conflicting base"):
        Overrides.model_validate({"overrides": [entry(), entry("unpriced")]})


def test_a_price_and_a_premium_may_share_a_match() -> None:
    assert len(Overrides.model_validate({"overrides": [entry(), entry("premium")]}).overrides) == 2


def test_match_wildcards_effort_and_harness() -> None:
    config = RunConfig(provider="epoch", model="qwen3.7-max", effort="max", harness="h")
    assert ConfigMatch(provider="epoch", model="qwen3.7-max").matches(config)
    assert not ConfigMatch(provider="epoch", model="qwen3.7-max", effort="high").matches(config)
    assert not ConfigMatch(provider="anthropic", model="qwen3.7-max").matches(config)


def test_a_price_and_a_discount_may_share_a_match() -> None:
    assert len(Overrides.model_validate({"overrides": [entry(), entry("discount")]}).overrides) == 2


@pytest.mark.parametrize("kind", ["discount", "premium"])
def test_one_global_adjustment_per_kind(kind: str) -> None:
    with pytest.raises(ValidationError, match=f"conflicting {kind}"):
        Overrides.model_validate(
            {"overrides": [entry(kind, match=None), entry(kind, match=None, rate="0.2")]}
        )


@pytest.mark.parametrize("rate", ["0", "1", "1.5", "-0.1"])
def test_rate_is_a_fraction(rate: str) -> None:
    with pytest.raises(ValidationError):
        Overrides.model_validate({"overrides": [entry("discount", rate=rate)]})


def test_base_decisions_need_a_match() -> None:
    with pytest.raises(ValidationError):
        Overrides.model_validate({"overrides": [entry(match=None)]})


def test_committed_qwen_override_is_the_openrouter_reseller_price() -> None:
    committed = load_overrides(Path(__file__).parents[2] / "data/price_overrides.yaml")
    qwen = RunConfig(provider="epoch", model="qwen3.7-max", effort="default", harness="h")
    (entry,) = [e for e in committed.overrides if e.match is not None and e.match.matches(qwen)]
    assert isinstance(entry, PriceOverride)
    # OpenRouter's set dated 2026-10-19, the one in force at the 2026-12-04 catalogue pin.
    assert entry.prices.model_dump() == {
        "input": Decimal("1.475"),
        "cache_read": Decimal("0.295"),
        "cache_write": Decimal("1.84375"),
        "output": Decimal("4.425"),
    }
    assert entry.effective_date == date(2026, 10, 19)
    assert entry.source.startswith("reseller list price, not first-party")
    assert entry.caveat is not None and "reseller" in entry.caveat
