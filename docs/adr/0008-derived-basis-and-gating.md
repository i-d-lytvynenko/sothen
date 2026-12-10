# ADR-0008: Claim strength is a derived basis category, not a number

## Status
Accepted

## Context
Wanted uses: only strong evidence may eliminate an option; warn when a decision depends on weak
evidence; show how much a decision rests on weak claims; rank what to re-verify next. Numeric
confidence has no consumer: questions use no weights, and calibrating probabilities is out of
scope.

## Decision
`analysis` derives each claim's basis from its basis entries: `official`, `secondary`, `personal`,
`observed`, `inferred` (as weak as its weakest input), `asserted`. `ledger.toml` lists which
bases may rule out (`can_rule_out`, default official and observed) and which count as weak.
The viewer shows, per question, the evidence by basis and the weakest claims behind options still
in play. The verify-next list ranks weak or stale claims by how many items depend on them.

## Consequences
### Positive
- Nobody types or maintains a strength value; it cannot drift.
- The default lets only `official` and `observed` claims rule out an option.
### Negative
- A strong source misquoted still counts as strong; review remains the safeguard.
### Neutral
- Projects can tighten or loosen gating without code.

## Alternatives Considered
- **Status only**: no way to gate or to see weak support.
- **Stated probability per claim**: unscored, read by eye only.
- **Admiralty grades (reliability A to F, credibility 1 to 6)**: finer than any of the uses
  above needs.
