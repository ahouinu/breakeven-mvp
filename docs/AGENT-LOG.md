# Agent log

Decisions, dead ends and caught AI mistakes, newest first. Work tracking lives elsewhere; this file is the public trail.

## 2026-12-06

### Recorded: how the day ran

One steering session held the plan, reviewed every branch and merged only on the owner's word. Each build block ran in its own session and git worktree, briefed with the files, the rules and what done looks like, and reported back for review. Public wording went through a second model, Neon (Antigravity's `agy` CLI), for a plain-English pass; its diffs were checked so no fact changed. The internal tracker stayed out of the repo; this file is the public trail.

### Recorded: v0.1.0, and the project closes

The last commit on `main` is tagged `v0.1.0`. The project was timeboxed to a day and no further changes are planned; the README says so. Dropped rather than squeezed in: narrowing the `--format rich` table for 80-column terminals, and reading inputs from stdin. Both are listed as limitations.

### Decision: README for a finished project

- Four badges only: CI, code licence (MIT), data licence (CC BY 4.0) and Python 3.14. More would be noise.
- The live page is linked at the top, with a note that the project is timeboxed and finished.
- Screenshots of the page, the CLI report and the `browse` TUI, captured by the owner. The TUI is an SVG from Textual's own export, so it stays sharp. The three images were checked for paths or personal details before commit.
- The `pages` job left `ci.yml`, since the page is published from the `gh-pages` branch. The README and PRD say only that, without guessing why the Actions deploy failed.
- `mise run browse` and `mise run preview` replace the raw `uv run` and `python -m http.server` lines.
- `uv.toml` holds only a commented `[[index]]` example, so uv keeps using PyPI until a reader behind a corporate proxy points it at an internal package index. `pyproject.toml` has no `[tool.uv]` table for it to override.

### Dead end: Pages deploy through GitHub Actions

The `pages` job built and uploaded the site, then GitHub failed the deployment twice with only "Deployment failed, try again later". The API gave no more detail, and the Pages settings were correct. The cause was not investigated further.

- **Chosen:** Pages in branch mode, from an orphan `gh-pages` branch that holds only the built site (`index.html`, `snapshot.json`, `ATTRIBUTION.md`, `.nojekyll`). It built first time.
- **Cost:** updating the page is a manual rebuild and push. Acceptable, since the project is timeboxed and not expected to change.

### Caught: pre-commit cannot delete a branch in a SHA-256 repository

`git push origin --delete` ran the pre-push hook, and pre-commit failed on `git diff <sha>..0000…`: it builds the null id at SHA-256 length, which git then rejects as a revision range. Merged remote branches were deleted through the GitHub API instead. Pushes of new commits are unaffected.

### Decision: main is protected; Pages publishes only on purpose

- The Pages job was first limited to manual runs on `main`, so merging the initial PR could not publish a page that was still being redesigned.
- The owner added a `protect-main` ruleset. A required `verify` check (tied to GitHub Actions) was added so a PR cannot merge before the gate passes. Its "Restrict updates" rule had an empty bypass list, which blocked every PR merge, including the owner's; it was removed. The rest stands: PR required, linear history, no force-push or deletion. Merges are squash merges from then on.

### Caught: CI colour split words that the tests looked for

The first CI run on the public repo failed although every local run passed. GitHub Actions sets variables that make Typer and Rich emit styled output, so ANSI codes split `--concurrency` in the help text, and an 80-column default cut the verdict column from a Rich table. The tests now strip ANSI codes and pin `COLUMNS` for the Rich case, and pass with and without `GITHUB_ACTIONS` and `FORCE_COLOR`. The narrow Rich table remains a known limitation.

### Decision: SHA-256 history, delivered as a pull request

The new GitHub repository uses SHA-256 objects, and the local history was SHA-1, so the first fetch failed with mismatched algorithms. The history was converted with `git fast-export | git fast-import` into a SHA-256 repository: same commits, messages, dates and tree content (the archive diff was empty), and it still starts at the first commit of the day. The remote already had an initial LICENSE commit, so the work was merged onto it on a branch and delivered as a pull request rather than force-pushed over `main`. The package was renamed `breakeven_mvp` to match the repository.

### Caught: a CLI flag swallowed by the prompt

The first Neon run passed `-p "<prompt>"` with a space, and the CLI read the following `--mode` flag as part of the prompt, so the run ignored its instructions. The fix is the `-p="<prompt>"` form.

