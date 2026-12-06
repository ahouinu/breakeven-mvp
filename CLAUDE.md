# cost-pipeline

Joins task-level eval results with first-party list prices to answer one question: is the dearer model configuration worth it?

## Workflow

- `docs/PRD.md` is the scope-locked spec. Read it before building a stage; anything it does not list is out of scope.
- `mise` runs every task (`mise tasks` lists them). `mise run verify` is the gate, and CI runs the same command.
- Log decisions, dead ends and caught AI mistakes in `docs/AGENT-LOG.md`, the public agent trail. Track work in `TASK.md` (untracked, internal).
- Subagents work in their own git worktree.

## Rules the code must keep

- `EvalRecord` is the single data contract. Adapters only translate source data into it. Pricing, validation and aggregation happen in later stages.
- Money is `Decimal`.
- Outputs are deterministic: stable sorts, seeded RNG, no wall-clock time. Two runs on the same inputs produce byte-identical `snapshot.json`.
- Statistics use the stdlib.

## Public repo

Everything committed is public. `.internal/` is gitignored private reference: use it for context, and write committed files in your own words.
Committed eval data holds IDs, scores and token counts only, credited in `data/ATTRIBUTION.md`.
