from collections.abc import Sequence
from decimal import Decimal
from fractions import Fraction

import pytest

from breakeven_mvp.analysis.compare import (
    DEFAULT_HOURLY_RATE,
    ConfigOutcomes,
    TaskOutcome,
    Verdict,
    bootstrap_ci,
    compare,
    compare_all,
    pair_seed,
    verdict,
)

SEED = 20261206
FAST = 2_000  # resamples: enough for stable signs on these hand-made cases, and quick


def outcomes(passes: Sequence[int | Fraction], cost: str) -> ConfigOutcomes:
    """One task per entry, IDs t00, t01, ..., every task at the same cost."""
    return {
        f"t{i:02d}": TaskOutcome(pass_rate=Fraction(p), cost=Decimal(cost))
        for i, p in enumerate(passes)
    }


# One golden case per row of the PRD §7 verdict table.
GOLDEN = {
    "1 dominates: cheaper and clearly better": (
        outcomes([1] * 8, "1.00"),
        outcomes([0] * 8, "2.00"),
        Verdict.DOMINATES,
    ),
    "2 dominated: dearer, no better": (
        outcomes([1, 0] * 4, "2.00"),
        outcomes([1, 0] * 4, "1.00"),
        Verdict.DOMINATED,
    ),
    "3 trade-off: dearer and clearly better": (
        outcomes([1] * 8, "2.00"),
        outcomes([0] * 8, "1.00"),
        Verdict.TRADE_OFF,
    ),
    "3 trade-off: cheaper and clearly worse": (
        outcomes([0] * 8, "1.00"),
        outcomes([1] * 8, "2.00"),
        Verdict.TRADE_OFF,
    ),
    "4 inconclusive: cheaper, CI crosses 0": (
        outcomes([1, 0] * 10, "1.00"),
        outcomes([0, 1] * 10, "2.00"),
        Verdict.INCONCLUSIVE,
    ),
}


@pytest.mark.parametrize(("candidate", "baseline", "expected"), GOLDEN.values(), ids=GOLDEN.keys())
def test_golden_verdicts(
    candidate: ConfigOutcomes, baseline: ConfigOutcomes, expected: Verdict
) -> None:
    assert compare(candidate, baseline, seed=SEED, resamples=FAST).verdict is expected


def test_inconclusive_golden_case_really_crosses_zero() -> None:
    candidate, baseline, _ = GOLDEN["4 inconclusive: cheaper, CI crosses 0"]
    result = compare(candidate, baseline, seed=SEED, resamples=FAST)
    assert result.ci_low < 0 < result.ci_high


@pytest.mark.parametrize(
    ("delta_cost", "ci", "expected"),
    [
        ("0", (0.1, 0.3), Verdict.DOMINATES),  # zero cost difference still dominates
        ("0", (0.0, 0.3), Verdict.DOMINATED),  # a lower bound of exactly 0 is not > 0
        ("0", (-0.3, -0.1), Verdict.DOMINATED),  # rule 2 wins over rule 3 at zero cost
        ("1", (-0.1, 0.4), Verdict.DOMINATED),  # noise-level gain at a higher cost
        ("1", (0.1, 0.4), Verdict.TRADE_OFF),
        ("-1", (-0.4, -0.1), Verdict.TRADE_OFF),
        ("-1", (-0.4, 0.0), Verdict.INCONCLUSIVE),  # upper bound of exactly 0 is not < 0
        ("-1", (-0.1, 0.4), Verdict.INCONCLUSIVE),
    ],
)
def test_verdict_rule_boundaries(
    delta_cost: str, ci: tuple[float, float], expected: Verdict
) -> None:
    assert verdict(Decimal(delta_cost), *ci) is expected


def test_verdict_guard_raises_when_no_rule_matches() -> None:
    with pytest.raises(ValueError, match="no verdict rule"):
        verdict(Decimal(-1), float("nan"), float("nan"))


def test_bootstrap_is_deterministic_under_a_seed_and_moves_with_it() -> None:
    deltas = [1.0, 0.0, -1.0, 1.0, 0.5, 0.0, 1.0, -0.5, 0.0, 1.0]
    first = bootstrap_ci(deltas, seed=SEED, resamples=FAST)
    assert bootstrap_ci(deltas, seed=SEED, resamples=FAST) == first
    assert bootstrap_ci(deltas, seed=SEED + 1, resamples=FAST) != first
    low, high = first
    assert low < sum(deltas) / len(deltas) < high


def test_compare_is_deterministic_end_to_end() -> None:
    candidate = outcomes([1, 0, 1, 1, 0, 1], "2.00")
    baseline = outcomes([0, 0, 1, 0, 1, 0], "1.00")
    assert compare(candidate, baseline, seed=SEED, resamples=FAST) == compare(
        candidate, baseline, seed=SEED, resamples=FAST
    )


