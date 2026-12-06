"""The shared adapter contract. Every adapter registers a harness in HARNESSES and passes."""

from pathlib import Path

import pytest

from cost_pipeline.contract import EvalRecord, Rejected, RejectReason
from tests.contract import epoch, private, reference
from tests.contract.harness import Case, Harness

HARNESSES = [reference.HARNESS, epoch.HARNESS, private.HARNESS]


@pytest.fixture(params=HARNESSES, ids=lambda harness: harness.name)
def harness(request: pytest.FixtureRequest) -> Harness:
    return request.param


def read_case(
    harness: Harness, case: Case, tmp_path: Path
) -> tuple[list[EvalRecord], list[Rejected]]:
    items = list(harness.adapter.read(harness.write(case, tmp_path)))
    records = [item for item in items if isinstance(item, EvalRecord)]
    rejected = [item for item in items if isinstance(item, Rejected)]
    assert len(records) + len(rejected) == len(items)
    return records, rejected


def test_valid_row_becomes_a_scored_record(harness: Harness, tmp_path: Path) -> None:
    records, rejected = read_case(harness, Case.VALID, tmp_path)
    assert rejected == []
    [record] = records
    assert isinstance(record.passed, bool)
    assert record.tokens.billed_total > 0


def test_unscored_row_is_a_record_with_no_result(harness: Harness, tmp_path: Path) -> None:
    records, rejected = read_case(harness, Case.UNSCORED, tmp_path)
    assert rejected == []
    [record] = records
    assert record.passed is None


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        (Case.MALFORMED, RejectReason.MALFORMED),
        (Case.UNKNOWN_ROUTE, RejectReason.UNKNOWN_ROUTE),
        (Case.TOKEN_IDENTITY, RejectReason.TOKEN_IDENTITY),
    ],
)
def test_bad_row_is_rejected_with_its_reason(
    harness: Harness, tmp_path: Path, case: Case, reason: RejectReason
) -> None:
    records, rejected = read_case(harness, case, tmp_path)
    assert records == []
    [rejection] = rejected
    assert rejection.reason is reason
    assert rejection.raw_ref


def test_repeated_key_keeps_the_first_and_rejects_the_rest(
    harness: Harness, tmp_path: Path
) -> None:
    records, rejected = read_case(harness, Case.DUPLICATE_KEY, tmp_path)
    [record] = records
    [rejection] = rejected
    assert rejection.reason is RejectReason.DUPLICATE_KEY
    assert rejection.raw_ref != record.provenance.source_ref


def test_every_case_is_covered() -> None:
    covered = {
        Case.VALID,
        Case.UNSCORED,
        Case.MALFORMED,
        Case.UNKNOWN_ROUTE,
        Case.TOKEN_IDENTITY,
        Case.DUPLICATE_KEY,
    }
    assert covered == set(Case)
