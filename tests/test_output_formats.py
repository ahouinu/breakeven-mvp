"""`run --format` and the rich renderer, over the committed inputs."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from cost_pipeline.cli import (
    Format,
    app,
    resolve_format,
)

runner = CliRunner()
FAST = ["--resamples", "200"]


@pytest.mark.parametrize(
    ("isatty", "env", "expected"),
    [
        (True, {}, Format.RICH),
        (False, {}, Format.PLAIN),
        (True, {"NO_COLOR": ""}, Format.PLAIN),
        (True, {"TERM": "dumb"}, Format.PLAIN),
        (True, {"TERM": "xterm-256color"}, Format.RICH),
        (True, {"CI": "true"}, Format.PLAIN),
    ],
)
def test_auto_is_rich_only_on_a_plain_tty(
    isatty: bool, env: dict[str, str], expected: Format
) -> None:
    assert resolve_format(Format.AUTO, isatty=isatty, env=env) is expected


def test_explicit_format_wins_over_the_environment() -> None:
    assert resolve_format(Format.RICH, isatty=False, env={"CI": "1"}) is Format.RICH
    assert resolve_format(Format.PLAIN, isatty=True, env={}) is Format.PLAIN


def _invoke(tmp_path: Path, *args: str):
    result = runner.invoke(app, ["run", "--out", str(tmp_path), *FAST, *args])
    assert result.exit_code == 0, result.output
    return result


def test_auto_off_a_tty_is_the_plain_report_and_status_goes_to_stderr(tmp_path: Path) -> None:
    auto = _invoke(tmp_path / "a")
    plain = _invoke(tmp_path / "b", "--format", "plain")
    assert auto.stdout.startswith("cost-pipeline report\n")
    assert auto.stdout == plain.stdout
    assert "Comparing configs" in auto.stderr
    assert "Comparing configs" not in auto.stdout


def test_rich_renders_tables_with_labels_intact(tmp_path: Path) -> None:
    out = _invoke(tmp_path, "--format", "rich").stdout
    assert "┏" in out
    assert "epoch/qwen3.7-max@default [swe_bench_verified]" in out  # not eaten as markup
    assert "trade_off" in out
    assert "Caveats" in out
