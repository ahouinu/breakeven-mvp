"""Command-line entry point."""

from itertools import chain
from pathlib import Path
from typing import Annotated

import typer

from cost_pipeline.analysis.compare import DEFAULT_RESAMPLES

app = typer.Typer(no_args_is_help=True, help=__doc__)

ROOT = Path(__file__).resolve().parents[2]
EPOCH_FIXTURE = ROOT / "data/epoch/swe_bench_verified.jsonl"
DEFAULT_PRIVATE = ROOT / "examples/private_eval.jsonl"
DEFAULT_OVERRIDES = ROOT / "data/price_overrides.yaml"
DEFAULT_SEED = 20261204
"""Fixed so two default runs agree. The pinned catalogue's date, for want of a better number."""


@app.command()
def run(
    input: Annotated[
        Path,
        typer.Option(
            help="Private eval, .jsonl or .csv. Replaces the synthetic example; the "
            "Epoch fixture is always read."
        ),
    ] = DEFAULT_PRIVATE,
    overrides: Annotated[Path, typer.Option(help="Price overrides YAML.")] = DEFAULT_OVERRIDES,
    out: Annotated[Path, typer.Option(help="Output directory.")] = Path("out"),
    seed: Annotated[int, typer.Option(help="Bootstrap seed.")] = DEFAULT_SEED,
    baseline: Annotated[
        str | None,
        typer.Option(
            help="Config label to compare against. Default: in each scenario, the priced "
            "config with the lowest cost per task. A label replaces its own scenario's default."
        ),
    ] = None,
    resamples: Annotated[
        int, typer.Option(hidden=True, help="Bootstrap resamples per pair (tests only).")
    ] = DEFAULT_RESAMPLES,
) -> None:
    """Run the pipeline: extract, validate, price, aggregate, compare, report."""
    from cost_pipeline.analysis.aggregate import UnknownBaselineError, aggregate
    from cost_pipeline.analysis.validate import validate, write_quarantine
    from cost_pipeline.ingest.epoch import EpochAdapter
    from cost_pipeline.ingest.private import PrivateAdapter
    from cost_pipeline.pricing.catalogue import DEFAULT_CATALOGUE, load_catalogue
    from cost_pipeline.pricing.overrides import load_overrides
    from cost_pipeline.report import render
    from cost_pipeline.snapshot import SnapshotInputs, write_snapshot

    items = chain(EpochAdapter().read(EPOCH_FIXTURE), PrivateAdapter().read(input))
    validated = validate(items)
    try:
        result = aggregate(
            validated,
            load_catalogue(ROOT / DEFAULT_CATALOGUE),
            load_overrides(overrides),
            seed=seed,
            resamples=resamples,
            baseline=baseline,
        )
    except UnknownBaselineError as error:
        raise typer.BadParameter(str(error), param_hint="--baseline") from error
    out.mkdir(parents=True, exist_ok=True)
    write_quarantine(result.quarantine, out / "quarantine.jsonl")
    write_snapshot(
        result,
        SnapshotInputs(EPOCH_FIXTURE, input, ROOT / DEFAULT_CATALOGUE, overrides),
        out / "snapshot.json",
    )
    typer.echo(render(result), nl=False)


@app.command()
def version() -> None:
    """Print the package version."""
    from importlib.metadata import version as pkg_version

    typer.echo(pkg_version("cost-pipeline"))
