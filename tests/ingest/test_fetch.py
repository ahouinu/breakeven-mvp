"""The fetch's offline parts: zip reading, the allowlist and dedup. No network."""

import io
import json
import zipfile
from typing import Any

import pytest

from cost_pipeline.ingest.epoch import ROW_FIELDS, EpochRow
from cost_pipeline.ingest.fetch import FetchError, extract_run, keep_newest, to_jsonl

SECRET = "SECRET-TASK-TEXT"


def _sample(task_id: str, **changes: Any) -> dict[str, Any]:
    """A summaries.json entry carrying the text fields the allowlist must drop."""
    sample: dict[str, Any] = {
        "id": task_id,
        "epoch": 1,
        "uuid": "u",
        "input": SECRET,
        "target": SECRET,
        "metadata": {"patch": SECRET, "hints_text": SECRET},
        "scores": {
            "swe_bench_scorer": {
                "value": "C",
                "explanation": SECRET,
                "history": [SECRET],
                "metadata": {"model_patch": SECRET, "test_results": SECRET},
            }
        },
        "model_usage": {
            "anthropic/claude-opus-4-7": {
                "input_tokens": 1,
                "output_tokens": 2,
                "total_tokens": 3,
                "total_cost": 0.5,
            }
        },
        "started_at": "2026-04-20T14:00:00",
        "completed_at": "2026-04-20T14:10:00",
        "limit": "token",
    }
    return sample | changes


def _header(effort: str | None = "max") -> dict[str, Any]:
    config = {"reasoning_effort": effort} if effort else {}
    return {
        "eval": {"model": "anthropic/claude-opus-4-7", "task": "swe_bench_verified", "x": SECRET},
        "plan": {"config": config},
    }


def _log(method: int, samples: list[dict[str, Any]], header: dict[str, Any]) -> zipfile.ZipFile:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=method) as z:
        z.writestr("header.json", json.dumps(header))
        z.writestr("summaries.json", json.dumps(samples))
        z.writestr("samples/a_epoch_1.json", SECRET)
    log = zipfile.ZipFile(buffer)
    assert {info.compress_type for info in log.infolist()} == {method}
    return log


@pytest.mark.parametrize(
    "method", [zipfile.ZIP_ZSTANDARD, zipfile.ZIP_DEFLATED], ids=["zstd-93", "deflate-8"]
)
def test_both_compression_methods_extract_the_same_rows(method: int) -> None:
    rows, newest = extract_run(_log(method, [_sample("a")], _header()), "run1")
    assert rows == [
        {
            "run_id": "run1",
            "model": "anthropic/claude-opus-4-7",
            "effort": "max",
            "harness": "swe_bench_verified",
            "task_id": "a",
            "trial": 0,
            "score": "C",
            "error": False,
            "usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
        }
    ]
    assert newest == "2026-04-20T14:10:00"


def test_only_allowlisted_fields_leave_the_fetch() -> None:
    rows, _ = extract_run(_log(zipfile.ZIP_DEFLATED, [_sample("a")], _header()), "run1")
    text = to_jsonl(rows)
    assert SECRET not in text
    assert "total_cost" not in text
    for row in rows:
        assert row.keys() == ROW_FIELDS
        EpochRow.model_validate(row)


def test_sample_with_no_scorer_key_is_unscored() -> None:
    errored = _sample("a", scores={}, error="RateLimitError: " + SECRET)
    [row], _ = extract_run(_log(zipfile.ZIP_DEFLATED, [errored], _header()), "run1")
    assert row["score"] is None
    assert row["error"] is True
    assert SECRET not in to_jsonl([row])


def test_absent_effort_means_default() -> None:
    [row], _ = extract_run(_log(zipfile.ZIP_DEFLATED, [_sample("a")], _header(None)), "run1")
    assert row["effort"] == "default"


def test_more_than_one_model_in_usage_stops_the_fetch() -> None:
    usage = {"a/m": {"total_tokens": 1}, "b/m": {"total_tokens": 1}}
    with pytest.raises(FetchError, match="one model"):
        extract_run(_log(zipfile.ZIP_DEFLATED, [_sample("a", model_usage=usage)], _header()), "r")


def test_keep_newest_dates_runs_by_their_samples() -> None:
    old = extract_run(_log(zipfile.ZIP_DEFLATED, [_sample("a")], _header()), "old")
    newer = _sample("a", completed_at="2026-05-01T00:00:00")
    new = extract_run(_log(zipfile.ZIP_DEFLATED, [newer], _header()), "new")
    assert [row["run_id"] for row in keep_newest([new, old])] == ["new"]
    assert [row["run_id"] for row in keep_newest([old, new])] == ["new"]
