"""The data contract: every adapter translates its source into `EvalRecord`.

Adapters only translate. Pricing, validation and aggregation happen in later stages.
"""

from collections.abc import Iterable, Iterator
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, model_validator

SCHEMA_VERSION = 1


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RunConfig(_Frozen):
    """The configuration under test. Value object: equal fields mean the same config."""

    provider: str = Field(
        min_length=1,
        description="Provider as the eval data names it, e.g. `epoch`, `openai`. "
        "It selects token semantics; prices come from the model mapping, never from this.",
    )
    model: str = Field(min_length=1)
    effort: str = Field(default="default", min_length=1)
    harness: str = Field(min_length=1)


class Tokens(_Frozen):
    """Canonical token counts. A kind the source does not report is 0.

    `output` is every billed output token, reasoning included. `reasoning` is an
    informational subset of `output` and is never priced on its own.
    """

    input_uncached: NonNegativeInt = 0
    cache_read: NonNegativeInt = 0
    cache_write: NonNegativeInt = 0
    output: NonNegativeInt = 0
    reasoning: NonNegativeInt = 0

    @model_validator(mode="after")
    def _reasoning_within_output(self) -> Tokens:
        if self.reasoning > self.output:
            raise ValueError(f"reasoning ({self.reasoning}) exceeds output ({self.output})")
        return self

    @property
    def billed_total(self) -> int:
        """Every billed token. A source's reported total must equal this."""
        return self.input_uncached + self.cache_read + self.cache_write + self.output


class Provenance(_Frozen):
    source: str = Field(min_length=1, description="Adapter source, e.g. `epoch`.")
    source_ref: str = Field(min_length=1, description="Where the row came from: run ID, file:line.")
    licence: str = Field(min_length=1)


class EvalRecord(_Frozen):
    """One trial of one task under one config."""

    schema_version: Literal[1] = SCHEMA_VERSION
    task_id: str = Field(min_length=1)
    trial: NonNegativeInt = 0
    scenario_id: str = Field(min_length=1)
    config: RunConfig
    passed: bool | None = Field(description="None when the sample was not scored.")
    tokens: Tokens
    provenance: Provenance

    @property
    def key(self) -> tuple[str, int, RunConfig]:
        """Primary key. Two records with the same key are duplicates."""
        return (self.task_id, self.trial, self.config)


class RejectReason(StrEnum):
    MALFORMED = "malformed"
    UNKNOWN_ROUTE = "unknown_route"
    TOKEN_IDENTITY = "token_identity"
    DUPLICATE_KEY = "duplicate_key"


class Rejected(_Frozen):
    """A source row an adapter could not translate. It goes to quarantine, never silently away."""

    reason: RejectReason
    raw_ref: str = Field(min_length=1, description="Where the row came from: file:line, run ID.")
    detail: str = ""


type AdapterItem = EvalRecord | Rejected


class Adapter(Protocol):
    def read(self, path: Path) -> Iterator[AdapterItem]:
        """Yield one record or one rejection per source row, in source order."""
        ...


def reject_duplicates(items: Iterable[AdapterItem]) -> Iterator[AdapterItem]:
    """Pass items through, turning every repeat of a primary key into a rejection."""
    seen: dict[tuple[str, int, RunConfig], str] = {}
    for item in items:
        if isinstance(item, EvalRecord):
            first = seen.get(item.key)
            if first is None:
                seen[item.key] = item.provenance.source_ref
            else:
                yield Rejected(
                    reason=RejectReason.DUPLICATE_KEY,
                    raw_ref=item.provenance.source_ref,
                    detail=f"same (task_id, trial, config) as {first}",
                )
                continue
        yield item
