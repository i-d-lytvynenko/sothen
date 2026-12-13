# ADR-0009: Per-ledger behaviour comes from a declarative `ledger.toml` profile

## Status
Superseded by [ADR-0011](0011-project-parts-are-claims.md)

## Context
Ledgers in different projects differ in a few settings: the ML profile needs `components` on
claims, free-text channel names drift without a vocabulary, and some warnings are expected for
some items.

## Decision
`ledger.toml` selects a built-in profile (`web`, `ml`) and overrides: required fields, `channel`
vocabulary, `recheck` defaults per channel, basis gating sets, and `[[ignore]]` entries
(item + issue code). No user code is loaded.

`[recheck] personal` (the template sets `"1 year"`) makes
`check` warn `no-recheck` on a personal claim without `recheck_by`, with the date
`personal` after the latest `said_on`/`done_on` as the hint. Without the key, personal claims need no
`recheck_by`. The date stays in the claim file, like every other `recheck_by`.

## Consequences
### Positive
- One tool, no per-project copies; expected warnings are data.
### Negative
- Anything a profile cannot express needs a tool change.
### Neutral
- Issue codes become a stable interface.

## Alternatives Considered
- **Python plugin hooks per ledger**: flexible, but runs ledger code during `check` and grows
  into per-project copies again.
- **No configuration**: the ML profile's required `components` would be impossible.
