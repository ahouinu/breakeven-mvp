"""Serialise a `PipelineResult` to `snapshot.json`, the static page's only data source.

Everything the page shows is computed here, display strings included, so the page does no
maths (PRD §8). The file is deterministic (PRD §4): sorted keys, a fixed indent, collections
in the result's own sorted order, and no timestamps. Two runs on the same inputs write the
same bytes.

Encoding: `Decimal` money is a string, so no precision is lost; a `Fraction` is
`{"exact": "p/q", "float": x}`, the float for plotting only; dates are ISO strings.

`inputs` records what the result was computed from: each input file's path and sha256, plus
the price catalogue's upstream commit. `input_hash` is one sha256 over those, so a changed
byte in any input changes it; it covers file contents, not paths.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from breakeven_mvp.analysis.aggregate import ConfigSummary, PairSummary, PipelineResult
from breakeven_mvp.analysis.compare import RATE_ROLE, Verdict, rate_assumption

SCHEMA_VERSION = 3
"""2: one assumed hourly rate (`hourly_rate`) replaced the three rate bands.
3: each config carries `ci_low`/`ci_high`, a bootstrap 95% CI on its own pass rate."""
HEADLINE_SCENARIO = "swe_bench_verified"
"""The page's verdict callout: in this scenario, the priced config with the best pass rate
against the scenario's baseline. The default baseline is the cheapest config, so the callout
answers "is the best one worth what it costs over the cheapest?"."""

_ROOT = Path(__file__).resolve().parents[2]
"""Repository root. Paths under it are recorded relative to it, so the snapshot does not
depend on where the checkout lives."""

VERDICT_TEXT: Mapping[Verdict, str] = {
    Verdict.DOMINATES: "Dominates: at least as cheap and reliably better.",
    Verdict.DOMINATED: "Dominated: no cheaper and not reliably better.",
    Verdict.TRADE_OFF: "Trade-off: reliably better, at a higher cost.",
    Verdict.INCONCLUSIVE: "Inconclusive: cheaper, but the pass-rate change is within noise.",
}
_CHEAPER_TRADE_OFF = "Trade-off: reliably worse, at a lower cost."


def _verdict_text(p: PairSummary) -> str:
    if p.verdict is Verdict.TRADE_OFF and p.delta_cost < 0:
        return _CHEAPER_TRADE_OFF
    return VERDICT_TEXT[p.verdict]


@dataclass(frozen=True, slots=True)
class SnapshotInputs:
    """The files a pipeline run read."""

    epoch: Path
    private: Path
    catalogue: Path
    overrides: Path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _display_path(path: Path) -> str:
    resolved = path.resolve()
    if resolved.is_relative_to(_ROOT):
        return resolved.relative_to(_ROOT).as_posix()
    return resolved.name


def describe_inputs(inputs: SnapshotInputs) -> dict[str, Any]:
    """Each input's path and sha256, the catalogue commit, and one hash over all of them."""
    files = {
        role: {"path": _display_path(path), "sha256": _sha256(path)}
        for role, path in (
            ("epoch_fixture", inputs.epoch),
            ("private_eval", inputs.private),
            ("price_catalogue", inputs.catalogue),
        )
    }
    source = json.loads(inputs.catalogue.read_text(encoding="utf-8"))["source"]
    described: dict[str, Any] = {
        "files": files,
        "catalogue_commit": source["commit"],
        "overrides": {"path": _display_path(inputs.overrides), "sha256": _sha256(inputs.overrides)},
    }
    # The hash covers content only, so moving a file does not change it.
    content = {role: f["sha256"] for role, f in files.items()}
    content |= {"catalogue_commit": source["commit"], "overrides": _sha256(inputs.overrides)}
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return {**described, "input_hash": hashlib.sha256(canonical.encode()).hexdigest()}


def _usd(value: Decimal | None, places: int = 4) -> str | None:
    if value is None:
        return None
    return "$" + str(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN))


def _signed_usd(value: Decimal | None, places: int = 4) -> str | None:
    if value is None:
        return None
    return ("-" if value < 0 else "+") + (_usd(abs(value), places) or "")


def _pct(value: Fraction | float) -> str:
    return f"{float(value) * 100:.1f}%"


def _pp(value: Fraction | float) -> str:
    return f"{float(value) * 100:+.1f}pp"


def _break_even(hours: Decimal) -> str:
    """Whole minutes under an hour, else hours to one decimal place."""
    if hours < 1:
        minutes = (hours * 60).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
        return "<1 min" if minutes < 1 else f"{minutes} min"
    return f"{hours.quantize(Decimal('0.1'), rounding=ROUND_HALF_EVEN)} h"


