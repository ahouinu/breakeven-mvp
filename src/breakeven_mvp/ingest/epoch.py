"""Epoch adapter: the committed SWE-bench Verified fixture → `EvalRecord | Rejected`.

The fixture row (`EpochRow`) is also the fetch allowlist: a field not declared here cannot
be written by the fetch or read by the adapter. Tokens are normalised here, at the edge,
by the route that served the run (`breakeven_mvp.ingest.normalise`).
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, ValidationError, field_validator

from breakeven_mvp.contract import (
    AdapterItem,
    EvalRecord,
    Provenance,
    Rejected,
    RejectReason,
    RunConfig,
    reject_duplicates,
)
from breakeven_mvp.ingest.normalise import NormaliseError, ReportedTokens, normalise

SCENARIO = "swe_bench_verified"
SOURCE = "epoch"
LICENCE = "CC BY 4.0, Epoch AI Benchmarking Hub (https://epoch.ai/benchmarks/use-this-data)"

# The raw usage counts a row may carry: Inspect's own names → `ReportedTokens` fields.
USAGE_NAMES = {
    "input_tokens": "input",
    "output_tokens": "output",
    "input_tokens_cache_read": "cache_read",
    "input_tokens_cache_write": "cache_write",
    "reasoning_tokens": "reasoning",
    "total_tokens": "total",
}
USAGE_FIELDS = frozenset(USAGE_NAMES)

PASS_VALUES = {"C": True, "I": False}


class EpochRow(BaseModel):
    """One sample of one run, reduced to allowlisted numeric telemetry and config metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    run_id: str = Field(min_length=1)
    model: str = Field(min_length=1, description="`header.eval.model`, route prefix included")
    effort: str = Field(min_length=1, description="`plan.config.reasoning_effort` or `default`")
    harness: str = Field(min_length=1, description="`header.eval.task`")
    task_id: str = Field(min_length=1)
    trial: NonNegativeInt = Field(description="Inspect epoch - 1")
    score: Literal["C", "I"] | None = Field(description="None: the sample has no scorer key")
    error: bool
    usage: dict[str, NonNegativeInt]

    @field_validator("usage")
    @classmethod
    def _allowlisted_usage(cls, usage: dict[str, int]) -> dict[str, int]:
        unknown = sorted(usage.keys() - USAGE_FIELDS)
        if unknown:
            raise ValueError(f"usage fields outside the allowlist: {unknown}")
        return usage


ROW_FIELDS = frozenset(EpochRow.model_fields)


class EpochAdapter:
    """Reads the committed Epoch fixture (JSONL, one `EpochRow` per line)."""

    def read(self, path: Path) -> Iterator[AdapterItem]:
        return reject_duplicates(self._rows(path))

    def _rows(self, path: Path) -> Iterator[AdapterItem]:
        with path.open(encoding="utf-8") as lines:
            for number, line in enumerate(lines, start=1):
                yield translate(line, f"{path.name}:{number}")


def translate(line: str, ref: str) -> AdapterItem:
    """One fixture line → one record or one rejection."""
    try:
        row = EpochRow.model_validate_json(line)
    except ValidationError as error:
        return Rejected(reason=RejectReason.MALFORMED, raw_ref=ref, detail=_first_error(error))
    provider, _, model = row.model.partition("/")
    if not model:
        detail = f"{row.model!r} has no route prefix"
        return Rejected(reason=RejectReason.UNKNOWN_ROUTE, raw_ref=ref, detail=detail)
    try:
        reported = ReportedTokens(**{USAGE_NAMES[key]: count for key, count in row.usage.items()})
    except ValidationError as error:
        return Rejected(reason=RejectReason.MALFORMED, raw_ref=ref, detail=_first_error(error))
    try:
        tokens = normalise(provider, model, reported)
    except NormaliseError as error:
        return Rejected(reason=error.reason, raw_ref=ref, detail=error.detail)
    return EvalRecord(
        task_id=row.task_id,
        trial=row.trial,
        scenario_id=SCENARIO,
        config=RunConfig(provider=provider, model=model, effort=row.effort, harness=row.harness),
        passed=None if row.score is None else PASS_VALUES[row.score],
        tokens=tokens,
        provenance=Provenance(source=SOURCE, source_ref=f"{ref} run {row.run_id}", licence=LICENCE),
    )


def _first_error(error: ValidationError) -> str:
    first = error.errors()[0]
    where = ".".join(str(part) for part in first["loc"]) or "row"
    return f"{where}: {first['msg']}"
