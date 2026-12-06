"""Plain-text CLI report over a `PipelineResult`. Pure formatting: every number is precomputed."""

from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

from cost_pipeline.analysis.aggregate import ConfigSummary, PairSummary, PipelineResult
from cost_pipeline.analysis.compare import BANDS
from cost_pipeline.pricing.overrides import Override

UNPRICED = "unpriced"


def usd(value: Decimal | None, places: int = 4) -> str:
    if value is None:
        return "-"
    return "$" + str(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN))


def signed_usd(value: Decimal | None, places: int = 4) -> str:
    if value is None:
        return "-"
    text = usd(abs(value), places)
    return ("-" if value < 0 else "+") + text


def pct(value: Fraction | float) -> str:
    return f"{float(value) * 100:.1f}%"


def pp(value: Fraction | float) -> str:
    return f"{float(value) * 100:+.1f}pp"


def break_even(value: Decimal | None) -> str:
    """Break-even staff time: whole minutes under an hour (`14 min`), else hours (`1.25h`)."""
    if value is None:
        return "-"
    if value < 1:
        minutes = (value * 60).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
        return "<1 min" if minutes == 0 else f"{minutes} min"
    return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_EVEN)}h"


def real_gain(pair: PairSummary) -> bool:
    """The pass-rate gain is real: the 95% CI lower bound is above 0."""
    return pair.ci_low > 0


def extra_success_cost(pair: PairSummary) -> str:
    """Cost per extra success, shown only for a real gain."""
    return signed_usd(pair.cost_per_extra_success, 2) if real_gain(pair) else "-"


def break_even_for(pair: PairSummary, band: str) -> str:
    """Break-even time for one band. It divides the cost per extra success, so it shows only
    when that does."""
    return break_even(pair.break_even_hours[band]) if real_gain(pair) else "-"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]

    def line(cells: list[str]) -> str:
        first, *rest = cells
        parts = [first.ljust(widths[0])] + [
            c.rjust(w) for c, w in zip(rest, widths[1:], strict=True)
        ]
        return "  ".join(parts).rstrip()

    return [line(header), line(["-" * w for w in widths]), *(line(r) for r in rows)]


def _config_rows(configs: tuple[ConfigSummary, ...]) -> list[str]:
    rows = [
        [
            c.label,
            str(c.tasks),
            str(c.trials),
            pct(c.pass_rate),
            usd(c.cost_per_task),
            usd(c.cost_per_success),
            UNPRICED if not c.priced else str(c.basis),
        ]
        for c in configs
    ]
    header = ["config", "tasks", "trials", "pass", "cost/task", "cost/success", "price"]
    return _table(header, rows)


def _pair_rows(pairs: list[PairSummary]) -> list[str]:
    band_names = [f"BE {name} ${rate}/h" for name, rate in BANDS.items()]
    rows = [
        [
            p.candidate,
            pp(p.delta_pass),
            f"[{pp(p.ci_low)}, {pp(p.ci_high)}]",
            signed_usd(p.delta_cost),
            extra_success_cost(p),
            *(break_even_for(p, band) for band in BANDS),
            str(p.verdict),
        ]
        for p in pairs
    ]
    header = ["candidate", "Δpass", "95% CI", "Δcost/task", "$/extra success", *band_names]
    return _table([*header, "verdict"], rows)


def override_text(entry: Override) -> str:
    where = (
        "every config" if entry.match is None else str(entry.match.model_dump(exclude_none=True))
    )
    rate = f" rate {entry.rate}" if hasattr(entry, "rate") else ""
    return (
        f"{entry.kind}{rate} for {where}; source: {entry.source}; effective {entry.effective_date}"
    )


def render(result: PipelineResult) -> str:
    out: list[str] = ["cost-pipeline report", ""]
    out.append(f"seed {result.seed}, {result.resamples} bootstrap resamples per pair")
    out.append("")

    out.append("Configs")
    out.extend(_config_rows(result.configs))
    out.append("")

    out.append("Verdicts against the baseline")
    out.append(
        "Deltas are candidate minus baseline over shared tasks. BE = break-even staff time "
        "per extra success. $/extra success and BE show only when the CI lower bound is above 0."
    )
    for scenario, baseline in result.baselines.items():
        pairs = [p for p in result.pairs if p.baseline == baseline]
        out.append("")
        out.append(f"{scenario}: baseline {baseline}")
        if pairs:
            out.extend(_pair_rows(pairs))
        else:
            out.append("  no priced candidate shares tasks with this baseline")
    out.append("")

    out.append("Quarantine")
    if result.quarantine_counts:
        out.extend(f"  {reason}: {n}" for reason, n in result.quarantine_counts.items())
    else:
        out.append("  none")
    unscored = [c for c in result.configs if c.unscored_trials]
    if unscored:
        out.append("  Unscored spend (tokens priced, no result bought):")
        for c in unscored:
            spend = UNPRICED if c.unscored_spend is None else usd(c.unscored_spend)
            out.append(f"    {c.label}: {c.unscored_trials} trial(s), {spend}")
    out.append("")

    out.append("Unpriced configs (excluded from cost comparisons)")
    unpriced = [c for c in result.configs if not c.priced]
    out.extend(f"  {c.label}: {c.unpriced_reason}" for c in unpriced)
    if not unpriced:
        out.append("  none")
    out.append("")

    out.append("Overrides applied")
    out.extend(f"  {override_text(entry)}" for entry in result.overrides_applied)
    if not result.overrides_applied:
        out.append("  none")
    out.append("")

    out.append("Caveats")
    out.extend(f"  - {c}" for c in result.caveats)
    return "\n".join(out) + "\n"
