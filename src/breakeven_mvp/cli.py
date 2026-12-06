"""Command-line entry point."""

import os
import sys
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from breakeven_mvp.analysis.compare import DEFAULT_HOURLY_RATE, DEFAULT_RESAMPLES, RATE_ROLE

if TYPE_CHECKING:
    from breakeven_mvp.analysis.aggregate import PipelineResult

app = typer.Typer(no_args_is_help=True, help=__doc__)

ROOT = Path(__file__).resolve().parents[2]
EPOCH_FIXTURE = ROOT / "data/epoch/swe_bench_verified.jsonl"
DEFAULT_PRIVATE = ROOT / "examples/private_eval.jsonl"
DEFAULT_OVERRIDES = ROOT / "data/price_overrides.yaml"
DEFAULT_SEED = 20261204
"""Fixed so two default runs agree. The pinned catalogue's date, for want of a better number."""


class Format(StrEnum):
    AUTO = "auto"
    PLAIN = "plain"
    RICH = "rich"


def resolve_format(requested: Format, *, isatty: bool, env: Mapping[str, str]) -> Format:
    """`auto` is rich only on a TTY with none of NO_COLOR, TERM=dumb or CI set; else plain."""
    if requested is not Format.AUTO:
        return requested
    plain_env = "NO_COLOR" in env or env.get("TERM") == "dumb" or "CI" in env
    return Format.RICH if isatty and not plain_env else Format.PLAIN


InputOpt = Annotated[
    Path,
    typer.Option(
        "--input",
        help="Private eval, .jsonl or .csv. Replaces the synthetic example; the "
        "Epoch fixture is always read.",
    ),
]
OverridesOpt = Annotated[Path, typer.Option(help="Price overrides YAML.")]
SeedOpt = Annotated[int, typer.Option(help="Bootstrap seed.")]
BaselineOpt = Annotated[
    str | None,
    typer.Option(
        help="Config label to compare against. Default: in each scenario, the priced "
        "config with the lowest cost per task. A label replaces its own scenario's default."
    ),
]
HourlyRateOpt = Annotated[
    str,
    typer.Option(
        "--hourly-rate",
        help=f"Assumed loaded hourly rate in USD for {RATE_ROLE} time, used only to express "
        "break-even time. An assumption, not a valuation.",
    ),
]
ResamplesOpt = Annotated[
    int, typer.Option(hidden=True, help="Bootstrap resamples per pair (tests only).")
]


def parse_hourly_rate(text: str) -> Decimal:
    """A positive, finite USD amount, kept as `Decimal` (money never passes through float)."""
    try:
        rate = Decimal(text)
    except InvalidOperation as error:
        raise typer.BadParameter(f"{text!r} is not a number", param_hint="--hourly-rate") from error
    if not rate.is_finite() or rate <= 0:
        raise typer.BadParameter(f"{text!r} must be above 0", param_hint="--hourly-rate")
    return rate


def _status(message: str) -> None:
    typer.echo(message, err=True)


def compute(
    private: Path,
    overrides: Path,
    seed: int,
    baseline: str | None,
    resamples: int,
    hourly_rate: Decimal = DEFAULT_HOURLY_RATE,
) -> PipelineResult:
    """Extract, validate, price, aggregate and compare. Every renderer reads this one result."""
    from breakeven_mvp.analysis.aggregate import UnknownBaselineError, aggregate
    from breakeven_mvp.analysis.validate import validate
    from breakeven_mvp.ingest.epoch import EpochAdapter
    from breakeven_mvp.ingest.private import PrivateAdapter
    from breakeven_mvp.pricing.catalogue import DEFAULT_CATALOGUE, load_catalogue
    from breakeven_mvp.pricing.overrides import load_overrides

    _status(f"Comparing configs ({resamples} bootstrap resamples per pair, seed {seed})...")
    items = chain(EpochAdapter().read(EPOCH_FIXTURE), PrivateAdapter().read(private))
    try:
        return aggregate(
            validate(items),
            load_catalogue(ROOT / DEFAULT_CATALOGUE),
            load_overrides(overrides),
            seed=seed,
            resamples=resamples,
            baseline=baseline,
            hourly_rate=hourly_rate,
        )
    except UnknownBaselineError as error:
        raise typer.BadParameter(str(error), param_hint="--baseline") from error


@app.command()
def run(
    private: InputOpt = DEFAULT_PRIVATE,
    overrides: OverridesOpt = DEFAULT_OVERRIDES,
    out: Annotated[Path, typer.Option(help="Output directory.")] = Path("out"),
    seed: SeedOpt = DEFAULT_SEED,
    baseline: BaselineOpt = None,
    fmt: Annotated[
        Format,
        typer.Option(
            "--format",
            help="Report format. auto: rich on a terminal, plain when piped or when "
            "NO_COLOR, TERM=dumb or CI is set. plain is the stable format for agents.",
        ),
    ] = Format.AUTO,
    hourly_rate: HourlyRateOpt = str(DEFAULT_HOURLY_RATE),
    resamples: ResamplesOpt = DEFAULT_RESAMPLES,
) -> None:
    """Run the pipeline: extract, validate, price, aggregate, compare, report."""
    from breakeven_mvp.analysis.validate import write_quarantine

    rate = parse_hourly_rate(hourly_rate)
    result = compute(private, overrides, seed, baseline, resamples, rate)
    out.mkdir(parents=True, exist_ok=True)
    write_quarantine(result.quarantine, out / "quarantine.jsonl")
    _status(f"Wrote {out / 'quarantine.jsonl'}")
    from breakeven_mvp.pricing.catalogue import DEFAULT_CATALOGUE
    from breakeven_mvp.snapshot import SnapshotInputs, write_snapshot

    write_snapshot(
        result,
        SnapshotInputs(EPOCH_FIXTURE, private, ROOT / DEFAULT_CATALOGUE, overrides),
        out / "snapshot.json",
    )
    _status(f"Wrote {out / 'snapshot.json'}")

    if resolve_format(fmt, isatty=sys.stdout.isatty(), env=os.environ) is Format.RICH:
        from breakeven_mvp.rich_report import print_report

        print_report(result)
    else:
        from breakeven_mvp.report import render

        typer.echo(render(result), nl=False)


@app.command()
def browse(
    private: InputOpt = DEFAULT_PRIVATE,
    overrides: OverridesOpt = DEFAULT_OVERRIDES,
    seed: SeedOpt = DEFAULT_SEED,
    baseline: BaselineOpt = None,
    hourly_rate: HourlyRateOpt = str(DEFAULT_HOURLY_RATE),
    resamples: ResamplesOpt = DEFAULT_RESAMPLES,
) -> None:
    """Browse the results in a terminal UI: pick a config to make it the baseline."""
    from breakeven_mvp.tui import BrowseApp

    rate = parse_hourly_rate(hourly_rate)
    BrowseApp(compute(private, overrides, seed, baseline, resamples, rate)).run()


@app.command()
def version() -> None:
    """Print the package version."""
    from importlib.metadata import version as pkg_version

    typer.echo(pkg_version("breakeven-mvp"))


@app.command(
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    add_help_option=False,
)
def fetch(ctx: typer.Context) -> None:
    """Rebuild the Epoch fixture from Epoch's logs (network; maintainers only)."""
    try:
        from breakeven_mvp.ingest.fetch import app as fetch_app
    except ImportError as error:
        raise typer.BadParameter(
            f"{error.name} is missing: install the fetch group (uv sync --group fetch)"
        ) from error
    fetch_app(ctx.args, prog_name="breakeven-mvp fetch")
