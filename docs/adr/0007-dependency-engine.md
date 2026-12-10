# ADR-0007: One dependency engine with semantic fingerprints

## Status
Accepted

## Context
Items can stop holding for several reasons: time (`recheck_by`), a cited item changed or was
refuted, and later a component's breaking version bump or a changed verify script. Direct
dependents should be flagged, and deeper ones shown without blocking.

## Decision
- Each item yields dependencies of kinds `Expiry`, `Cites`, and later `Component` and `Script`.
  Each kind has one evaluator returning ok, stale, suspect, invalid or unpinned, with a reason.
- A fingerprint is sha256 (first 16 hex digits) over canonical JSON of the item's meaning
  fields. Formatting, key order, `title` and `recheck_by` do not affect it.
- `check` raises the item's own flags. The downstream closure of flagged items is computed in
  `graph` and shown as "possibly affected" in `show` and the viewer only.

## Consequences
### Positive
- ML adds two dependency kinds and no new mechanism.
- Fingerprints survive reformatting, so hand edits that change nothing change nothing.
### Negative
- The meaning-field list per type must be right; it is one constant per type, covered by tests.
### Neutral
- `unpinned` (a citation never cleared) is a warning, since new citations start that way.

## Alternatives Considered
- **Stamps over raw field strings**: sensitive to how values are written.
- **Change detection from git history**: git is optional.
- **Transitive suspect flags**: one edit would flag every item downstream, each needing a clear.
