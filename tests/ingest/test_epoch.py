"""The Epoch adapter over the committed fixture (docs/PRD.md §3)."""

import json
from pathlib import Path

import pytest

from breakeven_mvp.contract import EvalRecord, Rejected
from breakeven_mvp.ingest.epoch import (
    ROW_FIELDS,
    USAGE_FIELDS,
    USAGE_NAMES,
    EpochAdapter,
    translate,
)
from breakeven_mvp.ingest.normalise import NormaliseError, ReportedTokens, normalise

FIXTURE = Path(__file__).parents[2] / "data" / "epoch" / "swe_bench_verified.jsonl"

# (provider, model, effort) → (run id, pass, scored), from the PRD §3 fixture table.
EXPECTED = {
    ("anthropic", "claude-opus-4-7", "max"): ("nCmGWWMBip2s9AVEZNYXDX", 404, 484),
    ("epoch", "gemini-3.5-flash", "high"): ("dwRzFGTghYEy4HNZajJXoc", 384, 484),
    ("epoch", "deepseek-v4-pro", "max"): ("WUk3f44JhxtAJaSxi6gFZR", 375, 483),
    ("epoch", "qwen3.7-max", "default"): ("83hhDhcT9UUrZ2NiUbWSUU", 374, 484),
    ("openai", "gpt-5.4-2026-03-05", "high"): ("i9HTMbAxcwsrTf2w2FuJ6N", 372, 484),
    ("anthropic", "claude-sonnet-4-6", "default"): ("KEdgiMmtJKHxgGiS82agYj", 364, 484),
    ("openai", "gpt-5-2025-08-07", "high"): ("C85Bnci9xVzq5jmt8zNnbw", 356, 484),
    ("openai", "gpt-5-2025-08-07", "medium"): ("FCCkMNVHcjLLUDeNFqTGRL", 346, 484),
}


@pytest.fixture(scope="module")
def records() -> list[EvalRecord]:
    items = list(EpochAdapter().read(FIXTURE))
    rejected = [item for item in items if isinstance(item, Rejected)]
    assert rejected == []
    return [item for item in items if isinstance(item, EvalRecord)]


@pytest.fixture(scope="module")
def raw_rows() -> list[dict]:
    with FIXTURE.open(encoding="utf-8") as lines:
        return [json.loads(line) for line in lines]


def test_fixture_extracts_the_eight_configs(records: list[EvalRecord]) -> None:
    by_config: dict[tuple[str, str, str], list[EvalRecord]] = {}
    for record in records:
        key = (record.config.provider, record.config.model, record.config.effort)
        by_config.setdefault(key, []).append(record)
    assert by_config.keys() == EXPECTED.keys()
    for key, (run_id, passes, scored) in EXPECTED.items():
        rows = by_config[key]
        assert len(rows) == 484
        assert sum(r.passed is True for r in rows) == passes, key
        assert sum(r.passed is not None for r in rows) == scored, key
        assert {r.trial for r in rows} == {0}
        assert {r.config.harness for r in rows} == {"swe_bench_verified"}
        assert all(r.provenance.source_ref.endswith(f"run {run_id}") for r in rows)
        assert all("CC BY 4.0" in r.provenance.licence for r in rows)


def test_fixture_rows_carry_only_allowlisted_fields(raw_rows: list[dict]) -> None:
    for row in raw_rows:
        assert row.keys() <= ROW_FIELDS
        assert row["usage"].keys() <= USAGE_FIELDS
        assert all(isinstance(v, int) for v in row["usage"].values())


def test_fixture_is_sorted_and_canonically_encoded() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    rows = [json.loads(line) for line in text.splitlines()]
    canonical = "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows)
    assert text == canonical
    keys = [(r["model"], r["effort"], r["harness"], r["task_id"], r["trial"]) for r in rows]
    assert keys == sorted(keys)


def test_no_fixture_row_is_ambiguous_between_routes(raw_rows: list[dict]) -> None:
    """Another route's semantics fit a row only where they give the same canonical tokens.

    They coincide when the count that tells them apart is zero (Sonnet 4.6 reports no
    reasoning, three GPT-5.4 samples have no cache reads), so the choice cannot change cost.
    """
    others = [("anthropic", "x"), ("openai", "x"), ("epoch", "gemini-x")]
    coincide = 0
    for row in raw_rows:
        reported = ReportedTokens(**{USAGE_NAMES[k]: v for k, v in row["usage"].items()})
        provider, _, model = row["model"].partition("/")
        own = normalise(provider, model, reported)
        for other in others:
            try:
                tokens = normalise(*other, reported)
            except NormaliseError:
                continue
            assert tokens == own, (row["model"], row["task_id"], other)
            coincide += 1
    assert coincide > 0


def test_sample_with_no_scorer_key_becomes_an_unscored_record(records: list[EvalRecord]) -> None:
    unscored = [r for r in records if r.passed is None]
    assert [(r.config.model, r.task_id) for r in unscored] == [
        ("deepseek-v4-pro", "django__django-16560")
    ]
    assert unscored[0].tokens.billed_total > 0


def test_extra_field_is_malformed() -> None:
    line = json.dumps(
        {
            "run_id": "r",
            "model": "anthropic/m",
            "effort": "default",
            "harness": "h",
            "task_id": "t",
            "trial": 0,
            "score": "C",
            "error": False,
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
            "explanation": "text",
        }
    )
    item = translate(line, "f:1")
    assert isinstance(item, Rejected)
    assert item.reason == "malformed"


@pytest.mark.parametrize(
    ("model", "usage", "reason"),
    [
        (
            "claude-opus-4-7",
            {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
            "unknown_route",
        ),
        (
            "google/gemini-3.5-flash",
            {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
            "unknown_route",
        ),
        ("anthropic/m", {"input_tokens": 1, "output_tokens": 1}, "malformed"),
        (
            "anthropic/m",
            {"input_tokens": 1, "output_tokens": 1, "total_tokens": 3},
            "token_identity",
        ),
    ],
)
def test_rows_the_normaliser_cannot_place_are_rejected(
    model: str, usage: dict[str, int], reason: str
) -> None:
    row = {
        "run_id": "r",
        "model": model,
        "effort": "default",
        "harness": "h",
        "task_id": "t",
        "trial": 0,
        "score": "C",
        "error": False,
        "usage": usage,
    }
    item = translate(json.dumps(row), "f:1")
    assert isinstance(item, Rejected)
    assert item.reason == reason
