# Examples

`private_eval.jsonl` is **synthetic**. Every row was made up to show the private-eval path end to end. None comes from a real run, model, client or company, and the model names are pseudo names on purpose.

It describes a fictional internal setup, scenario `synthetic_internal_tickets`: three pseudo models behind a fictional gateway (`harness: synthetic-gateway`), over 18 made-up tickets.

| Config | Role in the demo |
|---|---|
| `synthetic-model-a@medium` | cheapest, so the default baseline |
| `synthetic-model-b@medium` | dearer and reliably better than a: a trade-off |
| `synthetic-model-c@medium` | dearer than a with no reliable gain: dominated |
| `synthetic-model-c@high` | the same model at a higher effort: dearer and better than a |

The numbers were chosen so that the private pairs cover every verdict. Against the default baseline the report shows two trade-offs and one dominated config. Run `run --baseline "anthropic/synthetic-model-c@medium [synthetic-gateway]"` to see b dominate c@medium and a come out inconclusive.

`provider` is `anthropic` on every row. It only selects the token semantics the normaliser applies (Anthropic-shaped counts: input excludes cache, output includes reasoning). It does not claim these are Anthropic models, and it does not price them. Each pseudo model has its own made-up `price` entry in `data/price_overrides.yaml`, with a `source` that starts `synthetic:`.

What the file shows:

- 86 rows: 85 become records, including a second trial for tickets 01 to 03 under every config and one unscored row (`passed: null`).
- One row (line 43) whose reported `total` does not add up, which the adapter rejects for token identity.

The columns are documented in `src/breakeven_mvp/ingest/private.py`.
