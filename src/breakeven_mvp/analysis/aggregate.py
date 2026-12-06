"""Aggregate: per-config metrics and every ordered pair, in one immutable result.

Statistics follow PRD §4 and §7. A task's pass rate and cost are the means over its scored
trials; a config's pass rate and cost per task are the means over its tasks. Cost per
success is cost per task divided by pass rate. Unpriced configs keep their pass rate but
take no part in cost comparisons, so their pairs are skipped.

Task keys are `scenario/task_id`, so configs from different scenarios share no tasks and are
never paired. Every collection in `PipelineResult` is sorted, so the result serialises the
same way on every run.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from decimal import Decimal
from fractions import Fraction

from pydantic import BaseModel, ConfigDict

from breakeven_mvp.analysis.compare import (
    DEFAULT_HOURLY_RATE,
    DEFAULT_RESAMPLES,
    ConfigOutcomes,
    TaskOutcome,
    Verdict,
    bootstrap_ci,
    compare_all,
    pair_seed,
)
from breakeven_mvp.analysis.validate import QuarantineEntry, Validated
from breakeven_mvp.contract import EvalRecord, RunConfig
from breakeven_mvp.pricing.catalogue import Catalogue
from breakeven_mvp.pricing.overrides import Override, Overrides
from breakeven_mvp.pricing.price import (
    Basis,
    ResolvedPrice,
    Unpriced,
    UnpricedReason,
    cost,
    resolve,
)

FIXED_CAVEATS = (
    "Catalogue prices are first-party list prices at the pinned catalogue date, standard tier, "
    "off-peak rate (PRD §6). Override prices are listed under Overrides applied.",
    "Runs routed through epoch/ are priced at the model's list price (first-party, or the "
    "override stated); that is an assumption.",
)


def label(config: RunConfig) -> str:
    """Stable, readable config label: `provider/model@effort [harness]`."""
    return f"{config.provider}/{config.model}@{config.effort} [{config.harness}]"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ConfigSummary(_Frozen):
    label: str
    scenario_id: str
    config: RunConfig
    tasks: int
    """Tasks with at least one scored trial."""
    trials: int
    """Scored trials."""
    passes: int
    """Scored trials that passed."""
    pass_rate: Fraction
    """Mean over tasks of the per-task mean over trials."""
    ci_low: float
    ci_high: float
    """Bootstrap 95% CI on `pass_rate`, resampling tasks (unpaired; for plotting whiskers)."""
    basis: Basis | None
    """Where the price came from; None when unpriced."""
    unpriced_reason: UnpricedReason | None
    cost_per_task: Decimal | None
    cost_per_success: Decimal | None
    """`cost_per_task / pass_rate`; None when unpriced or nothing passed."""
    unscored_trials: int
    unscored_spend: Decimal | None
    """What the unscored trials cost; None when unpriced."""
    applied: tuple[Override, ...]
    caveats: tuple[str, ...]

    @property
    def priced(self) -> bool:
        return self.unpriced_reason is None


class PairSummary(_Frozen):
    """Candidate vs baseline, both priced, over their shared tasks. Deltas are cand - base."""

    candidate: str
    baseline: str
    shared_tasks: int
    delta_pass: Fraction
    ci_low: float
    ci_high: float
    delta_cost: Decimal
    cost_per_extra_success: Decimal | None
    break_even_hours: Decimal | None
    """Staff time each extra success must save to pay for itself, at `hourly_rate`."""
    verdict: Verdict


class PipelineResult(_Frozen):
    seed: int
    resamples: int
    hourly_rate: Decimal
    """The one assumed hourly rate break-even time is expressed against (USD per hour)."""
    configs: tuple[ConfigSummary, ...]
    """Sorted by label."""
    pairs: tuple[PairSummary, ...]
    """Every ordered pair of priced configs sharing tasks, candidate-major by label."""
    baselines: dict[str, str]
    """Scenario → the baseline config label the report compares against."""
    quarantine: tuple[QuarantineEntry, ...]
    quarantine_counts: dict[str, int]
    """Reason → count, sorted by reason."""
    overrides_applied: tuple[Override, ...]
    """Every override entry applied to any config, in file order."""
    caveats: tuple[str, ...]
    """Fixed caveats, then every catalogue caveat of a priced config, sorted."""

    def config(self, label: str) -> ConfigSummary:
        for summary in self.configs:
            if summary.label == label:
                return summary
        raise KeyError(label)


class UnknownBaselineError(ValueError):
    """`--baseline` names no priced config."""


def _task_key(record: EvalRecord) -> str:
    return f"{record.scenario_id}/{record.task_id}"


def _summarise(
    config: RunConfig,
    scored: list[EvalRecord],
    unscored: list[EvalRecord],
    price: ResolvedPrice | Unpriced,
    *,
    seed: int,
    resamples: int,
) -> tuple[ConfigSummary, ConfigOutcomes]:
    by_task: dict[str, list[EvalRecord]] = defaultdict(list)
    for record in scored:
        by_task[_task_key(record)].append(record)
    tasks = sorted(by_task)
    per_task = [Fraction(sum(bool(r.passed) for r in by_task[t]), len(by_task[t])) for t in tasks]
    pass_rate = sum(per_task, Fraction(0)) / len(tasks)
    # Empty baseline label: a config's own seed never collides with a pair's.
    ci_low, ci_high = bootstrap_ci(
        [float(x) for x in per_task], seed=pair_seed(seed, label(config), ""), resamples=resamples
    )

    outcomes: dict[str, TaskOutcome] = {}
    cost_per_task = cost_per_success = unscored_spend = None
    if isinstance(price, ResolvedPrice):
        outcomes = {
            t: TaskOutcome.from_trials(
                (bool(r.passed), cost(r.tokens, price.prices)) for r in by_task[t]
            )
            for t in tasks
        }
        cost_per_task = sum((o.cost for o in outcomes.values()), Decimal(0)) / len(tasks)
        if pass_rate > 0:
            cost_per_success = cost_per_task * pass_rate.denominator / pass_rate.numerator
        unscored_spend = sum((cost(r.tokens, price.prices) for r in unscored), Decimal(0))

    summary = ConfigSummary(
        label=label(config),
        scenario_id=scored[0].scenario_id,
        config=config,
        tasks=len(tasks),
        trials=len(scored),
        passes=sum(bool(r.passed) for r in scored),
        pass_rate=pass_rate,
        ci_low=ci_low,
        ci_high=ci_high,
        basis=price.basis if isinstance(price, ResolvedPrice) else None,
        unpriced_reason=price.reason if isinstance(price, Unpriced) else None,
        cost_per_task=cost_per_task,
        cost_per_success=cost_per_success,
        unscored_trials=len(unscored),
        unscored_spend=unscored_spend,
        applied=price.applied,
        caveats=price.caveats if isinstance(price, ResolvedPrice) else (),
    )
    return summary, outcomes


def _baselines(configs: Iterable[ConfigSummary], requested: str | None) -> dict[str, str]:
    """Per scenario, the cheapest priced config by cost per task; `requested` overrides its own
    scenario. Ties break on label."""
    priced = [c for c in configs if c.cost_per_task is not None]
    chosen: dict[str, str] = {}
    for summary in sorted(priced, key=lambda c: (c.scenario_id, c.cost_per_task, c.label)):
        chosen.setdefault(summary.scenario_id, summary.label)
    if requested is not None:
        match = [c for c in priced if c.label == requested]
        if not match:
            raise UnknownBaselineError(
                f"--baseline {requested!r} is not a priced config; choose one of: "
                + ", ".join(sorted(c.label for c in priced))
            )
        chosen[match[0].scenario_id] = requested
    return dict(sorted(chosen.items()))


def aggregate(
    validated: Validated,
    catalogue: Catalogue,
    overrides: Overrides,
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    baseline: str | None = None,
    hourly_rate: Decimal = DEFAULT_HOURLY_RATE,
) -> PipelineResult:
    scored: dict[RunConfig, list[EvalRecord]] = defaultdict(list)
    for record in validated.scored:
        scored[record.config].append(record)
    unscored: dict[RunConfig, list[EvalRecord]] = defaultdict(list)
    for record in validated.unscored:
        unscored[record.config].append(record)

    summaries: list[ConfigSummary] = []
    outcomes: dict[str, ConfigOutcomes] = {}
    # A config with only unscored trials has no metrics; its spend still shows in quarantine.
    for config in sorted(scored, key=label):
        price = resolve(config, catalogue, overrides)
        summary, config_outcomes = _summarise(
            config, scored[config], unscored[config], price, seed=seed, resamples=resamples
        )
        summaries.append(summary)
        if summary.priced:
            outcomes[summary.label] = config_outcomes

    pairs = tuple(
        PairSummary(
            candidate=cand,
            baseline=base,
            shared_tasks=r.shared_tasks,
            delta_pass=r.delta_pass,
            ci_low=r.ci_low,
            ci_high=r.ci_high,
            delta_cost=r.delta_cost,
            cost_per_extra_success=r.cost_per_extra_success,
            break_even_hours=r.break_even_hours,
            verdict=r.verdict,
        )
        for (cand, base), r in compare_all(
            outcomes, seed=seed, resamples=resamples, hourly_rate=hourly_rate
        ).items()
    )

    used = [entry for s in summaries for entry in s.applied]
    applied = tuple(entry for entry in overrides.overrides if entry in used)
    caveats = FIXED_CAVEATS + tuple(sorted({c for s in summaries if s.priced for c in s.caveats}))
    counts: Mapping[str, int] = Counter(str(q.reason) for q in validated.quarantine)

    return PipelineResult(
        seed=seed,
        resamples=resamples,
        hourly_rate=hourly_rate,
        configs=tuple(summaries),
        pairs=pairs,
        baselines=_baselines(summaries, baseline),
        quarantine=validated.quarantine,
        quarantine_counts=dict(sorted(counts.items())),
        overrides_applied=applied,
        caveats=caveats,
    )
