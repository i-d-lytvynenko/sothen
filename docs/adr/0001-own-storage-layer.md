# ADR-0001: Own storage layer

## Status
Accepted

## Context
The ledger needs typed items, links that notice when their target's meaning changed, review
stamps, validation, and later dependencies on code components and scripts. Requirements
management tools, which link requirements to each other and track reviews, cover part of this.
But they store link and review stamps inside the
item files and re-save those files in their own style, ship without type information, and link
only items to items.

## Decision
Write our own layer: load and save, IDs, links with fingerprints, review stamps and validation.
A link fingerprint is about 50 lines of `yaml` and `hashlib`.

## Consequences
### Positive
- No workarounds or wrappers; basedpyright-clean code.
- The schema is free for typed sources, several dependency kinds and per-project profiles.
### Negative
- We own ID allocation, links, review, validation and the viewer.
- No published traceability reports (HTML or LaTeX) unless they are built later.
### Neutral
- For the first version only: abandon the layer if the parts an existing requirements tool
  already provides (load and save, IDs, links with fingerprints, review stamps) need more than
  about 800 lines, or if a feature of such a tool turns out to be needed. Validation rules,
  profiles, analysis and the viewer are not counted.

## Alternatives Considered
- **An existing requirements tool behind an adapter**: keeps its file rewrites and an untyped
  boundary to save about 50 lines of hashing.
- **Fork an existing tool**: owns a whole codebase to fix what a small layer avoids.
