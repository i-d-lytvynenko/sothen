# sothen

[![CI](https://github.com/i-d-lytvynenko/sothen/actions/workflows/ci.yml/badge.svg)](https://github.com/i-d-lytvynenko/sothen/actions/workflows/ci.yml)

sothen (SOOTH-en, from Middle English: to confirm the truth of) keeps a ledger of sources, claims and questions as YAML files in a project's `sothen/`
directory. `sothen check` flags claims past their recheck date and citations to items edited
since they were last cleared; `sothen view` serves live pages with a review button.

## Why

sothen is for decisions you need to check: yourself before you accept them, or later when
the facts under them change.

It was built for two cases:

- Auditing research done by an agent. An agent can research a question such as which broker
  to use and come back with a confident answer. Before you act on it, you want each claim with
  the quote it came from, which options each claim supports or rules out, and which claims you
  have read yourself. The agent writes claims and questions as YAML files; you sign off on them
  one by one in the viewer, and `sothen show` lays out the evidence as options by criteria.
- Keeping design decisions current. Why a model uses a given split or loss is usually written
  once, in a doc nobody updates. Here each decision is a question whose options and criteria
  cite claims, and a claim can point at the code it describes. When a claim is edited or passes
  its `recheck_by` date, `sothen check` flags every decision that cites it, in pre-commit or CI.
  This repo's own design is kept this way, in [sothen/questions/](sothen/questions/).

Notes and ADRs record a decision but not what it rests on, so nothing tells you when one needs
another look.

## Status

Early, used by its author. The file format may still change.

## Example

A claim with its source:

```yaml
# sothen/claims/clm-7hx3p.yml
title: Broker A outbound transfer free
statement: Broker A charges nothing for an outbound transfer.
status: active
recheck_by: 2027-02-28
basis:
  - url: https://example.org/broker-a/price-list.pdf
    publisher: Broker A
    source_type: official
    quote: "Custody account transfer (outbound): free"
    accessed: 2026-11-29
```

A question that cites it:

```yaml
# sothen/questions/q-4dw8n.yml
title: Broker for the ETF portfolio
question: Which broker should hold the ETF portfolio?
mode: choose
state: open
options:
  - id: broker_a
  - id: broker_b
criteria:
  - {id: cost, kind: consider}
evidence:
  - {claim: clm-7hx3p, option: broker_a, criterion: cost, effect: supports}
```

`sothen clear q-4dw8n` pins what the question cites. If the claim's statement is edited later:

```
$ sothen check
ERROR   q-4dw8n   cites-changed: clm-7hx3p changed since the last clear
                  -> check that q-4dw8n still holds, then `sothen clear q-4dw8n`
2 items: 1 errors, 0 warnings, 2 info; 0 unpinned citations, 2 unreviewed items
```

## Install

```bash
uv tool install sothen
```

To run `sothen check` before each commit, add this to `.pre-commit-config.yaml` and run
`pre-commit autoupdate`, which sets `rev` to the latest release:

```yaml
repos:
  - repo: https://github.com/i-d-lytvynenko/sothen
    rev: latest
    hooks:
      - id: sothen-check
```

The hook expects the ledger at `sothen/` in the repository root.

To check the ledger in GitHub Actions, with each issue shown on its file in the pull request:

```yaml
steps:
  - uses: actions/checkout@v7
  - uses: i-d-lytvynenko/sothen@v0
    # with:
    #   working-directory: path/to/folder   # the folder that holds sothen/
```

`v0` follows the latest 0.x release. Pin an exact tag, such as one Dependabot keeps current, if
a release must not change your CI.

## Commands

| Command | Does |
|---|---|
| `sothen init` | Create `sothen/` in the current directory |
| `sothen new claim [-n N] [--channel C]` | Create claim template files with fresh IDs; print paths |
| `sothen new source [-n N]` | The same for sources |
| `sothen new question [-n N] [--mode explain]` | The same for questions |
| `sothen id claim\|source\|question [-n N]` | Print fresh IDs for scripts that write files themselves |
| `sothen check [--format text\|json\|github] [-v]` | Validate everything; exit 1 on any error; writes nothing |
| `sothen show ID` | The item, its basis, dependencies, citers and flags; for a question, a matrix of criteria by options, and with `--evidence` the claims by option and criterion |
| `sothen clear ID...` | Accept the current state of everything the items cite |
| `sothen clear --unpinned [ID...]` | Pin only citations never pinned before (all items without IDs) |
| `sothen review ID...` | Sign off on items as they are now |
| `sothen view [--port N] [--open]` | Serve pages on 127.0.0.1; port derived from the ledger path |

Commands find the ledger by walking up from the working directory to a `sothen/sothen.toml`.

`sothen --help` holds the workflow and rules for agents. Point a project's `AGENTS.md` at it.

## Files

`sothen new TYPE --help` lists every field of that item type and what it holds;
`sothen check --help` lists what `check` flags. This repo's design decisions are questions in its own ledger, in [sothen/questions/](sothen/questions/).

## Issue codes

`check --format json` and `[[ignore]]` entries use the codes listed in `sothen check --help`, each
with a fixed severity. Errors fail `check`; `info` issues (unreviewed items, URLs repeated
inline) print only with `-v`. The same help lists the exit codes and the JSON keys.

## Development

CI runs ruff, basedpyright and the test suite on every push. The help for `sothen new` and
`sothen check` is built from the field docstrings in `src/sothen/model.py` and the issue codes in
`src/sothen/issues.py`, and tests fail on a field or code without one. The YAML examples in this
README are checked as valid items in the tests too.

```bash
uv run pytest
uv run --group typecheck basedpyright
uv run ruff check
uv run ruff format --check
```

## License

[Mozilla Public License 2.0](LICENSE).
