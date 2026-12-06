"""Display rules shared by the plain and rich renderers."""

from decimal import Decimal
from fractions import Fraction

import pytest

from breakeven_mvp.analysis.aggregate import PairSummary
from breakeven_mvp.analysis.compare import BANDS, Verdict
from breakeven_mvp.report import break_even, break_even_for, extra_success_cost


def _pair(ci_low: float) -> PairSummary:
    return PairSummary(
        candidate="c",
        baseline="b",
        shared_tasks=10,
        delta_pass=Fraction(1, 10),
        ci_low=ci_low,
        ci_high=0.2,
        delta_cost=Decimal("1.5"),
        cost_per_extra_success=Decimal("15"),
        break_even_hours=dict.fromkeys(BANDS, Decimal("0.25")),
        verdict=Verdict.TRADE_OFF,
    )


@pytest.mark.parametrize(
    ("hours", "text"),
    [
        (None, "-"),
        (Decimal("0.001"), "<1 min"),
        (Decimal("0.2345"), "14 min"),
        (Decimal("0.999"), "60 min"),
        (Decimal(1), "1.00h"),
        (Decimal("2.345"), "2.34h"),
    ],
)
def test_break_even_is_minutes_under_an_hour_else_hours(hours: Decimal | None, text: str) -> None:
    assert break_even(hours) == text


def test_cost_per_extra_success_and_break_even_show_only_for_a_real_gain() -> None:
    assert extra_success_cost(_pair(0.01)) == "+$15.00"
    assert break_even_for(_pair(0.01), "ops") == "15 min"
    for ci_low in (0.0, -0.05):
        assert extra_success_cost(_pair(ci_low)) == "-"
        assert break_even_for(_pair(ci_low), "ops") == "-"
