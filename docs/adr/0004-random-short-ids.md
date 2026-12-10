# ADR-0004: Random short IDs with a type prefix

## Status
Accepted

## Context
Sequential IDs (`CLM-041`) collide when two people add items on separate branches. Git is
optional, so IDs cannot come from commits.

## Decision
IDs are a type prefix plus 5 random characters from a lowercase alphabet without look-alikes:
`src-xxxxx`, `clm-xxxxx`, `q-xxxxx` (about 33 million values per type). The file name is the ID; there is
no `id` field to drift from it. `check` errors on duplicates.

## Consequences
### Positive
- Branches never collide; scripts mint IDs with `ledger id` without coordination.
### Negative
- Less memorable than `CLM-040`; order of creation is not visible in the ID.
### Neutral
- Titles are shown next to IDs everywhere.

## Alternatives Considered
- **Sequential**: most readable; collides on branches.
- **Sequential plus a `renumber` command after merges**: rewrites references in authored files,
  which ADR-0003 rules out.
- **Configurable per ledger**: two schemes to support for a readability gain in solo ledgers.
