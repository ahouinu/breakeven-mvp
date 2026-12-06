# breakeven-mvp

[![ci](https://github.com/ahouinu/breakeven-mvp/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ahouinu/breakeven-mvp/actions/workflows/ci.yml)
[![Code licence: MIT](https://img.shields.io/badge/code%20licence-MIT-blue.svg)](LICENSE)
[![Data licence: CC BY 4.0](https://img.shields.io/badge/data%20licence-CC%20BY%204.0-lightgrey.svg)](data/ATTRIBUTION.md)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/downloads/)

breakeven-mvp joins task-level eval results with public list prices. It answers one question: **is the dearer model configuration worth it?**

View the live page at https://ahouinu.github.io/breakeven-mvp/.

[![The snapshot page: verdict, figures and the Pareto chart for the synthetic private eval](docs/img/page.png)](https://ahouinu.github.io/breakeven-mvp/)

The spec is [docs/PRD.md](docs/PRD.md).

This is a time-limited project built for fun. No further changes are planned.

## Why a separate pipeline

Evals answer "how good is it?" This pipeline answers "is the extra quality worth the extra money?" It sits downstream of your existing eval pipeline. Give it task-level results with token counts. It prices them, compares every pair of configurations and computes the break-even.

Keeping it outside the eval harness makes it:

- **Cheap.** It reads existing results and needs no model calls or GPUs. After a price change or a new negotiated rate, you rerun this step, not the eval.
- **Fast.** The full public sample (8 configs, 484 tasks, 10,000 bootstrap resamples per pair) runs in about 10 seconds on a laptop.
- **Deterministic.** It uses `Decimal` money, a seeded bootstrap and stable sorts. The same inputs produce a byte-identical `snapshot.json`.
- **Independent of the harness.** Any eval that emits one row per task and trial, with a score and token counts, plugs in through an adapter. You can change prices, overrides and the hourly-rate assumption without touching the eval.

## Use cases

The CLI runs unattended:

- **Locally.** Use `breakeven-mvp run` after an eval. Use `breakeven-mvp browse` to pick a baseline and read the pairs.
- **By an agent.** `--format plain` produces a stable text report. `snapshot.json` holds every number in structured form.
- **In a Unix pipe.** The report goes to stdout and status lines go to stderr. That supports pipes such as `breakeven-mvp run --format plain | grep trade_off`.
- **In a nightly batch job.** Run it after the nightly eval batch, for example in GitHub Actions, then commit or publish `snapshot.json`. Diff it against yesterday's to spot a new verdict when a model, price or effort level changes.

## How it works

```mermaid
flowchart LR
    epoch["Epoch AI logs<br/>(mise run fetch)"] --> fixture["data/epoch fixture"]
    fixture --> ingest
    private["Private eval<br/>JSONL / CSV"] --> ingest
    ingest["Ingest<br/>adapters + normaliser"] -->|EvalRecord| validate["Validate<br/>quarantine bad rows"]
    validate --> price["Price<br/>genai-prices + overrides"]
    price --> aggregate["Aggregate<br/>per config"]
    aggregate --> compare["Compare<br/>paired bootstrap, verdicts"]
    compare --> report["CLI report<br/>plain / rich / TUI"]
    compare --> snapshot["snapshot.json"]
    snapshot --> page["Static page"]
```

Adapters only translate source rows into `EvalRecord`, the single data contract. Validation, pricing and statistics run after that. Adding a new eval source needs only a new adapter.

## What it measures

The pipeline compares every pair of configurations on the intersection of tasks both ran (a paired comparison). It uses a paired bootstrap 95% confidence interval (CI) for the pass-rate difference.

For each candidate against a baseline, it reports:

- **Cost per extra success**: extra cost per task divided by extra pass rate. This is what you pay for each additional solved task, independent of labour rates.
- **Break-even time**: cost per extra success divided by one assumed hourly rate. This is the staff time each extra success must save to pay for itself. The default is $100/h of engineering time, an assumption rather than a valuation. `--hourly-rate` on `run` and `browse` replaces it. Each output states the rate used once.
- **Verdict**, checked in order:
  - **Dominates**: cheaper or the same cost, with a reliable pass-rate gain (CI above zero).
  - **Dominated**: the same cost or dearer, with no reliable pass-rate gain (CI lower bound at or below zero, including noise-level gains).
  - **Trade-off**: dearer with a reliable gain, or cheaper with a reliable drop. Weigh it with cost per extra success and break-even time.
  - **Inconclusive**: cheaper, but the pass-rate CI crosses zero.

## Data and pricing

- **Public sample**: 8 configurations from Epoch AI's SWE-bench Verified runs. Fetch reduces them to numeric telemetry only (task IDs, scores, token counts and config labels), with no raw logs, prompts or transcripts. Epoch AI data is CC BY 4.0 and SWE-bench task IDs are MIT. See [data/ATTRIBUTION.md](data/ATTRIBUTION.md).
- **List prices**: first-party list prices from [pydantic/genai-prices](https://github.com/pydantic/genai-prices) (MIT), pinned at commit `196a8bf8`. Qwen 3.7 Max uses OpenRouter's reseller list price, set as an override.
- **Synthetic private eval**: `examples/private_eval.jsonl` holds made-up data for three pseudo models (`synthetic-model-a`, `-b`, `-c`) behind a fictional `synthetic-gateway`, each with a made-up price. It shows how an enterprise brings its own evals and rates. See [examples/README.md](examples/README.md).
- **Price overrides**: `data/price_overrides.yaml` holds negotiated or reseller prices (here, the synthetic models and Qwen 3.7 Max), deliberate unpriced decisions, an optional enterprise discount on catalogue prices and an optional in-region premium.

## Run

With [mise](https://mise.jdx.dev):

```bash
mise install
mise run install
mise run verify
```

Behind a corporate proxy, set your internal package index in `uv.toml` at the repository root; the file holds a commented placeholder.

Without mise, use [uv](https://docs.astral.sh/uv/) and Python 3.14:

```bash
uv sync
uv run pytest
uv run breakeven-mvp --help
```

Run the pipeline:

```bash
mise run pipeline -- --input <evals.jsonl|csv> --overrides <yaml> --out <dir> --seed <int>
```

With no arguments, it runs the committed Epoch fixture and the synthetic private eval.

`--format` picks the report style. `auto` (the default) prints Rich tables on a terminal, and plain text when stdout is piped or `NO_COLOR`, `TERM=dumb` or the `CI` environment variable is set. `plain` gives a stable format for agents and scripts. `rich` forces tables. Status lines go to stderr.

```bash
mise run pipeline | cat                 # plain text
mise run pipeline -- --format rich      # Rich tables
mise run pipeline -- --hourly-rate 80   # another assumed rate for break-even time
```

![The CLI report with Rich tables](docs/img/cli.webp)

`mise run browse` (fallback: `uv run breakeven-mvp browse`) takes the same input options after `--` and opens a terminal UI. Select a config row to make it the baseline and see its pairs. Press `q` to quit.

![The browse terminal UI](docs/img/tui.svg)

## Outputs

- **CLI report**: per-config pass rate and cost metrics, pair verdicts against a chosen baseline, quarantine counts and reasons, unpriced configs, applied overrides and pricing caveats.
- **`snapshot.json`**: precomputed metrics and verdicts for every configuration and ordered pair. Outputs are deterministic (`Decimal` money, stable sorts, seeded bootstrap, no wall-clock time). Two runs on the same inputs produce byte-identical output.
- **GitHub Pages**: a static page that renders `snapshot.json` directly. It shows a Pareto scatter of cost per task against pass rate with CI whiskers, a summary table, a verdict callout and attribution.

The page is live at https://ahouinu.github.io/breakeven-mvp/. It is published from the `gh-pages` branch, which contains only the built site. Run `mise run preview` to build and serve it locally at http://localhost:8000. To update the live page, rebuild with `mise run site` and push the built `site/` directory to `gh-pages`.

## Limitations

- SWE-bench Verified tasks are not your production tasks. Public data proves the method, while private evals make it relevant.
- Scores come from Epoch AI's Inspect harness, not vendor-reported numbers. Reasoning effort is part of the config. Task and harness versions drift across runs.
- Prices come from one pinned snapshot of first-party list prices at the base tier and off-peak rate. The pipeline prices runs routed through Epoch's proxy at those first-party rates.
- The newest anonymously readable Epoch runs are from mid-2026. Newer frontier runs are not publicly accessible.
- Epoch's CC BY grant does not name the log files. The fixture relies on Epoch publishing the log URLs in its CC BY data and keeps numeric telemetry only. If Epoch objects, we remove `data/` and the public view falls back to Epoch's published pass rates.
- Verdicts cover marginal variable cost only. They do not model fixed infrastructure, hosting, maintenance or silent failures.
- On an 80-column terminal, `--format rich` drops the verdict column. Use `--format plain` or a wider terminal.
- The `run` command reads inputs from files, not stdin.

Full list: [docs/PRD.md](docs/PRD.md#12-assumptions-and-limitations).

## Repository layout

```text
src/breakeven_mvp/
  contract.py        EvalRecord, the single data contract
  ingest/            Epoch fetch and adapter, private adapter, per-provider token normaliser
  pricing/           genai-prices catalogue, model mapping, overrides, price resolution
  analysis/          validate, aggregate, compare (paired bootstrap and verdicts)
  cli.py             Typer CLI: run, browse, fetch, version
  report.py          plain report; rich_report.py (Rich tables) and tui.py (TUI)
  snapshot.py        writes deterministic snapshot.json
data/                Epoch fixture, pinned price catalogue, price overrides, attribution
examples/            synthetic private eval
site/                static page rendering snapshot.json
tests/               mirrors src/, plus an adapter contract suite
docs/                PRD (spec) and AGENT-LOG (decisions and caught AI mistakes)
mise.toml            all tasks; mise run verify is the gate GitHub Actions runs
```

## Licence

Code: MIT, see [LICENSE](LICENSE). Data in `data/` keeps its own licence, credited in `data/ATTRIBUTION.md`.
