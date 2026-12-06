# Examples

`private_eval.jsonl` is **synthetic**. We made up every row to show the private-eval path end to end. None comes from a real run, model, client or company. The model names are deliberate pseudo names.

It describes a fictional internal setup, scenario `synthetic_internal_tickets`: three pseudo models behind a fictional gateway (`harness: synthetic-gateway`) over 18 made-up tickets.

| Config | Role in the demo |
|---|---|
| `synthetic-model-a@medium` | cheapest, so the default baseline |
| `synthetic-model-b@medium` | dearer and reliably better than a: trade-off |
| `synthetic-model-c@medium` | dearer than a with no reliable gain: dominated |
| `synthetic-model-c@high` | same model at higher effort: dearer and better than a |

We chose the numbers so the private pairs cover every verdict. Against the default baseline, the report shows two trade-offs and one dominated config. Run `run --baseline "anthropic/synthetic-model-c@medium [synthetic-gateway]"` to see b dominate c@medium and a come out inconclusive.

`provider` is `anthropic` on every row. It only sets the token semantics for the normaliser (Anthropic-shaped counts: input excludes cache, output includes reasoning). It does not claim these are Anthropic models or price them. Each pseudo model has its own made-up `price` entry in `data/price_overrides.yaml`, with a `source` starting `synthetic:`.

What the file shows:

- 86 rows: 85 become records, including a second trial for tickets 01 to 03 under every config and one unscored row (`passed: null`).
- One row (line 43) where the reported `total` does not add up. The adapter rejects it for token identity.

`src/breakeven_mvp/ingest/private.py` documents the columns.
