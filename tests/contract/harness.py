"""What an adapter supplies to join the shared contract suite.

A harness writes one source file per contract case, in its adapter's own format. The
suite then checks that the adapter turns each case into the same records and rejections.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from breakeven_mvp.contract import Adapter


class Case(StrEnum):
    VALID = "valid"
    UNSCORED = "unscored"
    MALFORMED = "malformed"
    UNKNOWN_ROUTE = "unknown_route"
    TOKEN_IDENTITY = "token_identity"
    DUPLICATE_KEY = "duplicate_key"


class CaseWriter(Protocol):
    def __call__(self, case: Case, directory: Path) -> Path:
        """Write a source for `case` under `directory` and return the path to read."""
        ...


@dataclass(frozen=True)
class Harness:
    name: str
    adapter: Adapter
    write: CaseWriter
