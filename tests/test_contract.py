from typing import Any

import pytest
from pydantic import ValidationError

from breakeven_mvp.contract import (
    EvalRecord,
    Provenance,
    Rejected,
    RejectReason,
    RunConfig,
    Tokens,
    reject_duplicates,
)


def record(**changes: Any) -> EvalRecord:
    fields: dict[str, Any] = {
        "task_id": "t1",
        "scenario_id": "s",
        "config": RunConfig(provider="anthropic", model="m", harness="h"),
        "passed": True,
        "tokens": Tokens(input_uncached=1, output=2),
        "provenance": Provenance(source="test", source_ref="f:1", licence="test"),
    }
    return EvalRecord(**(fields | changes))


def test_record_is_frozen_and_closed() -> None:
    with pytest.raises(ValidationError):
        setattr(record(), "task_id", "t2")  # noqa: B010
    with pytest.raises(ValidationError):
        record(extra_field=1)


def test_record_carries_schema_version_and_defaults() -> None:
    r = record()
    assert r.schema_version == 1
    assert r.trial == 0
    assert r.config.effort == "default"


def test_config_is_a_value_object() -> None:
    a = RunConfig(provider="openai", model="gpt-5", effort="high", harness="h")
    assert a == RunConfig(provider="openai", model="gpt-5", effort="high", harness="h")
    assert a != a.model_copy(update={"effort": "medium"})
    assert len({a, RunConfig(provider="openai", model="gpt-5", effort="high", harness="h")}) == 1


def test_unreported_token_kinds_are_zero() -> None:
    assert Tokens(output=5) == Tokens(input_uncached=0, cache_read=0, cache_write=0, output=5)


def test_reasoning_is_a_subset_of_output() -> None:
    assert Tokens(output=5, reasoning=5).billed_total == 5
    with pytest.raises(ValidationError, match="reasoning"):
        Tokens(output=5, reasoning=6)


def test_negative_tokens_are_refused() -> None:
    with pytest.raises(ValidationError):
        Tokens(output=-1)


def test_billed_total_counts_every_kind_once() -> None:
    tokens = Tokens(input_uncached=1, cache_read=2, cache_write=4, output=8, reasoning=8)
    assert tokens.billed_total == 15


def test_duplicate_key_ignores_score_and_tokens() -> None:
    first = record()
    repeat = record(
        passed=False,
        tokens=Tokens(output=9),
        provenance=first.provenance.model_copy(update={"source_ref": "f:2"}),
    )
    other_trial = record(
        trial=1, provenance=first.provenance.model_copy(update={"source_ref": "f:3"})
    )
    out = list(reject_duplicates([first, repeat, other_trial]))
    assert out[0] is first
    assert isinstance(out[1], Rejected) and out[1].reason is RejectReason.DUPLICATE_KEY
    assert out[1].raw_ref == "f:2"
    assert out[2] is other_trial
