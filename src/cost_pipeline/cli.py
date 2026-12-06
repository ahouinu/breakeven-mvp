"""Command-line entry point."""

import typer

app = typer.Typer(no_args_is_help=True, help=__doc__)


@app.command()
def run() -> None:
    """Run the pipeline. Stages land per the PRD build order."""
    typer.echo("pipeline: not built yet")


@app.command()
def version() -> None:
    """Print the package version."""
    from importlib.metadata import version as pkg_version

    typer.echo(pkg_version("cost-pipeline"))
