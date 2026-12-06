"""Validate: split adapter output into scored records and quarantine.

Adapters already enforce the contract and the per-route token identity, and turn what fails
into `Rejected`. This stage checks duplicate keys across every input (each adapter only sees
its own file), then quarantines every rejection and every unscored record. Unscored records
stay out of pass rate and cost, but their tokens are kept so the report can price them as
spend that bought no result.
"""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from cost_pipeline.contract import AdapterItem, EvalRecord, RejectReason, reject_duplicates

UNSCORED = "unscored"

type QuarantineReason = RejectReason | Literal["unscored"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class QuarantineEntry(_Frozen):
    """One quarantined row. `record` is set for an unscored sample, which still has tokens."""

    reason: QuarantineReason
    raw_ref: str
    detail: str = ""
    record: EvalRecord | None = None


class Validated(_Frozen):
    scored: tuple[EvalRecord, ...]
    """Records with `passed` set, in input order."""
    quarantine: tuple[QuarantineEntry, ...]
    """Rejections and unscored records, in input order."""

    @property
    def unscored(self) -> tuple[EvalRecord, ...]:
        return tuple(q.record for q in self.quarantine if q.record is not None)


def validate(items: Iterable[AdapterItem]) -> Validated:
    """Split items in input order. Duplicate keys across inputs become rejections here."""
    scored: list[EvalRecord] = []
    quarantine: list[QuarantineEntry] = []
    for item in reject_duplicates(items):
        if isinstance(item, EvalRecord):
            if item.passed is None:
                quarantine.append(
                    QuarantineEntry(
                        reason=UNSCORED,
                        raw_ref=item.provenance.source_ref,
                        detail="sample has no score",
                        record=item,
                    )
                )
            else:
                scored.append(item)
        else:
            quarantine.append(
                QuarantineEntry(reason=item.reason, raw_ref=item.raw_ref, detail=item.detail)
            )
    return Validated(scored=tuple(scored), quarantine=tuple(quarantine))


def write_quarantine(entries: Iterable[QuarantineEntry], path: Path) -> None:
    """One JSON object per line, sorted keys, in input order. No timestamps."""
    lines = [
        json.dumps(entry.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        for entry in entries
    ]
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
