import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from breakeven_mvp.contract import AdapterItem, EvalRecord, Rejected, RejectReason, RunConfig
from breakeven_mvp.ingest.private import PrivateAdapter, PrivateRow
from breakeven_mvp.pricing.overrides import PriceOverride, load_overrides
from tests.contract.private import row

ROOT = Path(__file__).parents[2]
EXAMPLE = ROOT / "examples" / "private_eval.jsonl"
COLUMNS = list(PrivateRow.model_fields)


def read(path: Path) -> tuple[list[EvalRecord], list[Rejected]]:
    items = list(PrivateAdapter().read(path))
    records = [item for item in items if isinstance(item, EvalRecord)]
    rejected = [item for item in items if isinstance(item, Rejected)]
    return records, rejected


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


def write_csv(path: Path, rows: list[dict[str, Any]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows({key: csv_cell(r.get(key)) for key in COLUMNS} for r in rows)
    return path


def comparable(item: AdapterItem) -> tuple[object, ...]:
    """An item without its file name, which differs by format."""
    if isinstance(item, EvalRecord):
        return ("record", item.key, item.passed, item.tokens)
    return ("rejected", item.reason)


# --- the synthetic example ---------------------------------------------------------------


def test_example_parses_to_expected_records_and_rejections() -> None:
    records, rejected = read(EXAMPLE)
    assert len(records) == 85
    assert sum(record.passed is None for record in records) == 1
    assert [r.reason for r in rejected] == [RejectReason.TOKEN_IDENTITY]
    assert rejected[0].raw_ref == "private_eval.jsonl:43"


def test_example_is_four_synthetic_configs_with_repeated_trials() -> None:
    records, _ = read(EXAMPLE)
    by_config = Counter((r.config.model, r.config.effort) for r in records)
    assert by_config == {
        ("synthetic-model-a", "medium"): 21,
        ("synthetic-model-b", "medium"): 21,
        ("synthetic-model-c", "medium"): 21,
        ("synthetic-model-c", "high"): 22,  # one more: the unscored trial
    }
    assert {r.config.harness for r in records} == {"synthetic-gateway"}
    assert all(r.config.model.startswith("synthetic-") for r in records)
    assert {record.trial for record in records} == {0, 1}
    assert {record.provenance.source for record in records} == {"private"}
    assert {record.provenance.licence for record in records} == {"synthetic"}
    assert all(record.scenario_id.startswith("synthetic") for record in records)


def test_example_configs_take_their_synthetic_price() -> None:
    records, _ = read(EXAMPLE)
    overrides = load_overrides(ROOT / "data" / "price_overrides.yaml").overrides
    negotiated = [o for o in overrides if isinstance(o, PriceOverride)]
    configs: set[RunConfig] = {record.config for record in records}
    for config in configs:
        assert [o for o in negotiated if o.match.matches(config)], config
    assert all(o.source.startswith("synthetic:") for o in negotiated if o.match.harness)


# --- CSV mirrors JSONL -------------------------------------------------------------------


def test_csv_matches_jsonl_on_the_example_rows(tmp_path: Path) -> None:
    rows = [json.loads(line) for line in EXAMPLE.read_text(encoding="utf-8").splitlines()]
    from_jsonl = list(PrivateAdapter().read(EXAMPLE))
    from_csv = list(PrivateAdapter().read(write_csv(tmp_path / "private_eval.csv", rows)))
    assert [comparable(i) for i in from_csv] == [comparable(i) for i in from_jsonl]


def test_csv_refs_count_the_header_line(tmp_path: Path) -> None:
    path = write_csv(tmp_path / "evals.csv", [row(), row(total=1)])
    [record], [rejection] = read(path)
    assert record.provenance.source_ref == "evals.csv:2"
    assert rejection.raw_ref == "evals.csv:3"


def test_csv_empty_passed_is_unscored_and_empty_optionals_default(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path / "evals.csv",
        [row(passed=None, trial=None, effort=None, reasoning=None, total=24)],
    )
    [record], [] = read(path)
    assert record.passed is None
    assert record.trial == 0
    assert record.config.effort == "default"
    assert record.tokens.reasoning == 0


@pytest.mark.parametrize(
    "text",
    [
        "task_id,passed\nt1,yes\n",  # passed is not true/false/empty
        f"{','.join(COLUMNS)}\nt1,0\n",  # short row
        f"{','.join(COLUMNS)},extra\n" + ",".join(["1"] * (len(COLUMNS) + 1)) + "\n",
    ],
)
def test_bad_csv_rows_are_malformed(tmp_path: Path, text: str) -> None:
    path = tmp_path / "evals.csv"
    path.write_text(text, encoding="utf-8")
    [], [rejection] = read(path)
    assert rejection.reason is RejectReason.MALFORMED
    assert rejection.raw_ref == "evals.csv:2"


def test_empty_csv_yields_nothing(tmp_path: Path) -> None:
    path = tmp_path / "evals.csv"
    path.write_text("", encoding="utf-8")
    assert list(PrivateAdapter().read(path)) == []


# --- JSONL details -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"input": "10"},  # counts are numbers in JSON, not strings
        {"passed": "true"},
        {"passed": 1},
        {"note": "unknown column"},
        {"task_id": ""},
    ],
)
def test_jsonl_is_strict_about_types_and_columns(tmp_path: Path, changes: dict[str, Any]) -> None:
    [], [rejection] = read(write_jsonl(tmp_path / "evals.jsonl", [row(**changes)]))
    assert rejection.reason is RejectReason.MALFORMED


def test_jsonl_missing_passed_is_malformed_not_unscored(tmp_path: Path) -> None:
    bare = row()
    del bare["passed"]
    [], [rejection] = read(write_jsonl(tmp_path / "evals.jsonl", [bare]))
    assert rejection.reason is RejectReason.MALFORMED


def test_jsonl_skips_blank_lines_and_keeps_line_numbers(tmp_path: Path) -> None:
    path = tmp_path / "evals.jsonl"
    path.write_text(f"{json.dumps(row())}\n\n{json.dumps(row(trial=1))}\n", encoding="utf-8")
    records, [] = read(path)
    assert [r.provenance.source_ref for r in records] == ["evals.jsonl:1", "evals.jsonl:3"]


def test_unsupported_suffix_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "evals.txt"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.jsonl or \.csv"):
        PrivateAdapter().read(path)
