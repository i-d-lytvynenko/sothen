# ADR-0011: Parts of a project are claims; no components and no profiles

## Status
Accepted. Supersedes [ADR-0009](0009-declarative-profiles.md).

## Context
Findings about code projects, such as ML experiments, rest on parts of the project that change:
the data, the labels, the split, the training code, a library. When a part changes, or turns out
to be wrong, the findings on it should be flagged.

ADR-0009 planned an `ml` profile in which claims list `components`, a manifest holds each
component's version, and a version bump flags the claims pinned at the old one. ADR-0003 and
ADR-0007 planned component pins in `state/` and a `Component` dependency kind for it.

Drafting the parts of a real ML project as claims showed that the existing citation engine
already covers this:

- Editing a part's claim flags the findings that cite it (`cites-changed`).
- Refuting a part's claim, for example after a bug that made it false, fails the findings that
  cite it (`cites-invalid`).
- A part about live data, such as a table appended daily, takes a `recheck_by`; its citers get
  `cites-stale` when it passes.
- Writing each part as a sentence brought out an assumption the code broke: in the draft, the
  claim "each facet is scored on its own label column" was false.

A version string records that a part changed but not what it is or why it changed. A claim
records both.

## Decision
- A part of a project is an ordinary claim. Findings cite each part they rest on directly.
- Flags reach direct citers only (ADR-0007), so a finding that cites a claim which bundles
  several parts is not flagged when a part changes. The help text says to cite parts directly.
- A library version is a part claim, written only where a belief rests on that library.
- There are no components: the `components` field is removed, and no `Component` dependency kind
  or component pins are added.
- There are no profiles. After removing `components`, nothing in the `ml` profile depended on the
  kind of project. The `profile` key and `init --profile` are removed.
- The rest of `sothen.toml` stays as ADR-0009 set it: `[basis]`, `[vocab]`, `[recheck]` with the
  `personal` key, `[required]` and `[[ignore]]`. No user code is loaded. A project that wants a
  stricter ledger uses `[required]`, for example `claim = ["reproduce"]`.

## Consequences
### Positive
- No new mechanism: one kind of edge, the citation, explains every flag.
- Why a part changed is written in the part's claim, and the change shows in its history.
- Changing a part ("look again") and finding a part wrong ("this never held") map to edit and
  refute, which give different issue codes.
- One template for claims, and one less concept in the help text.
### Negative
- A change in the project reaches the ledger only when a person edits the part's claim. Nothing
  notices a part that changed while its claim did not.
- A finding lists every part it rests on, often five or more `claim:` entries.
- Ledgers with `profile` in `sothen.toml` must drop the key, since the file schema is strict.
### Neutral
- A ledger has no list of parts apart from the claims themselves; the downstream tree on a claim
  page shows what rests on a part.

## Alternatives Considered
- **Components with versions in `sothen.toml`, pinned at `clear`**: flags on a bump, but records
  no reason, and needs a manifest, pins and a dependency kind.
- **Components flagged only on a major version change**: whether a change breaks a claim depends
  on the claim, not on the size of the release.
- **`assumes` lists on components, either as edges or as a declaration**: aimed at assumptions
  nobody wrote down, which can be added as claims when they break.
- **A setup claim that bundles the parts**: findings citing it are not flagged when a part
  changes.
- **Renaming the `ml` profile to `code`**: keeps a setting that changes nothing.
