# breakeven-mvp

Joins task-level eval results with first-party list prices to answer one question: **is the dearer model configuration worth it?**

The spec is [docs/PRD.md](docs/PRD.md).

## Use cases

- **Model upgrade.** Is the frontier model worth it over the cheap one for your coding agent? On the public sample, Claude Opus 4.7 passes 5.8 points more SWE-bench Verified tasks than DeepSeek V4 Pro at $34.53 per extra success: worth it if a failed task costs more than about 21 minutes of engineering time.
- **Effort level.** Same model, higher reasoning effort: does the extra spend buy a reliable gain or noise? The synthetic private eval compares `synthetic-model-c` at `medium` and `high`.
- **Your own evals and rates.** Run your internal eval set through the same pipeline with your negotiated or gateway prices in `data/price_overrides.yaml`, and see whether an enterprise discount or an in-region premium flips a verdict.
- **Reviews and dashboards.** `snapshot.json` holds every config and pair, precomputed and deterministic, for a procurement review, a model-choice decision record or a static page; `--format plain` gives agents and scripts a stable report.

## What it measures

Every pair of configurations is compared on the intersection of tasks both ran (a paired comparison), using a paired bootstrap 95% confidence interval for the pass-rate difference.

For each candidate compared against a baseline, the pipeline reports:

- **Cost per extra success**: extra cost per task divided by extra pass rate — what you pay for each additional solved task, independent of labour rates.
- **Break-even time**: cost per extra success divided by one assumed hourly rate — the staff time each extra success must save to pay for itself. The rate is engineering time at $100/h by default, an assumption rather than a valuation; `--hourly-rate` on `run` and `browse` replaces it, and each output states the rate it used once.
- **Verdict**, checked in order:
  - **Dominates**: cheaper or the same cost, with a reliable gain in pass rate (CI above zero).
  - **Dominated**: the same cost or dearer, with no reliable gain in pass rate (CI lower bound at or below zero, including noise-level gains).
  - **Trade-off**: dearer with a reliable gain, or cheaper with a reliable drop — weigh it with cost per extra success and break-even time.
  - **Inconclusive**: cheaper, but the pass-rate CI crosses zero.

## Data and pricing

- **Public sample**: 8 configurations from Epoch AI's SWE-bench Verified runs, reduced at fetch time to numeric telemetry only (task IDs, scores, token counts, and config labels) — never raw logs, prompts, or transcripts. Epoch AI data is CC BY 4.0 and SWE-bench task IDs are MIT; see [data/ATTRIBUTION.md](data/ATTRIBUTION.md).
- **List prices**: first-party list prices from [pydantic/genai-prices](https://github.com/pydantic/genai-prices) (MIT), pinned at commit `196a8bf8`. For Qwen 3.7 Max we use OpenRouter's reseller list price, set as an override.
- **Synthetic private eval**: `examples/private_eval.jsonl` is made-up data for three pseudo models (`synthetic-model-a`, `-b`, `-c`) behind a fictional `synthetic-gateway`, each with a made-up price, showing how an enterprise brings its own evals and rates. See [examples/README.md](examples/README.md).
- **Price overrides**: `data/price_overrides.yaml` holds negotiated or reseller prices (here, the synthetic ones and Qwen 3.7 Max), deliberate unpriced decisions, an optional enterprise discount on catalogue prices, and an optional in-region premium.

## Run

With [mise](https://mise.jdx.dev):

```bash
mise install
mise run install
mise run verify
```

Without mise, with [uv](https://docs.astral.sh/uv/) and Python 3.14:

```bash
uv sync
uv run pytest
uv run breakeven-mvp --help
```

Run the pipeline:

```bash
mise run pipeline -- --input <evals.jsonl|csv> --overrides <yaml> --out <dir> --seed <int>
```

With no arguments, it runs the committed Epoch fixture plus the synthetic private eval.

`--format` picks the report style. `auto`, the default, gives Rich tables on a terminal and plain text when stdout is piped or `NO_COLOR`, `TERM=dumb` or `CI` is set. `plain` is the stable format for agents and scripts; `rich` forces tables. Status lines go to stderr.

```bash
mise run pipeline | cat                 # plain text
mise run pipeline -- --format rich      # Rich tables
mise run pipeline -- --hourly-rate 80   # another assumed rate for break-even time
```

`breakeven-mvp browse` (same input options) opens a small terminal UI: select a config row to make it the baseline and see its pairs; `q` quits.

## Outputs

- **CLI report**: per-config pass rate and cost metrics, pair verdicts against a chosen baseline, quarantine counts and reasons, unpriced configs, applied overrides, and pricing caveats.
- **`snapshot.json`**: precomputed metrics and verdicts for every configuration and ordered pair. Deterministic (`Decimal` money, stable sorts, seeded bootstrap, no wall-clock time): two runs on the same inputs produce byte-identical output.
- **GitHub Pages**: a static page that renders `snapshot.json` directly (Pareto scatter of cost per task against pass rate with CI whiskers, summary table, verdict callout, and attribution).

The page is not published yet. Build and preview it locally with `mise run site`; CI deploys it to GitHub Pages only when the workflow is run by hand on `main`.

## Limitations

- SWE-bench Verified tasks are not your production tasks; public data proves the method, while private evals make it relevant.
- Scores come from Epoch AI's Inspect harness rather than vendor-reported numbers; reasoning effort is part of the config, and task and harness versions drift across runs.
- Prices are one pinned snapshot of first-party list prices at the base tier and off-peak rate, and runs routed through Epoch's proxy are priced at those first-party rates. For Qwen 3.7 Max we use OpenRouter's reseller list price.
- The newest anonymously readable Epoch runs are from mid-2026; newer frontier runs are not publicly accessible.
- Epoch's CC BY grant does not name the log files; the fixture relies on Epoch publishing the log URLs in its CC BY data and keeps numeric telemetry only. If Epoch objects, `data/` is removed and the public view falls back to Epoch's published pass rates.
- Verdicts cover marginal variable cost only; fixed infrastructure, hosting, maintenance, and silent failures are not modelled.

Full list: [docs/PRD.md](docs/PRD.md#12-assumptions-and-limitations).

## Licence

Code: MIT, see [LICENSE](LICENSE). Data in `data/` keeps its own licence, credited in `data/ATTRIBUTION.md`.
