# cost-pipeline

Joins task-level eval results with first-party list prices to answer one question: **is the dearer model configuration worth it?**

Work in progress. The spec is [docs/PRD.md](docs/PRD.md).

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
uv run cost-pipeline --help
```

## Licence

Code: MIT, see [LICENSE](LICENSE). Data in `data/` keeps its own licence, credited in `data/ATTRIBUTION.md`.
