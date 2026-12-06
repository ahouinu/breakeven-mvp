"""Validate, aggregate and the CLI report, end to end over the committed inputs."""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cost_pipeline.analysis.aggregate import aggregate, label
from cost_pipeline.analysis.validate import UNSCORED, validate
from cost_pipeline.cli import DEFAULT_OVERRIDES, ROOT, app
from cost_pipeline.contract import (
    EvalRecord,
    Provenance,
    Rejected,
    RejectReason,
    RunConfig,
    Tokens,
)
from cost_pipeline.pricing.catalogue import DEFAULT_CATALOGUE, load_catalogue
from cost_pipeline.pricing.overrides import Overrides, load_overrides
from cost_pipeline.pricing.price import UnpricedReason

runner = CliRunner()
FAST = ["--resamples", "200"]
"""10,000 resamples over all 44 pairs take about 7 s; tests run 200, the product 10,000."""

PRD_PASS_COUNTS = {
    "anthropic/claude-opus-4-7@max [swe_bench_verified]": (404, 484),
    "epoch/gemini-3.5-flash@high [swe_bench_verified]": (384, 484),
    "epoch/deepseek-v4-pro@max [swe_bench_verified]": (375, 483),
    "epoch/qwen3.7-max@default [swe_bench_verified]": (374, 484),
    "openai/gpt-5.4-2026-03-05@high [swe_bench_verified]": (372, 484),
    "anthropic/claude-sonnet-4-6@default [swe_bench_verified]": (364, 484),
    "openai/gpt-5-2025-08-07@high [swe_bench_verified]": (356, 484),
    "openai/gpt-5-2025-08-07@medium [swe_bench_verified]": (346, 484),
}
GATEWAY_HIGH = "anthropic/claude-sonnet-4-6@high [internal-gateway]"
GATEWAY_MEDIUM = "anthropic/claude-sonnet-4-6@medium [internal-gateway]"


def _run(out: Path, *args: str) -> str:
    result = runner.invoke(app, ["run", "--out", str(out), *FAST, *args])
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture(scope="module")
def default_report(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, Path]:
    out = tmp_path_factory.mktemp("out")
    return _run(out), out


def test_default_run_shows_the_eight_epoch_configs_with_prd_pass_counts(
    default_report: tuple[str, Path],
) -> None:
    report, _ = default_report
    for config_label in PRD_PASS_COUNTS:
        assert config_label in report
    from cost_pipeline.ingest.epoch import EpochAdapter

    records = validate(EpochAdapter().read(ROOT / "data/epoch/swe_bench_verified.jsonl"))
    result = aggregate(
        records,
        load_catalogue(ROOT / DEFAULT_CATALOGUE),
        load_overrides(DEFAULT_OVERRIDES),
        seed=1,
        resamples=20,
    )
    counts = {c.label: (c.passes, c.trials) for c in result.configs}
    assert counts == PRD_PASS_COUNTS


def test_private_eval_end_to_end_uses_the_negotiated_price(
    default_report: tuple[str, Path],
) -> None:
    report, _ = default_report
    verdicts = report.split("Verdicts against the baseline")[1].split("Quarantine")[0]
    assert f"synthetic_internal_tickets: baseline {GATEWAY_MEDIUM}" in verdicts
    assert GATEWAY_HIGH in verdicts
    assert "price for {'provider': 'anthropic', 'model': 'claude-sonnet-4-6'" in report
    gateway_rows = [line for line in report.splitlines() if "[internal-gateway]" in line]
    assert any(line.endswith("override") for line in gateway_rows)


def test_private_input_replaces_the_synthetic_example(tmp_path: Path) -> None:
    source = (ROOT / "examples/private_eval.jsonl").read_text(encoding="utf-8").splitlines()
    medium_only = [line for line in source if '"effort": "medium"' in line]
    private = tmp_path / "evals.jsonl"
    private.write_text("\n".join(medium_only) + "\n", encoding="utf-8")

    report = _run(tmp_path / "out", "--input", str(private))

    assert GATEWAY_MEDIUM in report
    assert GATEWAY_HIGH not in report
    assert "claude-opus-4-7@max" in report  # the Epoch fixture is still read


