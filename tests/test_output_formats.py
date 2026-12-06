"""`run --format`, the rich renderer, and the `browse` TUI, over the committed inputs."""

import asyncio
import json
import re
from pathlib import Path

import pytest
from textual.widgets import DataTable
from typer.testing import CliRunner

from breakeven_mvp.analysis.aggregate import PipelineResult
from breakeven_mvp.cli import (
    DEFAULT_OVERRIDES,
    DEFAULT_PRIVATE,
    Format,
    app,
    compute,
    resolve_format,
)
from breakeven_mvp.tui import BrowseApp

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
    assert auto.stdout.startswith("breakeven-mvp report\n")
    assert auto.stdout == plain.stdout
    assert "Comparing configs" in auto.stderr
    assert "Comparing configs" not in auto.stdout


def test_rich_renders_tables_with_labels_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # FORCE_COLOR makes Rich treat the runner as an 80-column terminal, which truncates
    # the verdict column; pin the width. Strip styling: ANSI codes split words.
    monkeypatch.setenv("COLUMNS", "200")
    out = re.sub(r"\x1b\[[0-9;]*m", "", _invoke(tmp_path, "--format", "rich").stdout)
    assert "┏" in out
    assert "epoch/qwen3.7-max@default [swe_bench_verified]" in out  # not eaten as markup
    assert "trade_off" in out
    assert "Caveats" in out


@pytest.fixture(scope="module")
def result() -> PipelineResult:
    return compute(DEFAULT_PRIVATE, DEFAULT_OVERRIDES, seed=1, baseline=None, resamples=50)


def test_browse_shows_every_config_and_switches_baseline(result: PipelineResult) -> None:
    async def scenario() -> None:
        tui = BrowseApp(result)
        async with tui.run_test(size=(220, 50)) as pilot:
            configs = tui.query_one("#configs", DataTable)
            pairs = tui.query_one("#pairs", DataTable)
            assert configs.row_count == len(result.configs)
            first = tui.baseline
            assert pairs.row_count == sum(p.baseline == first for p in result.pairs)

            target = next(c.label for c in result.configs if c.priced and c.label != first)
            configs.move_cursor(row=configs.get_row_index(target))
            await pilot.press("enter")
            await pilot.pause()

            assert tui.baseline == target
            expected = sorted(p.candidate for p in result.pairs if p.baseline == target)
            shown = sorted(str(key.value) for key in pairs.rows)
            assert shown == expected
            assert first in shown

            await pilot.press("q")
        assert tui.return_code == 0

    asyncio.run(scenario())


ASSUMPTION = "Break-even time assumes engineering time at $100/h (an assumption, not a valuation)."


def test_plain_report_has_one_break_even_column_and_states_the_rate_once(
    tmp_path: Path,
) -> None:
    out = _invoke(tmp_path, "--format", "plain").stdout
    assert out.count(ASSUMPTION) == 1
    headers = [line for line in out.splitlines() if line.startswith("candidate")]
    assert headers
    for header in headers:
        assert header.split().count("break-even") == 1
        assert "/h" not in header


def test_rich_report_states_the_rate_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    out = re.sub(r"\x1b\[[0-9;]*m", "", _invoke(tmp_path, "--format", "rich").stdout)
    assert out.count(ASSUMPTION) == 1
    assert out.count("/h") == 1


def test_hourly_rate_override_reaches_the_report_and_snapshot(tmp_path: Path) -> None:
    out = _invoke(tmp_path, "--format", "plain", "--hourly-rate", "80").stdout
    assert "engineering time at $80/h (an assumption, not a valuation)." in out
    snapshot = json.loads((tmp_path / "snapshot.json").read_text(encoding="utf-8"))
    assert snapshot["hourly_rate"]["usd_per_hour"] == "80"
    assert snapshot["hourly_rate"]["role"] == "engineering"
    assert "bands" not in snapshot


@pytest.mark.parametrize("rate", ["0", "-5", "abc", "NaN"])
def test_hourly_rate_must_be_a_positive_number(tmp_path: Path, rate: str) -> None:
    result = runner.invoke(app, ["run", "--out", str(tmp_path), *FAST, "--hourly-rate", rate])
    assert result.exit_code == 2  # a usage error, raised before any work
    assert not (tmp_path / "snapshot.json").exists()


def test_browse_has_one_break_even_column(result: PipelineResult) -> None:
    async def scenario() -> None:
        tui = BrowseApp(result)
        async with tui.run_test(size=(220, 50)):
            pairs = tui.query_one("#pairs", DataTable)
            labels = [str(c.label) for c in pairs.columns.values()]
            assert labels.count("break-even") == 1
            assert not any("/h" in label for label in labels)

    asyncio.run(scenario())