### Decision: the README explains why this sits outside the eval

The README now leads with why the pipeline is separate: evals measure quality, and this prices results that already exist, so it stays cheap (no model calls), fast (about 10 seconds for the public sample), deterministic, and independent of the harness. Its use cases are the ways it runs: locally, by an agent, in a Unix pipe and in a nightly batch job. "CI" in the README now means confidence interval only, defined on first use; continuous integration is named as GitHub Actions or a nightly batch job.

### Decision: plainer page, short names, stepped Pareto front

A second pass on the page, aimed at saying less and showing the front clearly:

- Neutral greys on white, with a matching dark mode through `light-dark()`. One blue accent marks the Pareto front only; the selected pair is ringed in ink (dashed for the baseline). The oxford-blue band and magenta are gone.
- The headline is the verdict alone ("Reliably better, at a higher cost."); the pickers above it name the pair. Four figures with short labels. The hourly rate appears once, in the break-even label.
- Short names come from a lookup keyed by model id in the page, with effort appended when it is not the default or when one model has several efforts in a scenario. Unknown ids fall back to the id without its date suffix. A `short` field in the snapshot was not needed: the names are display only.
- The front is a step line (with a budget between two front points, the cheaper one is the best you can buy), and the region it dominates is shaded. Front points are solid, dominated points hollow, whiskers faint. Cost uses a log axis when the dearest config costs more than four times the cheapest.
- Labels are placed greedily: the selected pair first, then the front, then the rest, trying spots around each point and avoiding other points, labels and the pair arrow. A label with no free spot shows on hover or keyboard focus. Points are focusable buttons with a full description.
- Takeaways shrink to the front's members and a dominated count. The table drops the tasks, range and price columns; the range sits beside the pass rate and an override price is marked beside the cost.
- A second pass fixed accessibility gaps. The chart was `role="img"`, which hides the focusable points inside it from screen readers; it is now a group. Table rows select through a real button, not a click on the row. The faint grey for hollow points rose to at least 3.2:1 against both the page and the shaded region.
- Also in that pass: label halos take the shade colour inside the dominated region, axis labels and the pair arrow count as obstacles for labels, the legend explains the candidate and baseline rings, the pickers size to the selected name, and hovering a row highlights its point (and the reverse). A dash in the last two figures carries the snapshot's note as its tooltip.
- The unpriced lane does not appear in the current data, so it was checked on a scratch copy of the snapshot with one config's price removed. All 68 ordered pairs in both scenarios resolve through the pickers.
- The table's "dominated" verdict is the pipeline's paired verdict against the baseline, not the chart's point-estimate front, so a front point (Gemini 3.5 Flash high) can read "dominated" against DeepSeek V4 Pro max. Left as is: both are stated by their own source.

### Decision: page redesign, SVG chart instead of Chart.js

The page now follows a research mock-up: a dark hero band with the selected pair's verdict and three figures, baseline and candidate pickers, a hand-drawn SVG Pareto scatter, generated takeaways, and a configurations table. It stays display-only:

- The pickers look up the matching entry in `pairs` and show its `display` strings. Every ordered pair in both scenarios resolves (54 of 54, checked in the browser).
- The mock-up drew whiskers from a Wilson interval computed in JS. Instead each config now carries `ci_low`/`ci_high`, a seeded bootstrap over its tasks computed in Python (snapshot schema 3). These are unpaired and serve the plot only; comparisons still use the paired CI.
- Pareto-front membership is a plain comparison of the plotted numbers: layout, not statistics.
- One break-even figure at the snapshot's single assumed rate, stated once. The mock-up's $60/$100/$150 bands are gone.
- Dropped: the mock-up's "in-region +10%" toggle. It would need cost maths in JS or precomputed variants in the snapshot, and the PRD lists neither.
- Chart.js and `site/vendor/` are removed; the SVG replaces them. The mock-up's Red Hat fonts were not self-hosted; the page uses the system font stack, so it loads nothing from Google Fonts or any CDN.
- A scenario switcher shows the synthetic private eval; SWE-bench Verified is the default.

### Decision: price Qwen 3.7 Max at a reseller list price, by explicit override

Qwen 3.7 Max was the one unpriced Epoch config. At genai-prices `196a8bf8` there is no first-party (Alibaba) entry for it, only resellers: Novita, QuickSilver Pro, OpenRouter and Together.