def test_unpriced_qwen_is_flagged_and_left_out_of_pairs(default_report: tuple[str, Path]) -> None:
    report, _ = default_report
    qwen = "epoch/qwen3.7-max@default [swe_bench_verified]"
    unpriced = report.split("Unpriced configs")[1].split("Overrides applied")[0]
    assert f"{qwen}: {UnpricedReason.NO_FIRST_PARTY}" in unpriced
    table_row = next(line for line in report.splitlines() if line.startswith(qwen))
    assert table_row.endswith("unpriced")
    verdicts = report.split("Verdicts against the baseline")[1].split("Quarantine")[0]
    assert qwen not in verdicts


def test_quarantine_file_holds_the_rejection_and_the_unscored_samples(
    default_report: tuple[str, Path],
) -> None:
    report, out = default_report
    entries = [json.loads(line) for line in (out / "quarantine.jsonl").read_text().splitlines()]
    reasons = sorted(e["reason"] for e in entries)
    assert reasons == ["token_identity", "unscored", "unscored"]
    assert "token_identity: 1" in report
    assert "unscored: 2" in report
    assert "Unscored spend" in report


def test_report_and_quarantine_are_byte_identical_across_runs(tmp_path: Path) -> None:
    first = _run(tmp_path / "a")
    second = _run(tmp_path / "b")
    assert first == second
    assert (tmp_path / "a/quarantine.jsonl").read_bytes() == (
        tmp_path / "b/quarantine.jsonl"
    ).read_bytes()


def test_unknown_baseline_is_a_usage_error(tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", "--out", str(tmp_path), *FAST, "--baseline", "nope"])
    assert result.exit_code == 2


def test_baseline_option_replaces_its_scenarios_default(tmp_path: Path) -> None:
    base = "openai/gpt-5-2025-08-07@medium [swe_bench_verified]"
    report = _run(tmp_path, "--baseline", base)
    assert f"swe_bench_verified: baseline {base}" in report
    assert f"synthetic_internal_tickets: baseline {GATEWAY_MEDIUM}" in report


# Unit level: validate and aggregate on hand-built records.

CONFIG = RunConfig(provider="anthropic", model="claude-sonnet-4-6", effort="x", harness="h")
QWEN = RunConfig(provider="epoch", model="qwen3.7-max", harness="h")


def _record(task: str, passed: bool | None, config: RunConfig = CONFIG) -> EvalRecord:
    return EvalRecord(
        task_id=task,
        scenario_id="s",
        config=config,
        passed=passed,
        tokens=Tokens(input_uncached=1_000_000, output=1_000_000),
        provenance=Provenance(source="test", source_ref=f"test:{task}", licence="test"),
    )


def test_validate_quarantines_rejections_unscored_and_cross_file_duplicates() -> None:
    rejected = Rejected(reason=RejectReason.MALFORMED, raw_ref="f:1", detail="bad")
    items = [_record("a", True), rejected, _record("b", None), _record("a", False)]

    validated = validate(items)

    assert [r.task_id for r in validated.scored] == ["a"]
    assert [q.reason for q in validated.quarantine] == [
        RejectReason.MALFORMED,
        UNSCORED,
        RejectReason.DUPLICATE_KEY,
    ]
    assert [r.task_id for r in validated.unscored] == ["b"]


def test_unscored_tokens_are_priced_as_spend_but_not_in_pass_rate_or_cost() -> None:
    validated = validate([_record("a", True), _record("b", False), _record("c", None)])
    catalogue = load_catalogue(ROOT / DEFAULT_CATALOGUE)
    result = aggregate(validated, catalogue, Overrides(), seed=0, resamples=10)

    (summary,) = result.configs
    assert (summary.tasks, summary.trials, summary.unscored_trials) == (2, 2, 1)
    assert summary.pass_rate == Decimal("0.5")
    assert summary.cost_per_task is not None
    assert summary.unscored_spend == summary.cost_per_task  # same tokens per trial
    assert summary.cost_per_success == summary.cost_per_task * 2


def test_unpriced_config_has_no_cost_and_no_pairs() -> None:
    validated = validate([_record("a", True), _record("a", False, QWEN)])
    catalogue = load_catalogue(ROOT / DEFAULT_CATALOGUE)
    result = aggregate(validated, catalogue, Overrides(), seed=0, resamples=10)

    qwen = result.config(label(QWEN))
    assert qwen.unpriced_reason is UnpricedReason.NO_FIRST_PARTY
    assert (qwen.cost_per_task, qwen.cost_per_success, qwen.unscored_spend) == (None, None, None)
    assert result.pairs == ()
