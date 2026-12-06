# Agent log

Decisions, dead ends and caught AI mistakes, newest first. Work tracking lives elsewhere; this file is the public trail.

## 2026-12-06

### Decision: the private eval format

- One flat row per trial, the same columns in JSONL and CSV: task, trial, scenario, provider, model, effort, harness, `passed`, and the provider's own token counts (`input`, `output`, `cache_read`, `cache_write`, `reasoning`, `total`). Flat columns keep CSV a plain mirror of JSONL rather than a second format.
- Rows carry tokens as the provider reported them, not canonical ones. The adapter normalises them once through the shared per-route normaliser, using `provider` as the route. So a private eval gets the same token-identity check as the Epoch fixture, and a route the table does not know is rejected, not guessed.
- JSONL types are strict: a count written as `"10"` or a result written as `"true"` is malformed. CSV has no types, so its cells are parsed, and `passed` accepts only `true`, `false` or empty.
- A missing result is never silently unscored. In JSONL, `passed` must be present (`null` means unscored). In CSV, an empty `passed` cell is the only way to write null.
- Every rejection points at `file:line` using the file name only, so the same inputs give the same refs on any machine. CSV line numbers count the header.
- The CSV reader is a separate function of about 30 lines, because it is first in the PRD's cut order.
- `examples/private_eval.jsonl` is synthetic: Sonnet 4.6 behind a fictional internal gateway at `medium` (baseline) and `high` (candidate) effort over 12 made-up tickets, with repeated trials, one unscored row and one row whose total does not add up. Its negotiated price in `data/price_overrides.yaml` is fictional and says so in `source`.

### Caught: a normaliser draft that ignored the pinned interface

The private adapter was built in parallel with the normaliser, against a pinned interface: `normalise(provider, model, ReportedTokens)`, raising one `NormaliseError` that carries its reject reason. The first normaliser commit drifted from the pin. It took a `"provider/model"` string and a loosely keyed usage dict, and split the failures across two error classes. The private adapter briefly coded against that draft. The normaliser was then rewritten to the pin and the adapter ported back, so each adapter now catches one error and copies its reason into `Rejected`. Lesson: when two sessions share a seam, check the landed code against the pin before building on it.

### Decision: contract shapes

- `RunConfig.provider` is the provider as the eval data names it (`epoch`, `openai`). It selects token semantics; the price lookup goes through the model mapping table to genai-prices, never through `provider`.
- Prices can be adjusted by configuration: an enterprise `discount` on catalogue prices and an in-region `premium` on every price. Each is a rate that can target one config or, with no `match`, every config. A discount skips negotiated `price` overrides, which are already the rate paid. Added at the user's direction; the PRD had only the region premium.
- One canonical identity covers every route: `billed_total = input_uncached + cache_read + cache_write + output`. Each route-specific identity in the PRD reduces to it after normalising. Adapters reject a row whose reported total differs.
- Unscored rows become records with `passed = None`. Quarantining them is the validate stage's job, not the adapter's.
- Overrides come in four kinds: `price`, `unpriced`, `discount` and `premium`. A price entry must state all four token kinds, so a missing cache-write price fails at load time. Money must be a quoted string: a bare YAML float is refused before it can reach `Decimal`.
- The shared adapter suite runs over a small reference adapter used only in tests, so the suite is proven before the real adapters exist. Removing duplicate rejection from the reference adapter turns the suite red.

### Decision: split the work tracker from the agent log

`TASK.md` started as both work tracker and public trail. A tracker churns and would bury the trail, so `TASK.md` became an internal, untracked tracker and the trail moved here. The SWE-bench MIT licence now links its source.

### Decision: PRD sealed after Epoch data research

Three research subagents checked the PRD against Epoch's live data: access and licence, the `.eval` format, and the run inventory with prices. Decisions taken from their findings:

- **Licence boundary:** extract numeric telemetry only, through an allowlist, and never commit `.eval` archives. Epoch's CC BY 4.0 grant covers its evaluation data but does not name the log files; the log URLs come from Epoch's own CC BY CSV. Recorded as a limitation with a fallback.
- **Fixture:** add GPT-5 high and medium, drop GLM-5.2. The original seven gave no real Dominates verdict and no same-model effort pair.
- **Prices:** one date for all configs (the pinned catalogue), base and off-peak rates. At run-date prices DeepSeek would cost about half.
- **Unscored samples:** quarantined and excluded from both pass rate and cost.

### Dead end: the benchmark CSV alone

The hope was to avoid the logs by using `swe_bench_verified.csv`. It has one row per run (pass rate, stderr, log URL): no tokens and no per-task results, so no cost and no paired comparison. The earlier per-task sample had been built from the logs, which made the CSV look sufficient.

### Caught: PRD claims the research corrected

- Token semantics follow the route that served the run, not the vendor. DeepSeek and Qwen run through Epoch's proxy and report Anthropic-style tokens. Gemini via `google/` reports input differently from Gemini via `epoch/`.
- Unscored samples have no scorer key at all, and one header's unscored count is wrong.
- Two runs use deflate, not zstd.
- Effort lives in the run config, not the model name.
- Stripping `input`, `target` and `metadata` is not enough: score details carry patches, test output and explanations. Hence an allowlist.
- "Never resolve through `google`" would have left Gemini unpriced. The rule is per model family.
- The Sonnet 4.6 long-context tier no longer exists at current prices.

### Decision: one PRD, draft retired

`docs/PRD.md` consolidates the working draft and the earlier scope-locked spec into one public document. Where they disagreed, the draft won:

- `mise` runs tasks instead of `make`.
- `ty` type-checks instead of `mypy --strict`.
- Storage is plain JSON files, not a database.
- One agent log instead of a separate AI log.

Fixed choices recorded in the PRD: Python 3.14, genai-prices pinned at `196a8bf8`, Epoch `epoch` maps to `trial = epoch - 1`, MIT for code with `data/` under its own notice.