- **Chosen:** a `price` override in `data/price_overrides.yaml` at OpenRouter's `qwen/qwen3.7-max` list price. The mapping table keeps `None` for the model, so the first-party policy still holds and the reseller price is visible as an override, not hidden in the catalogue.
- **Which dated price:** OpenRouter lists an undated set and one from 2026-10-19. The catalogue rule picks the latest set starting on or before the pin (2026-12-04), so the override takes the 2026-10-19 set: input 1.475, cache read 0.295, cache write 1.84375, output 4.425 $/MTok. OpenRouter is the most widely used of the rows that price all four token kinds Qwen reports. QuickSilver Pro still lists OpenRouter's earlier, lower set, Novita lists no cache-write price, and Together charges twice as much.
- **Rejected:** $0 local inference, since Max-tier Qwen is served by API, not open weights; and dropping the config, which would lose a near-DeepSeek pass rate from the comparison.
- **Made visible:** `price` overrides take an optional `caveat`, which the report and snapshot print with the other caveats. Qwen's says it is a reseller price. The fixed caveats now say first-party applies to catalogue prices.
- **Effect:** Qwen costs $0.5156 per task at 77.3% pass. Against the DeepSeek V4 Pro baseline it is dominated: -0.2pp, CI [-2.9pp, +2.5pp], for +$0.31 per task.

### Decision: a clearly synthetic private eval

The private eval used a real model name behind a fictional gateway, with one config at two efforts. A real name next to made-up scores and a made-up price could be read as a claim about that model.

- Pseudo names only: `synthetic-model-a`, `-b`, `-c` behind `synthetic-gateway`, scenario `synthetic_internal_tickets`. No real model name appears in the private eval or its prices.
- `provider` stays `anthropic`, a known route, because it selects the normaliser's token semantics. `examples/README.md` says so.
- Four configs over 18 tickets, with repeated trials on three, chosen so the private pairs cover every verdict: two trade-offs and one dominated against the default baseline, and with c@medium as the baseline, a dominates and an inconclusive.
- One made-up `price` per pseudo model, each stating all four token prices with a `synthetic:` source.
- One unscored row and one token-identity failure stay, so the quarantine demo still works.

### Decision: one assumed hourly rate instead of three role bands

Break-even time had been shown at three hourly rates, each tied to a role. Listing roles side by side with rates reads as a statement about what different people's time is worth, which the product does not set out to make. The figure only needs a scale to turn dollars into time.

- One constant in `analysis/compare.py`: engineering time at $100/h (`RATE_ROLE`, `DEFAULT_HOURLY_RATE`). `run` and `browse` take `--hourly-rate` to replace it.
- Each pair has one break-even time, under the existing display rules (real gain only, minutes under an hour).
- Every output states the assumption once, in its header: "Break-even time assumes engineering time at $100/h (an assumption, not a valuation)." Column headers carry no rate.
- `snapshot.json` records the rate used under `hourly_rate` and drops `bands`; its schema version is now 2.
- The PRD had ruled out a rate input. A single CLI override keeps the figure honest when a reader's own assumption differs; the page still takes no input.

### Decision: snapshot.json and the static page

- **The page does no maths.** Python writes display strings into `snapshot.json` next to the exact values: percentages, rounded dollars, CI text, break-even as minutes under an hour. The scatter's y values are already percentages. The JS only places strings and points.
- **Two display rules live in the snapshot.** Cost per extra success shows only when the pair's CI lower bound is above 0. Break-even time is derived from it, so it hides under the same rule. Under an hour it reads in whole minutes, and below a minute as `<1 min`.
- **Exact values survive.** `Decimal` is a string, a `Fraction` is `{"exact", "float"}`. Pydantic's `model_dump` turns a `Fraction` into a bare string first, so the snapshot reads model fields directly.
- **The input hash covers content, not paths.** It is one sha256 over each input file's sha256 and the catalogue commit. Paths are recorded repo-relative but left out of the hash, so the same bytes in another folder give the same hash.
- **Headline pair:** in SWE-bench Verified, the best pass rate against the default baseline (the cheapest config). On the fixture that is Opus 4.7 against DeepSeek V4 Pro, a trade-off.
- **No error bars on the scatter.** Only pairs carry a bootstrap CI; per-config CIs were never computed, and the page says so.
- **The deployed snapshot is built in CI, not committed.** The Pages job runs `mise run site`, so the published numbers always come from the committed inputs. `site/snapshot.json` and its copied `ATTRIBUTION.md` are gitignored.
- **Chart.js 4.6.1 is vendored.** 4.6.2 was under two weeks old, so the previous release was taken from the npm tarball, its integrity checked against the registry and its hashes recorded in `site/vendor/README.md`.

