"""snapshot.json: deterministic bytes, an input hash that tracks every input, display rules."""

import json
import shutil
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from breakeven_mvp.analysis.aggregate import PairSummary
from breakeven_mvp.analysis.compare import Verdict
from breakeven_mvp.cli import DEFAULT_OVERRIDES, DEFAULT_PRIVATE, EPOCH_FIXTURE, ROOT, app
from breakeven_mvp.pricing.catalogue import DEFAULT_CATALOGUE
from breakeven_mvp.snapshot import SCHEMA_VERSION, SnapshotInputs, _pair_display, describe_inputs

runner = CliRunner()
FAST = ["--resamples", "200"]


def _run(out: Path, *args: str) -> bytes:
    result = runner.invoke(app, ["run", "--out", str(out), *FAST, *args])
    assert result.exit_code == 0, result.output
    return (out / "snapshot.json").read_bytes()


def _inputs(**changed: Path) -> SnapshotInputs:
    paths = {
        "epoch": EPOCH_FIXTURE,
        "private": DEFAULT_PRIVATE,
        "catalogue": ROOT / DEFAULT_CATALOGUE,
        "overrides": DEFAULT_OVERRIDES,
    }
    return SnapshotInputs(**(paths | changed))


def test_two_runs_write_byte_identical_snapshots(tmp_path: Path) -> None:
    assert _run(tmp_path / "a") == _run(tmp_path / "b")


def test_snapshot_covers_every_config_and_pair_with_exact_values(tmp_path: Path) -> None:
    snapshot: dict[str, Any] = json.loads(_run(tmp_path))
    assert snapshot["schema_version"] == SCHEMA_VERSION
    assert len(snapshot["configs"]) == 12
    assert len(snapshot["pairs"]) == 8 * 7 + 4 * 3  # 8 priced Epoch configs, 4 synthetic ones
    opus = next(c for c in snapshot["configs"] if c["label"].startswith("anthropic/claude-opus"))
    assert opus["pass_rate"]["exact"] == "101/121"  # 404 of 484
    assert opus["pass_rate"]["float"] == float(Fraction(404, 484))
    assert isinstance(opus["cost_per_task"], str)
    Decimal(opus["cost_per_task"])  # money survives as a parseable decimal string
    assert snapshot["headline"]["candidate"] == opus["label"]
    assert opus["ci_low"] < opus["pass_rate"]["float"] < opus["ci_high"]
    assert opus["display"]["whisker"]["low"] == opus["ci_low"] * 100
    assert "timestamp" not in json.dumps(snapshot).lower()


def test_input_paths_are_repo_relative() -> None:
    described = describe_inputs(_inputs())
    assert described["files"]["epoch_fixture"]["path"] == "data/epoch/swe_bench_verified.jsonl"
    assert described["catalogue_commit"] == "196a8bf8"


def test_input_hash_changes_when_one_input_byte_changes(tmp_path: Path) -> None:
    copy = tmp_path / "private_eval.jsonl"
    shutil.copyfile(DEFAULT_PRIVATE, copy)
    before = describe_inputs(_inputs(private=copy))["input_hash"]
    data = bytearray(copy.read_bytes())
    data[-2] ^= 1
    copy.write_bytes(bytes(data))
    after = describe_inputs(_inputs(private=copy))["input_hash"]
    assert before != after
    assert before == describe_inputs(_inputs())["input_hash"]  # same bytes, other path


def _pair(ci_low: float, hours: str) -> PairSummary:
    return PairSummary(
        candidate="a",
        baseline="b",
        shared_tasks=10,
        delta_pass=Fraction(1, 10),
        ci_low=ci_low,
        ci_high=0.2,
        delta_cost=Decimal("1"),
        cost_per_extra_success=Decimal("10"),
        break_even_hours=Decimal(hours),
        verdict=Verdict.TRADE_OFF,
    )


def test_cost_per_extra_success_shows_only_when_the_ci_lower_bound_is_above_zero() -> None:
    assert _pair_display(_pair(0.01, "2"))["cost_per_extra_success"] == "+$10.00"
    hidden = _pair_display(_pair(0.0, "2"))
    assert hidden["cost_per_extra_success"] is None
    assert hidden["break_even"] is None


def test_break_even_is_minutes_under_an_hour() -> None:
    assert _pair_display(_pair(0.01, "0.25"))["break_even"] == "15 min"
    assert _pair_display(_pair(0.01, "1.25"))["break_even"] == "1.2 h"
    assert _pair_display(_pair(0.01, "0.001"))["break_even"] == "<1 min"
