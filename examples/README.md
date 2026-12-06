# Examples

`private_eval.jsonl` is **synthetic**. Every row was made up to show the private-eval path end to end; none comes from a real run, client or company.

It describes a fictional internal setup: Claude Sonnet 4.6 served through an internal gateway (`harness: internal-gateway`), run at two efforts, `medium` (baseline) and `high` (candidate), over 12 made-up tickets. The negotiated price in `data/price_overrides.yaml` is fictional too.

What the file shows:

- 30 rows that become records, including repeated trials for three tickets and one unscored row (`passed: null`).
- One row whose reported `total` does not add up, which the adapter rejects for token identity.

The columns are documented in `src/cost_pipeline/ingest/private.py`.
