"""Contract harness for the Epoch adapter: writes each case as fixture JSONL rows."""

import json
from pathlib import Path
from typing import Any

from cost_pipeline.ingest.epoch import EpochAdapter
from tests.contract.harness import Case, Harness


def _row(**changes: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "run_id": "run1",
        "model": "anthropic/claude-opus-4-7",
        "effort": "max",
        "harness": "swe_bench_verified",
        "task_id": "astropy__astropy-1",
        "trial": 0,
        "score": "C",
        "error": False,
        "usage": {
            "input_tokens": 10,
            "input_tokens_cache_read": 5,
            "input_tokens_cache_write": 2,
            "output_tokens": 7,
            "reasoning_tokens": 3,
            "total_tokens": 24,
        },
    }
    return row | changes


def write_case(case: Case, directory: Path) -> Path:
    usage = _row()["usage"]
    lines = {
        Case.VALID: [json.dumps(_row())],
        Case.UNSCORED: [json.dumps(_row(score=None, error=True))],
        Case.MALFORMED: [json.dumps(_row(score="P"))],
        Case.UNKNOWN_ROUTE: [json.dumps(_row(model="google/gemini-3.5-flash"))],
        Case.TOKEN_IDENTITY: [json.dumps(_row(usage=usage | {"total_tokens": 25}))],
        Case.DUPLICATE_KEY: [json.dumps(_row()), json.dumps(_row(run_id="run2", score="I"))],
    }[case]
    path = directory / "swe_bench_verified.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


HARNESS = Harness(name="epoch", adapter=EpochAdapter(), write=write_case)