### Decision: plain, rich and a browse TUI

- **Plain stays the contract.** `run --format plain` is the report agents, pipes and the determinism tests read. `rich` renders the same `PipelineResult` as Rich tables and computes nothing. `auto`, the default, picks rich only when stdout is a TTY and none of `NO_COLOR`, `TERM=dumb` or `CI` is set. Status lines go to stderr, so stdout holds only the report.
- **Two display rules, in both renderers.** Cost per extra success shows only when the pair's CI lower bound is above 0. Break-even time divides that cost, so it follows the same rule; the request named only the first, and showing break-even beside a hidden cost would contradict it. Break-even under an hour shows as minutes.
- **`browse` filters, it does not recompute.** The result already holds every ordered pair, so picking a new baseline in the Textual view only filters `result.pairs`.

### Caught: labels eaten as Rich markup

The first rich render dropped `[swe_bench_verified]` from every label: Rich read the harness suffix as a markup tag. Every cell and title now goes in as `Text`, and a test checks a full label survives.

### Decision: an async fetch over httpx2

- **httpx2 lives in a `fetch` dependency group**, which `dev` includes so the tests and type check see it. The core dependencies stay offline-only, and `mise run fetch` runs with `--group fetch`.
- **The bytes are fetched first, then parsed in memory.** `zipfile` is synchronous, so the fetch reads the log's tail with a suffix range, then lets `zipfile` parse an in-memory sparse file. When `zipfile` asks for bytes that are not there yet (the central directory), the read raises a signal carrying the exact range, which is fetched before parsing again. Each needed member then costs two ranges: its 30-byte local header, then its name, extra field and data. No zip records are parsed by hand except the two length fields in the local header.
- **Fewer bytes per run.** The old blocking reader read through a 1 MB buffer; the new one reads only the ranges it needs, about 0.8 to 0.9 MB per run instead of 1.1 MB. `fetched_bytes` in `source.json` changed for that reason; the fixture did not.
- **Retries are hand-rolled.** The loop is about 25 lines and needs a fake sleep in tests, so a library would add a dependency without making it shorter. The policy: 5 attempts, full-jitter exponential backoff from 0.5 s, each wait capped at 30 s. Connect, read and protocol errors, timeouts, 429 and 5xx are retried, and `Retry-After` replaces the backoff (up to the same 30 s cap). Any other 4xx fails at once with the run ID and URL. Jitter uses its own seeded `Random` and only changes how long a retry waits, never which bytes arrive.
- **One concurrency cap.** One `AsyncClient` (10 s to connect, 60 s otherwise) has as many connections as `--concurrency` allows (default 4), and a semaphore of the same size wraps every request. Runs are fetched together, and results are collected in `RUN_IDS` order, so the output does not depend on which run finishes first. A test checks the fixture rows are the same at concurrency 1, 3 and 8.
- **Checked against the network.** A full re-fetch took 5 s, and `swe_bench_verified.jsonl` came out byte-identical to the committed one.

### Decision: validate, aggregate and the CLI report

- **Duplicates are checked again across inputs.** Each adapter only sees its own file, so validate runs `reject_duplicates` over the chained stream too. Every rejection and every unscored record lands in `quarantine.jsonl` in input order, with sorted keys and no timestamps. An unscored entry keeps its record, so its tokens can be priced as spend that bought no result.
- **Task keys carry the scenario.** Outcomes are keyed `scenario/task_id`, so the Epoch configs and the private-eval configs never pair by accident. `compare_all` skips pairs with no shared tasks.
- **Cost per success is cost per task divided by pass rate**, both means over tasks, so it stays consistent with the per-task statistics when trials repeat.
- **Default baseline: per scenario, the cheapest priced config by cost per task.** The question is whether the dearer config is worth it, so each candidate is judged against the cheapest one. On the fixture that is DeepSeek V4 Pro; in the private eval it is the gateway at medium effort. `--baseline <label>` replaces the default for that label's scenario only.
- **The mise task calls the `run` subcommand.** `mise run pipeline -- <args>` appends args to `uv run breakeven-mvp run`, which keeps the typer app's `version` subcommand.
- **Bootstrap cost.** 10,000 resamples over all 44 priced pairs make the default run take about 8 s. Tests pass a hidden `--resamples 200`; the product keeps 10,000.