def _config_display(c: ConfigSummary) -> dict[str, Any]:
    return {
        "pass_rate": _pct(c.pass_rate),
        "ci": f"{_pct(c.ci_low)}\N{EN DASH}{_pct(c.ci_high)}",
        "cost_per_task": _usd(c.cost_per_task),
        "cost_per_success": _usd(c.cost_per_success),
        "price": str(c.basis) if c.priced else f"unpriced ({c.unpriced_reason})",
        "plot": None
        if c.cost_per_task is None
        else {"x": float(c.cost_per_task), "y": float(c.pass_rate * 100)},
        "whisker": {"low": c.ci_low * 100, "high": c.ci_high * 100},
    }


def _pair_display(p: PairSummary) -> dict[str, Any]:
    # Cost per extra success, and the break-even time derived from it, mean something only
    # when the gain is real: the CI's lower bound is above 0.
    real_gain = p.ci_low > 0 and p.cost_per_extra_success is not None
    hours = p.break_even_hours
    return {
        "delta_pass": _pp(p.delta_pass),
        "ci": f"[{_pp(p.ci_low)}, {_pp(p.ci_high)}]",
        "delta_cost": _signed_usd(p.delta_cost),
        "cost_per_extra_success": _signed_usd(p.cost_per_extra_success, 2) if real_gain else None,
        "break_even": _break_even(hours) if real_gain and hours is not None else None,
        "verdict": _verdict_text(p),
    }


def _headline(result: PipelineResult) -> dict[str, Any] | None:
    baseline = result.baselines.get(HEADLINE_SCENARIO)
    pairs = {p.candidate: p for p in result.pairs if p.baseline == baseline}
    candidates = [c for c in result.configs if c.label in pairs]
    if not candidates:
        return None
    best = max(candidates, key=lambda c: (c.pass_rate, c.label))
    pair = pairs[best.label]
    shown = _pair_display(pair)
    sentence = (
        f"{best.label} against {baseline}: {shown['delta_pass']} pass rate "
        f"(95% CI {shown['ci']}) for {shown['delta_cost']} per task."
    )
    if shown["cost_per_extra_success"] is not None:
        sentence += f" That is {shown['cost_per_extra_success']} per extra success."
        if shown["break_even"] is not None:
            sentence += (
                f" It pays for itself if each extra success saves more than "
                f"{shown['break_even']} of staff time."
            )
    return {
        "scenario": HEADLINE_SCENARIO,
        "candidate": best.label,
        "baseline": baseline,
        "verdict": str(pair.verdict),
        "verdict_text": _verdict_text(pair),
        "summary": sentence,
    }


def _encode(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Fraction):
        return {"exact": str(value), "float": float(value)}
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"cannot serialise {type(value).__name__}")


def _plain(model: BaseModel) -> dict[str, Any]:
    """A model's fields as Python values. `model_dump` would turn a `Fraction` into a string
    before `_encode` could see it."""
    out: dict[str, Any] = {}
    for name in type(model).model_fields:
        value = getattr(model, name)
        if isinstance(value, BaseModel):
            value = _plain(value)
        elif isinstance(value, tuple):
            value = [_plain(v) if isinstance(v, BaseModel) else v for v in value]
        out[name] = value
    return out


def build_snapshot(result: PipelineResult, inputs: SnapshotInputs) -> dict[str, Any]:
    """The snapshot as plain data. Every collection keeps the result's sorted order."""
    configs = [{**_plain(c), "display": _config_display(c)} for c in result.configs]
    pairs = [{**_plain(p), "display": _pair_display(p)} for p in result.pairs]
    return {
        "schema_version": SCHEMA_VERSION,
        "inputs": describe_inputs(inputs),
        "seed": result.seed,
        "resamples": result.resamples,
        "hourly_rate": {
            "role": RATE_ROLE,
            "usd_per_hour": result.hourly_rate,
            "assumption": rate_assumption(result.hourly_rate),
        },
        "baselines": result.baselines,
        "headline": _headline(result),
        "configs": configs,
        "pairs": pairs,
        "quarantine_counts": result.quarantine_counts,
        "overrides_applied": [_plain(o) for o in result.overrides_applied],
        "caveats": list(result.caveats),
        "notes": [
            "Per-config CIs are unpaired bootstraps over tasks, for plot whiskers; compare "
            "configs with the paired CI in `pairs`.",
            "Cost per extra success and break-even time are shown only when the pair's CI "
            "lower bound is above 0.",
        ],
    }


def render_snapshot(result: PipelineResult, inputs: SnapshotInputs) -> str:
    snapshot = build_snapshot(result, inputs)
    return json.dumps(snapshot, default=_encode, sort_keys=True, indent=2, ensure_ascii=False)


def write_snapshot(result: PipelineResult, inputs: SnapshotInputs, path: Path) -> None:
    path.write_text(render_snapshot(result, inputs) + "\n", encoding="utf-8")
