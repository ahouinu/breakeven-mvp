"""Compare two configs on their shared tasks: paired bootstrap, cost per extra success, verdict.

Pure functions, no I/O. Aggregation builds a `ConfigOutcomes` per config and hands them here.

Statistics follow PRD §4 and §7:

- Per-task pass is the mean over that task's scored trials.
- Configs pair only on the intersection of their task IDs, taken in sorted order.
- The bootstrap resamples tasks (not trials) with replacement, using `random.Random(seed)`.
- The 95% CI is the 2.5th and 97.5th percentile of the resampled mean differences, from
  `statistics.quantiles(n=40, method="inclusive")`: cut points 1 and 39 of 40, with linear
  interpolation between order statistics.
"""

import hashlib
import math
import random
import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

DEFAULT_RESAMPLES = 10_000

RATE_ROLE = "engineering"
DEFAULT_HOURLY_RATE = Decimal(100)
"""The one assumed loaded hourly rate, USD, for `RATE_ROLE` time (PRD §7). Break-even time is
expressed against it. It is an assumption for scale, not a valuation of anyone's work."""


def rate_assumption(hourly_rate: Decimal) -> str:
    """The single line every output states once, in its header or caveats."""
    return (
        f"Break-even time assumes {RATE_ROLE} time at ${hourly_rate}/h "
        "(an assumption, not a valuation)."
    )


@dataclass(frozen=True, slots=True)
class TaskOutcome:
    """One config's result on one task, over its scored trials."""

    pass_rate: Fraction
    cost: Decimal
    """Mean cost per trial, USD."""

    def __post_init__(self) -> None:
        if not 0 <= self.pass_rate <= 1:
            raise ValueError(f"pass_rate {self.pass_rate} is outside [0, 1]")

    @classmethod
    def from_trials(cls, trials: Iterable[tuple[bool, Decimal]]) -> TaskOutcome:
        """Build from `(passed, cost)` per scored trial. Unscored trials must be dropped first."""
        rows = list(trials)
        if not rows:
            raise ValueError("a task needs at least one scored trial")
        passes = sum(1 for passed, _ in rows if passed)
        cost = sum((c for _, c in rows), Decimal(0)) / len(rows)
        return cls(pass_rate=Fraction(passes, len(rows)), cost=cost)


type ConfigOutcomes = Mapping[str, TaskOutcome]
"""`task_id -> TaskOutcome` for one config."""


class Verdict(StrEnum):
    DOMINATES = "dominates"
    DOMINATED = "dominated"
    TRADE_OFF = "trade_off"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True, slots=True)
class PairResult:
    """Candidate vs baseline over their shared tasks. Every delta is candidate minus baseline."""

    shared_tasks: int
    delta_pass: Fraction
    """Exact mean difference in per-task pass rate."""
    ci_low: float
    ci_high: float
    """Paired bootstrap 95% CI on `delta_pass`."""
    delta_cost: Decimal
    """Mean cost per task, USD."""
    cost_per_extra_success: Decimal | None
    """`delta_cost / delta_pass`; None when `delta_pass <= 0`. Negative when the candidate saves."""
    break_even_hours: Decimal | None
    """`cost_per_extra_success / hourly_rate`; None unless that is positive."""
    verdict: Verdict


def verdict(delta_cost: Decimal, ci_low: float, ci_high: float) -> Verdict:
    """PRD §7 verdict table, checked in order; the first match wins."""
    if delta_cost <= 0 and ci_low > 0:
        return Verdict.DOMINATES
    if delta_cost >= 0 and ci_low <= 0:
        return Verdict.DOMINATED
    if (delta_cost > 0 and ci_low > 0) or (delta_cost < 0 and ci_high < 0):
        return Verdict.TRADE_OFF
    if delta_cost < 0 and ci_low <= 0 <= ci_high:
        return Verdict.INCONCLUSIVE
    raise ValueError(f"no verdict rule matches: delta_cost={delta_cost}, CI=[{ci_low}, {ci_high}]")


def bootstrap_ci(
    deltas: list[float], *, seed: int, resamples: int = DEFAULT_RESAMPLES
) -> tuple[float, float]:
    """95% CI on the mean of per-task deltas, resampling tasks with replacement."""
    if not deltas:
        raise ValueError("cannot bootstrap over zero tasks")
    if resamples < 2:
        raise ValueError("need at least 2 resamples")
    rng = random.Random(seed)
    n = len(deltas)
    means = [math.fsum(rng.choices(deltas, k=n)) / n for _ in range(resamples)]
    cuts = statistics.quantiles(means, n=40, method="inclusive")
    return cuts[0], cuts[-1]


def compare(
    candidate: ConfigOutcomes,
    baseline: ConfigOutcomes,
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    hourly_rate: Decimal = DEFAULT_HOURLY_RATE,
) -> PairResult:
    """Compare candidate against baseline on the tasks both have outcomes for."""
    if hourly_rate <= 0:
        raise ValueError(f"hourly_rate must be positive, got {hourly_rate}")
    shared = sorted(candidate.keys() & baseline.keys())
    if not shared:
        raise ValueError("candidate and baseline share no tasks")
    n = len(shared)

    pass_deltas = [candidate[t].pass_rate - baseline[t].pass_rate for t in shared]
    delta_pass = sum(pass_deltas, Fraction(0)) / n
    ci_low, ci_high = bootstrap_ci([float(d) for d in pass_deltas], seed=seed, resamples=resamples)

    delta_cost = sum((candidate[t].cost - baseline[t].cost for t in shared), Decimal(0)) / n

    cost_per_extra_success: Decimal | None = None
    if delta_pass > 0:
        # Divide by the exact Fraction without rounding it through float first.
        cost_per_extra_success = delta_cost * delta_pass.denominator / delta_pass.numerator

    break_even_hours: Decimal | None = None
    if cost_per_extra_success is not None and cost_per_extra_success > 0:
        break_even_hours = cost_per_extra_success / hourly_rate

    return PairResult(
        shared_tasks=n,
        delta_pass=delta_pass,
        ci_low=ci_low,
        ci_high=ci_high,
        delta_cost=delta_cost,
        cost_per_extra_success=cost_per_extra_success,
        break_even_hours=break_even_hours,
        verdict=verdict(delta_cost, ci_low, ci_high),
    )


def pair_seed(seed: int, candidate: str, baseline: str) -> int:
    """A per-pair seed that is stable across processes (unlike `hash()`, which is salted)."""
    key = f"{seed}\x00{candidate}\x00{baseline}".encode()
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "big")


def compare_all(
    outcomes: Mapping[str, ConfigOutcomes],
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    hourly_rate: Decimal = DEFAULT_HOURLY_RATE,
) -> dict[tuple[str, str], PairResult]:
    """Every ordered pair `(candidate, baseline)`, labels sorted, candidate-major.

    Pairs that share no tasks are skipped.
    """
    labels = sorted(outcomes)
    results: dict[tuple[str, str], PairResult] = {}
    for cand in labels:
        for base in labels:
            if cand == base or not (outcomes[cand].keys() & outcomes[base].keys()):
                continue
            results[cand, base] = compare(
                outcomes[cand],
                outcomes[base],
                seed=pair_seed(seed, cand, base),
                resamples=resamples,
                hourly_rate=hourly_rate,
            )
    return results
