# ADR-0005: A claim's source is inline or a source item; the quote stays on the claim

## Status
Accepted

## Context
Web research produces many claims, each quoting a page; registering every page as an item first
makes that tedious. Other sources need shared metadata, such as local copies, checksums and
analysis scripts. ML observations (runs, datasets) are cited by many claims.

## Decision
A basis entry is either inline (`url`, `publisher`, `source_type`, `channel`, `quote`,
`accessed` and so on) or `source: src-xxxxx` plus `quote`/`locator`. Both load into the same model. The
quote and locator always stay on the claim, because they are per claim. `check` suggests a
source item when the same URL appears inline in several claims (info, not a warning).

## Consequences
### Positive
- Web research costs one entry per claim; no registration step.
- Datasets, runs and scripts get one item with `local_copy`/`sha256`, cited many times.
### Negative
- Two input forms to validate and document.
### Neutral
- `channel` comes from the ledger's vocabulary in `ledger.toml`; unknown values warn.

## Alternatives Considered
- **Inline only**: simplest; no place for shared metadata, checksums or
  runs cited many times.
- **Source items always**: one extra file per page during web research.
- **URL inline, registry built automatically**: hides where publisher data lives and still
  needs a file for local copies.
