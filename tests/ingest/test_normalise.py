import pytest

from cost_pipeline.contract import RejectReason, Tokens
from cost_pipeline.ingest.normalise import KNOWN_ROUTES, NormaliseError, ReportedTokens, normalise

R = ReportedTokens

# One sample per route, shaped as that route reports it, with the canonical tokens it means.
CASES = {
    ("anthropic", "claude-opus-4-7"): (
        R(input=100, cache_read=1000, cache_write=50, output=40, reasoning=10, total=1190),
        Tokens(input_uncached=100, cache_read=1000, cache_write=50, output=40, reasoning=10),
    ),
    # Input includes cache reads: total = input + output.
    ("openai", "gpt-5.4-2026-03-05"): (
        R(input=1100, cache_read=1000, output=40, reasoning=10, total=1140),
        Tokens(input_uncached=100, cache_read=1000, output=40, reasoning=10),
    ),
    # Output excludes reasoning: total = input + output + cache_read + reasoning.
    ("epoch", "gemini-3.5-flash"): (
        R(input=100, cache_read=1000, output=40, reasoning=10, total=1150),
        Tokens(input_uncached=100, cache_read=1000, output=50, reasoning=10),
    ),
    # Anthropic-shaped, cache writes included.
    ("epoch", "qwen3.7-max"): (
        R(input=100, cache_read=1000, cache_write=50, output=40, reasoning=10, total=1190),
        Tokens(input_uncached=100, cache_read=1000, cache_write=50, output=40, reasoning=10),
    ),
}


def identity_error(provider: str, model: str, reported: ReportedTokens) -> NormaliseError:
    with pytest.raises(NormaliseError) as caught:
        normalise(provider, model, reported)
    assert caught.value.reason is RejectReason.TOKEN_IDENTITY
    return caught.value


@pytest.mark.parametrize("route", CASES, ids="/".join)
def test_identity_holds_for_each_route(route: tuple[str, str]) -> None:
    reported, expected = CASES[route]
    tokens = normalise(*route, reported)
    assert tokens == expected
    assert tokens.billed_total == reported.total


@pytest.mark.parametrize("route", CASES, ids="/".join)
def test_identity_fails_for_each_route(route: tuple[str, str]) -> None:
    reported, _ = CASES[route]
    error = identity_error(*route, reported.model_copy(update={"total": reported.total + 1}))
    assert "reported total" in error.detail


@pytest.mark.parametrize(
    ("route", "other"),
    [
        (("openai", "gpt-5.4-2026-03-05"), ("anthropic", "claude-opus-4-7")),
        (("epoch", "gemini-3.5-flash"), ("epoch", "deepseek-v4-pro")),
        (("anthropic", "claude-opus-4-7"), ("openai", "gpt-5")),
    ],
)
def test_a_sample_read_under_the_wrong_route_fails(
    route: tuple[str, str], other: tuple[str, str]
) -> None:
    reported, _ = CASES[route]
    identity_error(*other, reported)


@pytest.mark.parametrize(("provider", "model"), [("google", "gemini-3.5-flash"), ("openai", "")])
def test_unknown_route_is_rejected_not_guessed(provider: str, model: str) -> None:
    reported, _ = CASES[("epoch", "gemini-3.5-flash")]
    with pytest.raises(NormaliseError) as caught:
        normalise(provider, model, reported)
    assert caught.value.reason is RejectReason.UNKNOWN_ROUTE


def test_known_routes() -> None:
    assert frozenset({"anthropic", "openai", "epoch"}) == KNOWN_ROUTES


def test_epoch_gemini_needs_the_gemini_prefix() -> None:
    # "gemini" without the dash is not a Gemini model name: Anthropic shape applies.
    reported = R(input=1, output=2, reasoning=1, total=3)
    assert normalise("epoch", "geminilike", reported).output == 2
    assert normalise("epoch", "gemini-x", reported.model_copy(update={"total": 4})).output == 3


def test_absent_counts_are_zero() -> None:
    tokens = normalise("anthropic", "claude-sonnet-4-6", R(input=1, output=2, total=3))
    assert tokens == Tokens(input_uncached=1, output=2)


def test_openai_cache_reads_above_input_are_an_identity_failure() -> None:
    error = identity_error("openai", "gpt-5", R(input=5, cache_read=10, output=10, total=15))
    assert "negative input_uncached" in error.detail


def test_reasoning_above_output_is_an_identity_failure() -> None:
    error = identity_error("anthropic", "m", R(input=5, output=2, reasoning=3, total=7))
    assert "reasoning exceeds output" in error.detail


def test_reported_tokens_need_input_output_and_total() -> None:
    with pytest.raises(ValueError, match="total"):
        ReportedTokens.model_validate({"input": 1, "output": 1})
