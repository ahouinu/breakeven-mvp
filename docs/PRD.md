# PRD: eval economics pipeline

Status: **sealed 2026-12-06**. Anything not listed here is out of scope. Changes go through a commit to this file, with the reason logged in `docs/AGENT-LOG.md`.

## 1. Summary

A reusable pipeline for task-level eval data, public or private, with any mix of models. It joins eval results with first-party list prices and answers one question: **is the dearer configuration worth it?**

- Epoch AI SWE-bench Verified is the public sample that proves the method.
- A synthetic private eval, with pseudo model names and made-up prices, shows the enterprise path end to end.

The engineering focus is the data contract: one canonical, deterministic record type with thin adapters at the edge (§4).

Headline outputs per comparison:

- cost per task and cost per successful task
- cost per extra successful task, the rate-free headline
- break-even time: the staff time each extra success must save, at one assumed hourly rate
- a verdict from a paired bootstrap over the shared tasks

Delivered as a Python CLI, a `snapshot.json`, and a static GitHub Pages view that only renders the snapshot.

## 2. Stack and verification

| Concern | Choice |
|---|---|
| Tools and tasks | `mise` (pins Python and uv, runs every task) |
| Python | 3.14. `.eval` zip members are zstd (method 93, stdlib `compression.zstd`) or deflate (method 8), depending on the Inspect version |
| Packaging | `uv`, with pydantic v2 and typer |
| Storage | Plain JSON / JSONL files. No database |
| Quality | `ruff check`, `ruff format --check`, `ty`, `pytest` |
| Hooks | pre-commit runs the same checks |
| CI | GitHub Actions with public actions (`jdx/mise-action`, `actions/upload-pages-artifact`, `actions/deploy-pages`) |

`mise run verify` is the single gate. It runs identically locally and in CI. CI builds the snapshot only after verify passes. Pages deploys only from a manual run on `main`, so publishing stays a deliberate step.

Excluded dependencies: numpy, scipy. Statistics use the stdlib.

## 3. Data

### Licensing boundary

The pipeline uses **eval telemetry**, never **trajectories**.

