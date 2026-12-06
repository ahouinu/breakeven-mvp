"""A test double: the smallest adapter that keeps the contract, over canonical JSONL.

It proves the shared suite before the real adapters land, and shows a new adapter's shape.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from breakeven_mvp.contract import (
    AdapterItem,
    EvalRecord,
    Provenance,
    Rejected,
    RejectReason,
    RunConfig,
    Tokens,
    reject_duplicates,
)
from tests.contract.harness import Case, Harness

KNOWN_ROUTES = frozenset({"anthropic", "openai"})


class ReferenceAdapter:
    def read(self, path: Path) -> Iterator[AdapterItem]:
        return reject_duplicates(self._rows(path))

    def _rows(self, path: Path) -> Iterator[AdapterItem]:
        with path.open(encoding="utf-8") as lines:
            for number, line in enumerate(lines, start=1):
                yield self._translate(line, f"{path.name}:{number}")

    def _translate(self, line: str, ref: str) -> AdapterItem:
        try:
            row = json.loads(line)
            if row["provider"] not in KNOWN_ROUTES:
                return Rejected(
                    reason=RejectReason.UNKNOWN_ROUTE, raw_ref=ref, detail=row["provider"]
                )
            tokens = Tokens.model_validate(row["tokens"])
            if tokens.billed_total != row["total_tokens"]:
                return Rejected(
                    reason=RejectReason.TOKEN_IDENTITY,
                    raw_ref=ref,
                    detail=f"total {row['total_tokens']} != billed {tokens.billed_total}",
                )
            return EvalRecord(
                task_id=row["task_id"],
                scenario_id="reference",
                config=RunConfig(provider=row["provider"], model=row["model"], harness="h"),
                passed=row["passed"],
                tokens=tokens,
                provenance=Provenance(source="reference", source_ref=ref, licence="test"),
            )
        except (ValueError, KeyError, TypeError, ValidationError) as error:
            return Rejected(reason=RejectReason.MALFORMED, raw_ref=ref, detail=str(error))


def _row(**changes: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "task_id": "t1",
        "provider": "anthropic",
        "model": "m",
        "passed": True,
        "tokens": {"input_uncached": 10, "cache_read": 5, "output": 7, "reasoning": 3},
        "total_tokens": 22,
    }
    return row | changes


def write_case(case: Case, directory: Path) -> Path:
    lines = {
        Case.VALID: [json.dumps(_row())],
        Case.UNSCORED: [json.dumps(_row(passed=None))],
        Case.MALFORMED: ['{"task_id": "t1", "provider":'],
        Case.UNKNOWN_ROUTE: [json.dumps(_row(provider="reseller"))],
        Case.TOKEN_IDENTITY: [json.dumps(_row(total_tokens=23))],
        Case.DUPLICATE_KEY: [json.dumps(_row()), json.dumps(_row(passed=False))],
    }[case]
    path = directory / "evals.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


HARNESS = Harness(name="reference", adapter=ReferenceAdapter(), write=write_case)
