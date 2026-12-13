# ADR-0012: The tool reads only the ledger; claims point at code, the tool never runs it

## Status
Accepted

## Context
Claims in code projects rest on scripts, runs, datasets and code. Earlier plans had the tool
take part in that work: a `verify` field and a `sothen verify` command that runs the script and
records its exit code, and hashes of `script` basis files and of verify scripts pinned at
`clear`, so that an edited file flags the claim.

An exit code shows only that a script ran. A script that checks a claim is a test, and test
runners and CI already run tests. Runs that take hours cannot be rerun on each change, and
results that vary between runs cannot be judged by pass or fail. Hashing files flags every
refactor: one training script was the basis of five parts in a draft ledger, so any edit to it
would flag all of them and every finding that cites them.

What the ledger needs from code is that each finding says where it comes from and how to
reproduce it.

## Decision
- `check`, `show` and `view` read only the ledger. Outside it they only check that paths named in
  claims exist. The tool runs no project code and hashes no project files.
- The claim field `verify` is renamed `reproduce`: the path of one file, relative to the project
  root, that reproduces the claim's evidence. The tool shows it and never runs it. A module or a
  command with arguments is run through a short wrapper script.
- A claim with a `run` or `dataset` basis entry needs a `script` basis entry or `reproduce`;
  otherwise `check` reports the error `no-reproduction`.
- A new basis entry `code:` names a file or folder that sets up what the claim describes, for
  claims about parts of a project (ADR-0011). It is checked to exist and is never hashed. A
  symbol inside the file goes in the entry's `note`, since its existence cannot be checked.
  Derived basis: `observed`.
- The tool never reads the project's environment or lockfile: the project can be in any
  language.

## Consequences
### Positive
- Running and testing stay with the project's own tools, such as make, pytest and CI.
- No noise from refactors, large data files or files outside git; fingerprints stay over ledger
  items only (ADR-0007), and `state/` holds no file pins.
- Every finding with a run or dataset behind it names its reproduction.
### Negative
- Nothing flags a `reproduce` script, or code a part claim points at, that changed after the
  claim was cleared. Review of the diff in git is the safeguard.
- A library update is noticed only if a person edits the part claim about that library.
### Neutral
- `sha256` on sources stays a record of which local copy was read; it is never compared.
- ADR-0003 and ADR-0007 mention verify results in `state/` and a `Script` dependency kind; neither
  is added.

## Alternatives Considered
- **`sothen verify` runs scripts and records exit codes**: a weaker test runner; pass or fail
  does not show that a claim holds.
- **Hash `script` basis files and the reproduction at `clear`**: flags every refactor, so people
  learn to clear without looking.
- **A `package` basis entry compared with the lockfile**: needs a parser per lockfile format and
  reads outside the ledger.
- **`code:` with a `path::symbol` form**: the symbol cannot be checked without parsing each
  language.
- **No reproduction rule**: findings on runs could stay without a way to reproduce them.
