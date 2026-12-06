"""The generic adapter's harness: each contract case written in the private JSONL format."""

import json
from pathlib import Path
from typing import Any

from breakeven_mvp.ingest.private import PrivateAdapter
from tests.contract.harness import Case, Harness


def row(**changes: Any) -> dict[str, Any]:
    """A valid anthropic-route row: total = input + output + cache_read + cache_write."""
    base: dict[str, Any] = {
        "task_id": "t1",
        "trial": 0,
        "scenario_id": "contract",
        "provider": "anthropic",
        "model": "synthetic-model-a",
        "effort": "medium",
        "harness": "synthetic-gateway",
        "passed": True,
        "input": 10,
        "output": 7,
        "cache_read": 5,
        "cache_write": 2,
        "reasoning": 3,
        "total": 24,
    }
    return base | changes


def write_case(case: Case, directory: Path) -> Path:
    lines = {
        Case.VALID: [json.dumps(row())],
        Case.UNSCORED: [json.dumps(row(passed=None))],
        Case.MALFORMED: [json.dumps(row(input=-1))],
        Case.UNKNOWN_ROUTE: [json.dumps(row(provider="reseller"))],
        Case.TOKEN_IDENTITY: [json.dumps(row(total=25))],
        Case.DUPLICATE_KEY: [json.dumps(row()), json.dumps(row(passed=False))],
    }[case]
    path = directory / "private.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


HARNESS = Harness(name="private", adapter=PrivateAdapter(), write=write_case)
