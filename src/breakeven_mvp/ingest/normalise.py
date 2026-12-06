"""Per-route token normaliser: reported counts → canonical `Tokens` (docs/PRD.md §5).

Token semantics follow the route that served the run, not the model's vendor. The route is
the provider prefix of the model string the eval reports (`epoch/gemini-3.5-flash` →
provider `epoch`, model `gemini-3.5-flash`).

| Route              | Reported input           | Reported output              |
|--------------------|--------------------------|------------------------------|
| `anthropic/`       | excludes cache           | includes reasoning           |
| `openai/`          | includes cache reads     | includes reasoning           |
| `epoch/` Gemini    | excludes cache reads     | excludes reasoning (add it)  |
| `epoch/` others    | excludes cache           | includes reasoning           |

After translation every route meets one identity: the reported total equals
`Tokens.billed_total`. Each route's identity in the PRD reduces to it. A route not in the
table is rejected, never guessed: `google/` Gemini, for one, counts input differently.

`normalise` never builds a `Rejected`: it does not know where the row came from. Each
adapter catches `NormaliseError` and builds its own.
"""

from pydantic import BaseModel, ConfigDict, NonNegativeInt

from breakeven_mvp.contract import RejectReason, Tokens

KNOWN_ROUTES: frozenset[str] = frozenset({"anthropic", "openai", "epoch"})


class ReportedTokens(BaseModel):
    """The provider's own counts, exactly as reported. A count not reported is 0."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input: NonNegativeInt
    output: NonNegativeInt
    cache_read: NonNegativeInt = 0
    cache_write: NonNegativeInt = 0
    reasoning: NonNegativeInt = 0
    total: NonNegativeInt


class NormaliseError(ValueError):
    """An unknown route or a token-identity failure. The adapter turns it into a `Rejected`."""

    def __init__(self, reason: RejectReason, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


def _identity_error(detail: str) -> NormaliseError:
    return NormaliseError(RejectReason.TOKEN_IDENTITY, detail)


def _counts(provider: str, model: str, r: ReportedTokens) -> dict[str, int]:
    """Translate reported counts under the route's semantics."""
    # Anthropic shape: input excludes both cache kinds, output includes reasoning.
    counts = {
        "input_uncached": r.input,
        "cache_read": r.cache_read,
        "cache_write": r.cache_write,
        "output": r.output,
        "reasoning": r.reasoning,
    }
    if provider == "openai":
        # Input includes cache reads, so subtract them.
        counts["input_uncached"] = r.input - r.cache_read
    elif provider == "epoch" and model.startswith("gemini-"):
        # Output excludes reasoning, so add it back.
        counts["output"] = r.output + r.reasoning
    return counts


def normalise(provider: str, model: str, reported: ReportedTokens) -> Tokens:
    """Apply the PRD §5 route table. Raise NormaliseError on an unknown route or a
    token-identity failure."""
    if provider not in KNOWN_ROUTES:
        raise NormaliseError(
            RejectReason.UNKNOWN_ROUTE, f"route {provider!r} is not in the route table"
        )
    if not model:
        raise NormaliseError(RejectReason.UNKNOWN_ROUTE, f"route {provider!r} names no model")
    counts = _counts(provider, model, reported)
    negative = sorted(kind for kind, count in counts.items() if count < 0)
    if negative:
        raise _identity_error(f"{provider}: negative {', '.join(negative)} after translation")
    if counts["reasoning"] > counts["output"]:
        raise _identity_error(f"{provider}: reasoning exceeds output")
    tokens = Tokens(**counts)
    if tokens.billed_total != reported.total:
        raise _identity_error(
            f"{provider}: reported total {reported.total} != billed {tokens.billed_total}"
        )
    return tokens