def test_pairs_only_on_shared_tasks_whatever_the_insertion_order() -> None:
    candidate = {
        "b": TaskOutcome(Fraction(1), Decimal("3")),
        "a": TaskOutcome(Fraction(1), Decimal("3")),
        "only-candidate": TaskOutcome(Fraction(0), Decimal("1000")),
    }
    baseline = {
        "only-baseline": TaskOutcome(Fraction(1), Decimal("0")),
        "a": TaskOutcome(Fraction(0), Decimal("1")),
        "b": TaskOutcome(Fraction(1, 2), Decimal("1")),
    }
    result = compare(candidate, baseline, seed=SEED, resamples=FAST)
    assert result.shared_tasks == 2
    assert result.delta_pass == Fraction(3, 4)
    assert result.delta_cost == Decimal(2)

    reordered = dict(reversed(candidate.items()))
    assert compare(reordered, baseline, seed=SEED, resamples=FAST) == result


def test_no_shared_tasks_raises() -> None:
    with pytest.raises(ValueError, match="share no tasks"):
        compare(outcomes([1], "1"), {"other": TaskOutcome(Fraction(1), Decimal(1))}, seed=SEED)


def test_cost_per_extra_success_and_break_even_hours_by_hand() -> None:
    # Δpass = 3/4 - 1/4 = 1/2 a task; Δcost = $150 a task.
    # Cost per extra success = 150 / (1/2) = $300: 3 h at the default $100/h, 4 h at $75/h.
    candidate = outcomes([1, 1, 1, 0], "200")
    baseline = outcomes([1, 0, 0, 0], "50")
    result = compare(candidate, baseline, seed=SEED, resamples=FAST)
    assert result.delta_pass == Fraction(1, 2)
    assert result.delta_cost == Decimal(150)
    assert result.cost_per_extra_success == Decimal(300)
    assert DEFAULT_HOURLY_RATE == 100
    assert result.break_even_hours == Decimal(3)
    at_75 = compare(candidate, baseline, seed=SEED, resamples=FAST, hourly_rate=Decimal(75))
    assert at_75.break_even_hours == Decimal(4)


def test_hourly_rate_must_be_positive() -> None:
    with pytest.raises(ValueError, match="hourly_rate"):
        compare(outcomes([1], "1"), outcomes([0], "1"), seed=SEED, hourly_rate=Decimal(0))


def test_cost_per_extra_success_keeps_thirds_exact() -> None:
    # Δpass = 1/3, Δcost = $1: $3 an extra success, not 2.9999... via float.
    candidate = outcomes([1, 0, 0], "2")
    baseline = outcomes([0, 0, 0], "1")
    assert compare(candidate, baseline, seed=SEED, resamples=FAST).cost_per_extra_success == 3


@pytest.mark.parametrize("candidate_passes", [[1, 0, 0, 0], [0, 0, 0, 0]], ids=["equal", "worse"])
def test_no_extra_success_gives_none(candidate_passes: list[int]) -> None:
    candidate = outcomes(candidate_passes, "2")
    baseline = outcomes([1, 0, 0, 0], "1")
    result = compare(candidate, baseline, seed=SEED, resamples=FAST)
    assert result.cost_per_extra_success is None
    assert result.break_even_hours is None


def test_saving_gives_negative_cost_per_success_and_no_break_even() -> None:
    candidate = outcomes([1, 1], "1")
    baseline = outcomes([0, 1], "3")
    result = compare(candidate, baseline, seed=SEED, resamples=FAST)
    assert result.cost_per_extra_success == Decimal(-4)
    assert result.break_even_hours is None


def test_task_outcome_from_trials() -> None:
    outcome = TaskOutcome.from_trials(
        [(True, Decimal("1.0")), (False, Decimal("2.0")), (True, Decimal(0))]
    )
    assert outcome.pass_rate == Fraction(2, 3)
    assert outcome.cost == Decimal(1)


def test_task_outcome_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match="outside"):
        TaskOutcome(Fraction(3, 2), Decimal(1))
    with pytest.raises(ValueError, match="at least one"):
        TaskOutcome.from_trials([])


def test_compare_all_order_and_seeds() -> None:
    table = {
        "zeta": outcomes([1, 1, 0, 1], "3"),
        "alpha": outcomes([0, 1, 0, 0], "1"),
        "mid": outcomes([1, 0, 1, 0], "2"),
    }
    results = compare_all(table, seed=SEED, resamples=FAST)
    assert list(results) == [
        ("alpha", "mid"),
        ("alpha", "zeta"),
        ("mid", "alpha"),
        ("mid", "zeta"),
        ("zeta", "alpha"),
        ("zeta", "mid"),
    ]
    assert compare_all(dict(reversed(table.items())), seed=SEED, resamples=FAST) == results
    for (cand, base), result in results.items():
        expected = compare(
            table[cand], table[base], seed=pair_seed(SEED, cand, base), resamples=FAST
        )
        assert result == expected


def test_pair_seed_is_stable_and_direction_sensitive() -> None:
    # Pinned value: a change here would silently change every published CI.
    assert pair_seed(0, "a", "b") == 12702198974586577389
    assert pair_seed(0, "a", "b") != pair_seed(0, "b", "a")
    assert pair_seed(0, "a", "b") != pair_seed(1, "a", "b")
    assert pair_seed(0, "ab", "c") != pair_seed(0, "a", "bc")


def test_compare_all_skips_pairs_without_shared_tasks() -> None:
    table = {"a": outcomes([1], "1"), "b": {"x": TaskOutcome(Fraction(1), Decimal(1))}}
    assert compare_all(table, seed=SEED, resamples=FAST) == {}
