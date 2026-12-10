# ADR-0002: One YAML file per item, read with strict types

## Status
Accepted

## Context
Agents write items in bulk from scripts; in ML projects people will also write them by hand.
Claims should be one sentence. YAML's known traps are in unquoted plain values: `a: b` inside
text fails to parse, `no` becomes `False`, `1.90` becomes `1.9`, and ` #` starts a comment that
silently drops the rest.

## Decision
Each item is `<type dir>/<id>.yml`. Prose goes in optional block-scalar fields (`reasoning` on
claims, `scope` and `notes` on questions). Fields are validated with strict pydantic types, so a
string field holding a number or boolean is an error with a "quote it" hint, not a silent
conversion. `new` writes templates with text fields quoted.

## Consequences
### Positive
- Same format agents already generate; YAML's shape discourages essays.
- Silent type conversions become errors.
### Negative
- ` #` truncation in an unquoted value stays silent; mitigated by quoted templates and short
  statements.
### Neutral
- One file per item keeps merges local.

## Alternatives Considered
- **Markdown with YAML front matter**: prose without quoting rules, but invites long bodies.
- **TOML**: no comfortable long-text form; nested evidence lists are verbose.
- **SQLite**: no diffs or merges in git, no hand editing.
