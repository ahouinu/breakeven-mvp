"""The generic adapter: private evals in a flat JSONL or CSV format → `EvalRecord`.

One row is one trial of one task under one config. Both formats carry the same columns:

| Column | Type | Notes |
|---|---|---|
| `task_id`, `scenario_id` | text | required |
| `trial` | int ≥ 0 | default 0 |
| `provider` | text | the route that served the run; selects token semantics |
| `model`, `harness` | text | required |
| `effort` | text | default `default` |
| `passed` | true / false / null | required; null (CSV: empty cell) means unscored |
| `input`, `output`, `total` | int ≥ 0 | the provider's own counts, as reported |
| `cache_read`, `cache_write`, `reasoning` | int ≥ 0 | default 0 |

Token counts are normalised once, here, by `normalise`. A row that does not parse is
rejected as malformed; a route or token identity the normaliser refuses is rejected with
its reason. Every rejection points at `file:line`.
"""

import csv
import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, ValidationError

from cost_pipeline.contract import (
    AdapterItem,
    EvalRecord,
    Provenance,
    Rejected,
    RejectReason,
    RunConfig,
    reject_duplicates,
)
from cost_pipeline.ingest.normalise import NormaliseError, ReportedTokens, normalise

SOURCE = "private"
LICENCE = "synthetic"


class PrivateRow(BaseModel):
    """One row of the private format, before normalising."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(min_length=1)
    trial: NonNegativeInt = 0
    scenario_id: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    effort: str = Field(default="default", min_length=1)
    harness: str = Field(min_length=1)
    passed: bool | None
    input: NonNegativeInt
    output: NonNegativeInt
    cache_read: NonNegativeInt = 0
    cache_write: NonNegativeInt = 0
    reasoning: NonNegativeInt = 0
    total: NonNegativeInt

    def reported(self) -> ReportedTokens:
        return ReportedTokens(
            input=self.input,
            output=self.output,
            cache_read=self.cache_read,
            cache_write=self.cache_write,
            reasoning=self.reasoning,
            total=self.total,
        )


def translate(row: PrivateRow, ref: str) -> AdapterItem:
    """Normalise one parsed row into a record, or reject it with the normaliser's reason."""
    try:
        tokens = normalise(row.provider, row.model, row.reported())
    except NormaliseError as error:
        return Rejected(reason=error.reason, raw_ref=ref, detail=error.detail)
    return EvalRecord(
        task_id=row.task_id,
        trial=row.trial,
        scenario_id=row.scenario_id,
        config=RunConfig(
            provider=row.provider, model=row.model, effort=row.effort, harness=row.harness
        ),
        passed=row.passed,
        tokens=tokens,
        provenance=Provenance(source=SOURCE, source_ref=ref, licence=LICENCE),
    )


def _malformed(ref: str, detail: str) -> Rejected:
    return Rejected(reason=RejectReason.MALFORMED, raw_ref=ref, detail=detail)


def _from_jsonl(path: Path) -> Iterator[AdapterItem]:
    with path.open(encoding="utf-8") as lines:
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            ref = f"{path.name}:{number}"
            try:
                raw = json.loads(line)
                row = PrivateRow.model_validate(raw, strict=True)
            except (ValueError, ValidationError) as error:
                yield _malformed(ref, str(error))
                continue
            yield translate(row, ref)


_PASSED = {"true": True, "false": False, "": None}


def _csv_fields(cells: Mapping[str | None, Any]) -> dict[str, Any]:
    """CSV cells to row fields. An empty cell is an absent value; `passed` empty is null."""
    if None in cells or None in cells.values():
        raise ValueError("row has a different number of cells from the header")
    fields = {key: value for key, value in cells.items() if key is not None and value != ""}
    if "passed" in cells:
        passed = cells["passed"].strip().lower()
        if passed not in _PASSED:
            raise ValueError(f"passed must be true, false or empty, not {cells['passed']!r}")
        fields["passed"] = _PASSED[passed]
    return fields


def _from_csv(path: Path) -> Iterator[AdapterItem]:
    """Same columns as JSONL, with a header row. Kept apart: it is the first thing cut."""
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None:  # reads the header; an empty file has no rows
            return
        start = reader.line_num + 1
        for cells in reader:
            ref = f"{path.name}:{start}"
            start = reader.line_num + 1
            try:
                row = PrivateRow.model_validate(_csv_fields(cells))
            except (ValueError, ValidationError) as error:
                yield _malformed(ref, str(error))
                continue
            yield translate(row, ref)


class PrivateAdapter:
    """Reads `.jsonl` or `.csv` in the private format."""

    def read(self, path: Path) -> Iterator[AdapterItem]:
        match path.suffix.lower():
            case ".jsonl":
                rows = _from_jsonl(path)
            case ".csv":
                rows = _from_csv(path)
            case suffix:
                raise ValueError(f"private adapter reads .jsonl or .csv, not {suffix!r}")
        return reject_duplicates(rows)
