# Data attribution

Files under `data/` are not covered by the code's MIT licence. Each keeps the licence of its source, listed below. The Epoch fixture is CC BY 4.0, and so is any `snapshot.json` derived from it.

## Epoch AI Benchmarking Hub

`data/epoch/swe_bench_verified.jsonl` is derived from Epoch AI's evaluation data, licensed under [CC BY 4.0](https://epoch.ai/benchmarks/use-this-data#licensing).

> Epoch AI, 'Capabilities & benchmarking'. Published online at epoch.ai. Retrieved from 'https://epoch.ai/benchmarks/use-this-data' [online resource]. Accessed 2026-12-06.

- **Fetched:** 2026-12-06, with `mise run fetch`.
- **Run inventory:** `https://epoch.ai/data/benchmark_data.zip`, member `swe_bench_verified.csv`, sha256 `6480176a5d9b1573676fcacc5df5e8c58f9e5fce34025600a19b3bf60617561c`. Epoch rebuilds this file daily without a version, so the hash pins the copy used. Every fixture run ID appears in its `id` column.
- **Logs:** the eight Inspect `.eval` logs listed in that CSV's `Logs` column. Only each log's `header.json` and `summaries.json` were read; `data/epoch/source.json` records each log's size and the bytes read.
- **Changes:** each sample was reduced to its task ID, trial, score value (`C`, `I` or none), an error flag, its reported token counts, and the run's model, reasoning effort, harness and run ID. Nothing else was kept.

**No raw `.eval` logs or trajectories are stored or redistributed here.** No prompts, transcripts, model outputs, patches, test output, score explanations or metadata were extracted; the fixture holds only per-task numeric metrics and config labels.

## SWE-bench Verified

The task IDs name tasks from SWE-bench Verified, licensed under the [MIT licence](https://github.com/swe-bench/SWE-bench/blob/main/LICENSE). No task content (problem statements, repository code, patches or tests) is included.

## genai-prices

`data/prices/genai_prices_196a8bf8.json` holds model list prices from [pydantic/genai-prices](https://github.com/pydantic/genai-prices) (MIT), commit `196a8bf8`, file `prices/new_data/v2/data_slim.json`, trimmed to the six mapped models. The file's `source` header records the full file's sha256.

The Qwen 3.7 Max `price` override in `data/price_overrides.yaml` copies OpenRouter's `qwen/qwen3.7-max` row from the same genai-prices file and commit (the set dated 2026-10-19). It is a reseller list price, not a first-party one.