- Epoch AI licenses its own evaluation data under CC BY 4.0 (https://epoch.ai/benchmarks/use-this-data#licensing). The per-run log URLs come from Epoch's own benchmark CSV, published under that licence.
- Benchmark content belongs to its creators: SWE-bench is MIT (https://github.com/swe-bench/SWE-bench/blob/main/LICENSE). Model outputs belong under each provider's terms. Neither is extracted.
- Epoch gates its log viewer to stop transcripts being scraped into training data. We respect that intent: no prompts, transcripts, patches, test output or explanations leave the fetch step.

Hard rules:

- Never commit raw `.eval` archives or any member of them.
- The fixture is built from an **allowlist**, not a strip list: task ID, trial, score value, token counts, an error flag (boolean), and config metadata (model, effort, harness). Everything else is dropped at fetch time.
- `data/ATTRIBUTION.md` credits Epoch AI (CC BY 4.0, citation below) and SWE-bench (MIT, licence link above), states that the data was reduced to per-task numeric metrics, and states that no raw logs or trajectories are stored or redistributed.
- `data/` is not under the code's MIT licence; it keeps CC BY 4.0, and so does `snapshot.json`, which is derived from it.

Citation: Epoch AI, 'Capabilities & benchmarking'. Published online at epoch.ai. Retrieved from 'https://epoch.ai/benchmarks/use-this-data' [online resource]. Accessed <fetch date>.

### Epoch SWE-bench Verified

- Run inventory: `https://epoch.ai/data/benchmark_data.zip`, member `swe_bench_verified.csv`. It is rebuilt daily without a version, so ATTRIBUTION records the fetch date and the CSV's sha256. Column `id` is the run ID; `Logs` is the log URL.
- Log URL pattern: `https://epoch-benchmarks-staging-public.s3.us-east-2.amazonaws.com/inspect_ai_logs/<run_id>.eval`. Logs are reachable anonymously with range reads, but the bucket is not listable and not an officially documented download path.
- A `.eval` file is a zip. `header.json` and `summaries.json` hold everything needed, about 1.1 MB per run via range reads. Per-sample members are never read.
- Task set: 484 tasks, one epoch each. Epoch's `epoch` is 1-indexed, so `trial = epoch - 1`. Sample ID field: `id`.
- Score: `scores.swe_bench_scorer.value` is `"C"` (pass) or `"I"` (fail). An errored sample has no scorer key at all (`scores == {}`); read it with `.get` and treat it as unscored. Count unscored samples from the samples, never from the header.
- Config metadata: model from `header.eval.model`, effort from `plan.config.reasoning_effort` (absent → `default`), harness from `header.eval.task`.
- Duplicate runs of the same config: keep the newest, dated by per-sample timestamps (some headers were re-assembled after the run).

### Fixture: 8 configs

| Config | Run ID | Pass | Scored | Route in log | Priced |
|---|---|---|---|---|---|
| Claude Opus 4.7 (max) | `nCmGWWMBip2s9AVEZNYXDX` | 404 | 484 | `anthropic/` | yes |
| Gemini 3.5 Flash (high) | `dwRzFGTghYEy4HNZajJXoc` | 384 | 484 | `epoch/` | yes |
| DeepSeek V4 Pro (max) | `WUk3f44JhxtAJaSxi6gFZR` | 375 | 483 | `epoch/` | yes |
| Qwen 3.7 Max | `83hhDhcT9UUrZ2NiUbWSUU` | 374 | 484 | `epoch/` | by override: the reseller case |
| GPT-5.4 (high) | `i9HTMbAxcwsrTf2w2FuJ6N` | 372 | 484 | `openai/` | yes |
| Claude Sonnet 4.6 | `KEdgiMmtJKHxgGiS82agYj` | 364 | 484 | `anthropic/` | yes |
| GPT-5 (high) | `C85Bnci9xVzq5jmt8zNnbw` | 356 | 484 | `openai/` | yes |
| GPT-5 (medium) | `FCCkMNVHcjLLUDeNFqTGRL` | 346 | 484 | `openai/` | yes |

Why these: the set yields every verdict from real data. GPT-5 high vs medium is the same model at two efforts, the "is more effort worth it?" pair. Several cheaper configs dominate GPT-5 high.

Recorded across the fixture (a comparability caveat, not a blocker): all runs use the same agent harness and token limit, but SWE-bench task versions range 2.0.2 to 2.0.8, Inspect versions 0.3.174 to 0.3.239, and run dates 2026-02 to 2026-06.

### Synthetic private eval

`examples/private_eval.jsonl`: 86 made-up rows, labelled synthetic (scenario `synthetic_internal_tickets`), for four fictional configs: pseudo models `synthetic-model-a`, `-b` and `-c` behind a fictional `synthetic-gateway`, with c at two efforts, over 18 tickets. Each pseudo model has a made-up `price` entry in `data/price_overrides.yaml`. `provider` is a known route only so the normaliser's token semantics apply. The numbers give the private pairs every verdict. It is both the generic adapter's contract-test fixture and the end-to-end enterprise demo. It is core scope, never cut.

## 4. Data contract

`EvalRecord` is a frozen Pydantic v2 model, `extra="forbid"`, carrying `schema_version`.

| Field | Meaning |
|---|---|
| `task_id` | Task identifier within the scenario |
| `trial` | `int`, default 0. Index of a repeated run of the same task and config |
| `scenario_id` | e.g. `swe_bench_verified` |
| `config` | Value object: `provider` (as the eval data names it), `model`, `effort`, `harness`. Prices never come from `provider` (§6) |
| `passed` | `True` / `False` / `None` (unscored) |
| `tokens` | Canonical: `input_uncached`, `cache_read`, `cache_write`, `output`, `reasoning` |
| `provenance` | `source`, `source_ref`, `licence` |

Canonical tokens:

- `output` is every billed output token, reasoning included.
- `reasoning` is an informational subset of `output`; it is never priced on its own, so reasoning is never charged twice.
- A field the source does not report is 0.

Rules:

- Primary key is `(task_id, trial, config)`. Duplicates are rejected.
- Adapters: `read(path) -> Iterator[EvalRecord | Rejected(reason, raw_ref)]`. They translate only: no pricing, no aggregation.
- Two adapters ship: the Epoch reader (over the committed fixture) and a generic JSONL/CSV reader.
- A shared contract test suite is parametrised over every adapter: valid, unscored, malformed, unknown route, token-identity failure, duplicate key. Adding an adapter means making the suite pass.
- Statistics: per-task pass is the mean over trials. The bootstrap resamples tasks, not trials.
- Determinism: `Decimal` money, stable sorts, seeded bootstrap, no wall-clock time in outputs. `snapshot.json` carries a hash of its inputs (fixture files, price catalogue commit, overrides). Two runs on the same inputs give byte-identical snapshots.

## 5. Pipeline

```
Epoch fixture (committed) ─┐
private eval JSONL/CSV ────┴→ extract → normalise → validate → price → aggregate → snapshot.json → report + static page
```

A separate `fetch` task builds the committed fixture from the logs (§3). The pipeline itself runs offline on committed files.

**Extract.** The Epoch adapter reads the committed fixture; the generic adapter reads private JSONL/CSV. Both produce `EvalRecord`.

**Normalise.** Token semantics follow the **route** that served the run, not the model's vendor. Translate once, at the edge, using an explicit route table:

| Route | Reported input | Reported output | Token identity |
|---|---|---|---|
| `anthropic/` | excludes cache | includes reasoning | total = input + output + cache_write + cache_read |
| `openai/` | includes cache reads (subtract them) | includes reasoning | total = input + output |
| `epoch/` Gemini | excludes cache reads | excludes reasoning (add it) | total = input + output + cache_read + reasoning |
| `epoch/` others (DeepSeek, Qwen) | excludes cache | includes reasoning | total = input + output + cache_write + cache_read |

All four identities hold on every sample of the fixture. A route not in the table is rejected, not guessed: `google/` Gemini, for one, reports input including cache reads.

**Validate.**

- Records satisfy the contract (§4).
- Token identity holds under the route's semantics. Failures go to `quarantine.jsonl` with a reason.
- Unscored samples are quarantined and excluded from both pass rate and cost. The report lists their tokens as spend that bought no result.
- Configs are paired only on the intersection of their task sets.

**Price.** See §6. Configs without a price are flagged unpriced, never dropped silently.

**Aggregate and compare.** Per-config metrics, then every ordered pair (§7).

**CLI.**

- `mise run fetch` rebuilds the fixture from Epoch (network; maintainers only).
- `mise run pipeline -- --input <evals.jsonl|csv> --overrides <yaml> --out <dir> --seed <int>`. Without `--input` it runs the committed Epoch fixture plus the synthetic private eval.

## 6. Prices

- Catalogue: `pydantic/genai-prices` (MIT), pinned at commit `196a8bf8` (2026-12-04), file `prices/new_data/v2/data_slim.json`.
- One price date for every config: the pinned catalogue's current list price, not the price on the run date. The question is "what should we buy now?".
- Where an entry has several dated or time-of-day prices, use the standard (base, off-peak) rate. DeepSeek's weekday peak rate is a caveat in the report.
- An explicit mapping table points each model to its first-party catalogue entry:

| Model | Provider | Catalogue ID | Note |
|---|---|---|---|
| Claude Opus 4.7, Sonnet 4.6 | `anthropic` | `claude-opus-4-7`, `claude-sonnet-4-6` | only via `anthropic`, never `google`, `aws` or `github-copilot` |
| Gemini 3.5 Flash | `google` | `gemini-3.5-flash` | `google` is Gemini's first-party home |
| GPT-5.4, GPT-5 | `openai` | `gpt-5.4`, `gpt-5` | |
| DeepSeek V4 Pro | `deepseek` | `deepseek-v4-pro` | base rate |
| Qwen 3.7 Max | none | none | resellers only; priced by an explicit override at OpenRouter's list price (genai-prices `196a8bf8`) |

- Policy: first-party list prices only. Anything else goes through overrides. Never resolve through a reseller automatically; a reseller price enters only as an explicit, caveated override.
- `RunConfig.provider` is the provider as the eval data names it (`epoch`, `openai`). It selects token semantics (§5); the price comes from the mapping table above, never from it.
- `data/price_overrides.yaml` holds everything that changes a list price. Every entry carries `source` and `effective_date`; the report lists every entry applied.
  - Base decisions per config: a `price` (negotiated rate, or a model with no first-party list; an optional `caveat` is printed with the report's caveats) that prices every canonical token kind the config reports (Qwen reports cache writes), or a deliberate `unpriced`.
  - Configurable adjustments, per config or, with no `match`, for every config: an enterprise `discount` (rate 0.15 pays 85%) on catalogue prices only, since a `price` override is already the rate paid; and an in-region `premium` (rate 0.10 pays 110%) on every resolved price.
- Anthropic cache writes cost 1.25× input; the catalogue already lists them.
- Tiered prices: GPT-5.4 charges more above 272k tokens per request, but Epoch usage is per task. Use the base tier and flag it in the report and limitations.

## 7. Metrics and verdicts

Per config: pass rate, cost per task, cost per success.

Per ordered pair (candidate vs baseline):

- Δpass with a paired bootstrap 95% CI: `random.Random(seed)`, 10,000 resamples over the shared tasks.
- Δcost.
- Cost per extra success = Δcost ÷ Δpass. The rate-free headline.
- Break-even time = cost per extra success ÷ hourly rate: the staff time each extra success must save to pay for itself. Shown only when the gain is real (CI lower bound > 0), in minutes under an hour.

The hourly rate is one assumption, defined in one place: engineering time at $100/h, which `run --hourly-rate` and `browse --hourly-rate` can replace. Every output states it once, in its header or caveats ("Break-even time assumes engineering time at $100/h (an assumption, not a valuation)"), and `snapshot.json` records the rate used. The product shows one role and one rate: it does not value people's work, list roles or rank them by pay. Staff time is the only framing of human fallback: no dollar value on a failure. Fixed infrastructure, hosting, observability and maintenance costs are excluded.

Verdict rules, checked in order; the first match wins:

| # | Verdict | Δcost (candidate − baseline) | Paired CI on Δpass |
|---|---|---|---|
| 1 | Dominates | ≤ 0 | lower bound > 0 |
| 2 | Dominated | ≥ 0 | lower bound ≤ 0 (includes noise-level gains) |
| 3 | Trade-off, judged by break-even time | > 0 | lower bound > 0 |
| 3 | Trade-off, judged by cost saved against pass rate lost | < 0 | upper bound < 0 |
| 4 | Inconclusive | < 0 | crosses 0 |

One golden test per row.

## 8. Outputs

- **CLI report:** per-config table, pair verdicts against a chosen baseline, quarantine counts and reasons, unpriced configs, overrides applied, base-tier and peak-rate caveats.
- **Rich output and `browse` TUI** (added at the user's request after scope lock): `run --format auto|plain|rich`, where plain is the stable text above, and a Textual view that re-picks the baseline from precomputed results.
- **`snapshot.json`:** everything precomputed in Python, covering every config and every ordered pair.
- **GitHub Pages:** a Pareto scatter (cost per task vs pass rate, CI whiskers), a summary table, a verdict callout and the data attribution. Rendering only: no JS maths. The chart is hand-drawn inline SVG; the page loads no third-party script, font or CDN.
- **README.md:** the public product doc. How to run with mise, a `uv run` fallback for readers without mise, and a link to the Pages snapshot once deployed.

## 9. Tests

- extract on the committed fixture
- the fetch allowlist: a fixture record carries no field outside it
- both zip compression methods (zstd and deflate)
- the normaliser for each route, with a token-identity pass and fail case, and an unknown route rejected
- quarantine paths, including a sample with no scorer key
- unpriced flagging
- an override applied, the enterprise discount and the region premium
- one golden test per verdict
- bootstrap deterministic under a fixed seed
- the shared adapter contract suite, over both adapters
- the synthetic private eval end to end, with its synthetic price overrides
- snapshot determinism: two runs give byte-identical output
- cost cross-check: one hand-worked task per provider against the official list-price page, within tolerance

`docs/AGENT-LOG.md` logs decisions, dead ends and real cases where AI output was caught, including the per-route token semantics, which a coding agent is likely to get wrong.

## 10. Build order

| Block | Deliverable |
|---|---|
| Contract | `EvalRecord`, config value object, mapping table, overrides schema, shared adapter contract suite |
| Fetch + Epoch adapter + normaliser | allowlisted fetch to the fixture, reader on the fixture, per-route normaliser, passes the contract suite |
| Private adapter | generic JSONL/CSV adapter, `examples/private_eval.jsonl`, synthetic price overrides, passes the suite |
| Validate | token identity, quarantine, unscored and duplicate handling |
| Price | Decimal pricing, overrides, unpriced flag, enterprise discount, region premium |
| Aggregate + CLI | per-config metrics, report, `mise run pipeline` |
| Checkpoint | both adapters → CLI report end to end, tests green |
| Compare | paired bootstrap, cost per extra success, break-even time, verdicts, golden tests |
| Snapshot + page | `snapshot.json` with input hash, determinism test, static page, Pages deploy |
| Buffer | edge-case tests, README, ATTRIBUTION, agent log |

Cut order if behind: page polish (fall back to table and callout), then the CSV path of the private adapter (keep JSONL), then the region premium and enterprise discount. The private eval and the buffer are never cut.

## 11. Out of scope

- A second public adapter or data source.
- Reading per-sample log members, transcripts or anything outside the allowlist.
- FastAPI or any HTTP server.
- Several roles or rates, a rate input on the page, JS financial maths, JS/Python parity tests. (The CLI's single `--hourly-rate` override was added after scope lock; see §7.)
- numpy or scipy.
- Exact-cent reconciliation, modelling tiered prices per request, or time-of-day pricing.
- Pricing at historical run-date prices.
- Workflow-vs-agent what-ifs, or re-pricing onto newer models.

## 12. Assumptions and limitations

- SWE-bench Verified tasks are not your tasks. Public data demonstrates the method; private evals make it relevant.
- Scores come from Epoch's Inspect harness, not vendor-reported SWE-bench numbers. Reasoning effort differs per config and is part of the config.
- Runs routed through Epoch's own proxy (`epoch/`) are priced at first-party list prices; that is an assumption.
- Task and harness versions drift across runs (§3).
- Recency: the newest openly readable runs are from mid-2026. Newer frontier runs are not anonymously accessible.
- Prices are one dated snapshot of first-party list prices, at the base tier and off-peak rate.
- Epoch's licence grant does not name the log files explicitly; we rely on Epoch publishing the log URLs in its CC BY data and extract only numeric telemetry. If Epoch objects, `data/` is removed and the public view falls back to the CSV's pass rates.
- The verdict covers marginal variable cost only. Silent failures are not modelled.

## 13. Next

- Ask Epoch to open its production logs, so newer frontier runs drop into the same adapter.
- Add a second agentic scenario once a dataset with a clear licence is available.
- Reconcile predicted cost against real gateway bills and track the prediction error.