### Decision: prices and comparison

- **The standard rate is not the latest entry.** DeepSeek's catalogue list mixes dated price sets with time-of-day peak sets, so taking the last entry would have chosen the 2× peak rate. The loader keeps dated sets only, takes the latest in force at the pin and refuses unknown constraint kinds.
- **No floats in money.** The catalogue is parsed with `Decimal` for every number. Δpass stays an exact `Fraction`, so cost per extra success is exact: through a float, a Δpass of 1/3 gave $2.999… instead of $3. Only the bootstrap means are floats, summed with `math.fsum` in a fixed order.
- **Override specificity is a score.** A config-level match scores 1, plus 1 each for naming effort or harness; a global match scores 0. A tie raises an error rather than one entry winning silently.
- **Break-even hours are undefined when the candidate is cheaper.** Cost per extra success is then negative and kept as a saving, but a negative number of staff hours means nothing.
- **Pair seeds are pinned.** Each pair's seed comes from SHA-256 over the base seed and both labels, and a test hard-codes one value. A test that only compared two calls in one process could not catch a derivation that changes between runs.

### Caught: a gate piped into `tail`

`mise run verify | tail` returns `tail`'s exit code, so a failing verify did not stop the commit chained after it. Nothing broken landed, because the failing file was not staged. Chains that gate on verify now use `set -o pipefail`.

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

### Decision: Epoch fetch, fixture and normaliser

- **One allowlist, enforced twice.** `EpochRow` (pydantic, `extra="forbid"`) is the fixture row. The fetch validates each row against it before writing, and the adapter validates each line against it on read, so a field outside it can neither be written nor read. Usage keeps Inspect's own key names. A count the log does not report is left out of the row, not written as 0, so absence stays visible; the normaliser reads it as 0.
- **Fixture shape.** One JSONL file of self-describing rows, sorted by config and task, canonical JSON encoding: 3,872 rows, 1.2 MB. A format grouped by run would be about 40% smaller but harder to read and to quarantine by line.
- **Dedup at fetch time.** "Keep the newest run of a config" needs per-sample timestamps, which are not allowlisted, so it runs in the fetch. With harness in the config key it does not fire on the current eight runs.
- **Routes.** The adapter splits the model string into provider (the route prefix) and model. `normalise(provider, model, ReportedTokens)` applies the route table: under `epoch/`, a `gemini-` model uses Gemini semantics and everything else the Anthropic shape. An unknown provider raises `NormaliseError`, and so does an identity failure. The adapter builds the `Rejected`, because only it knows the row's reference. A model string with no prefix is rejected by the adapter as an unknown route. The interface was fixed by the steering session so the private adapter can share it, and the normaliser was committed on its own first.
- **One identity check.** Each route translates raw counts into `Tokens`, then the reported total must equal `billed_total`. This equals the PRD's per-route identities wherever cache writes are absent. Where they are present on a route that should not have them (`openai/`), the row is rejected instead of passed.
- **Identity failures beyond the total.** Cache reads larger than an `openai/` input (negative uncached input) and reasoning above output are token-identity rejections, not malformed rows: the counts parse, but the semantics do not fit.
- **The error flag stays in the fixture only.** `EvalRecord` has no field for it, so the adapter checks it and drops it. Unscored samples are recognised by their missing score, not by the flag.
- `source_ref` is `file:line run <id>`, not the run ID alone: two duplicate rows from one run would otherwise share a reference.

### Caught: route semantics that overlap

A first test asserted that no fixture row satisfies another route's identity. It failed: every Sonnet 4.6 row also fits Gemini semantics, because Sonnet reports no reasoning count, and three GPT-5.4 rows with no cache reads fit the Anthropic shape. An identity check only tells routes apart when the count that differs between them is non-zero. The test now asserts the property that matters for cost: wherever another route's identity holds, it yields the same canonical tokens.

### Recorded: four deflate logs, not two

The research found two deflate (method 8) logs among the original seven runs. Both added GPT-5 runs are deflate as well, so the fixture has four zstd logs and four deflate logs. The fetch reads about 1.1 MB per run either way, including from the 7.3 GB GPT-5 (high) log.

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
