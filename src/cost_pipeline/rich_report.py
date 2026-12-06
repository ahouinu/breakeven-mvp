"""Rich terminal report over a `PipelineResult`: the plain report's content, as Rich tables.

Pure formatting, like `report.render`: every number and display rule comes from `report`.
"""

from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from cost_pipeline.analysis.aggregate import ConfigSummary, PairSummary, PipelineResult
from cost_pipeline.analysis.compare import BANDS, Verdict
from cost_pipeline.report import (
    UNPRICED,
    break_even_for,
    extra_success_cost,
    override_text,
    pct,
    pp,
    signed_usd,
    usd,
)

VERDICT_STYLES = {
    Verdict.DOMINATES: "bold green",
    Verdict.DOMINATED: "bold red",
    Verdict.TRADE_OFF: "bold dark_orange",
    Verdict.INCONCLUSIVE: "dim",
}


def plain(*cells: str | Text) -> list[Text]:
    """Cells as `Text`, so labels such as `[swe_bench_verified]` are never read as markup."""
    return [c if isinstance(c, Text) else Text(c) for c in cells]


def verdict_text(verdict: Verdict) -> Text:
    return Text(str(verdict), style=VERDICT_STYLES[verdict])


def config_table(configs: tuple[ConfigSummary, ...], title: str | None = "Configs") -> Table:
    table = Table(
        title=None if title is None else Text(title), title_justify="left", header_style="bold"
    )
    table.add_column("config", no_wrap=True)
    for name in ("tasks", "trials", "pass", "cost/task", "cost/success"):
        table.add_column(name, justify="right", no_wrap=True)
    table.add_column("price", no_wrap=True)
    for c in configs:
        table.add_row(
            *plain(
                c.label,
                str(c.tasks),
                str(c.trials),
                pct(c.pass_rate),
                usd(c.cost_per_task),
                usd(c.cost_per_success),
                Text(UNPRICED, style="yellow") if not c.priced else str(c.basis),
            )
        )
    return table


def pair_table(pairs: list[PairSummary], title: str | None = None) -> Table:
    table = Table(
        title=None if title is None else Text(title), title_justify="left", header_style="bold"
    )
    table.add_column("candidate", no_wrap=True)
    for name in ("Δpass", "95% CI", "Δcost/task", "$/extra\nsuccess"):
        table.add_column(name, justify="right", no_wrap=True)
    for name, rate in BANDS.items():
        table.add_column(f"BE {name}\n${rate}/h", justify="right", no_wrap=True)
    table.add_column("verdict", no_wrap=True)
    for p in pairs:
        table.add_row(
            *plain(
                p.candidate,
                pp(p.delta_pass),
                f"[{pp(p.ci_low)}, {pp(p.ci_high)}]",
                signed_usd(p.delta_cost),
                extra_success_cost(p),
                *(break_even_for(p, band) for band in BANDS),
                verdict_text(p.verdict),
            )
        )
    return table


def _section(title: str, lines: list[str]) -> RenderableType:
    body = Text("\n".join(f"  {line}" for line in lines) if lines else "  none")
    return Group(Text(title, style="bold"), body)


def renderables(result: PipelineResult) -> list[RenderableType]:
    out: list[RenderableType] = [
        Text("cost-pipeline report", style="bold"),
        Text(f"seed {result.seed}, {result.resamples} bootstrap resamples per pair", style="dim"),
        config_table(result.configs),
        Text("Verdicts against the baseline", style="bold"),
        Text(
            "Deltas are candidate minus baseline over shared tasks. BE = break-even staff time "
            "per extra success. $/extra success and BE show only when the CI lower bound is "
            "above 0.",
            style="dim",
        ),
    ]
    for scenario, baseline in result.baselines.items():
        pairs = [p for p in result.pairs if p.baseline == baseline]
        title = f"{scenario}: baseline {baseline}"
        if pairs:
            out.append(pair_table(pairs, title))
        else:
            out.append(Text(f"{title}\n  no priced candidate shares tasks with this baseline"))

    quarantine = [f"{reason}: {n}" for reason, n in result.quarantine_counts.items()]
    unscored = [c for c in result.configs if c.unscored_trials]
    if unscored:
        quarantine.append("Unscored spend (tokens priced, no result bought):")
        quarantine.extend(
            f"  {c.label}: {c.unscored_trials} trial(s), "
            f"{UNPRICED if c.unscored_spend is None else usd(c.unscored_spend)}"
            for c in unscored
        )
    out.append(_section("Quarantine", quarantine))
    out.append(
        _section(
            "Unpriced configs (excluded from cost comparisons)",
            [f"{c.label}: {c.unpriced_reason}" for c in result.configs if not c.priced],
        )
    )
    out.append(_section("Overrides applied", [override_text(e) for e in result.overrides_applied]))
    out.append(
        Panel(
            Text("\n".join(f"- {c}" for c in result.caveats)),
            title="Caveats",
            title_align="left",
            style="dim",
        )
    )
    return out


PIPE_WIDTH = 200
"""Width when stdout is not a terminal (e.g. `--format rich | less -R`), so tables don't crush."""


def print_report(result: PipelineResult, console: Console | None = None) -> None:
    if console is None:
        console = Console()
        if not console.is_terminal:
            console = Console(width=PIPE_WIDTH)
    for item in renderables(result):
        console.print(item)
        console.print()
