# sothen

[![CI](https://github.com/i-d-lytvynenko/sothen/actions/workflows/ci.yml/badge.svg)](https://github.com/i-d-lytvynenko/sothen/actions/workflows/ci.yml)

sothen (SOOTH-en, from Middle English: *to confirm the truth of*) records what a decision or a finding rests on and how sure you can be of each part, and tells you when a part changes. Each fact is a claim with its basis: a quote from a source, an experiment run, a dataset, a script, or the code it describes. A question weighs options or rival explanations against those claims. `sothen check` runs in pre-commit or CI and flags every question whose claims were edited, refuted or passed their recheck date. `sothen view` serves the ledger as local pages where you sign off on what you have read.

The ledger is YAML files in a `sothen/` folder, inside a project or on its own.

![The viewer's page for a decision: Postgres was chosen over Redis to queue jobs, and an error says a claim it rests on is refuted](https://raw.githubusercontent.com/i-d-lytvynenko/sothen/master/screenshot.png)

A made-up decision in `sothen view`. Redis is ruled out because it lost jobs when killed. The load test behind Postgres was later refuted, so the decision needs another look.

## Why

Notes and ADRs record a decision but not what it rests on, so nothing tells you when one needs another look. sothen was built for two jobs:

- **Decisions and findings in a codebase.** Why a part was built a certain way, such as a model's split or a service's retry policy, and what an experiment showed: why a metric moved, whether a feature helps, a negative result. This reasoning is usually written once, in a doc nobody updates, and when the code or the data changes, nothing says which parts still hold. Here each part of the project is a claim that points at its code, and each decision or finding cites the parts it rests on. Whoever changes a part edits its claim, and `check` flags everything that cites it; refuting a part, such as a split found to leak, fails them. sothen does not hash or run your code ([why](https://github.com/i-d-lytvynenko/sothen/blob/master/sothen/questions/q-p29nz.yml)): a person decides whether a change matters. This repo keeps its own design this way, in [sothen/questions/](https://github.com/i-d-lytvynenko/sothen/tree/master/sothen/questions).
- **Auditing research done by agents.** An agent can research a costly question, such as which broker to use, and come back with a confident answer. Before you act on it, you want each claim with the quote it came from, which options each claim supports or rules out, and which claims you have read yourself. The agent writes the YAML; you sign off item by item in the viewer, and `sothen show` lays out the evidence as options by criteria.

## Example

Validation AUC fell after a retrain. An `explain` question lists rival causes with priors set before looking, the result that would count most against each, and what the evidence showed:

```yaml
# sothen/questions/q-e3n9s.yml
title: AUC drop after the March retrain
question: Why did validation AUC fall from 0.81 to 0.74 after the March retrain?
mode: explain
state: decided
options:
  - id: leak_fixed
    text: The old split put the same users in train and validation; 0.74 is the honest score.
    prior: 40%
    moves_if: No user in the old validation split has rows in train.
    outcome: true
  - id: drift
    text: User behaviour changed in the March data.
    prior: 40%
    moves_if: March click-through rate matches February's.
    outcome: false
  - id: pipeline_bug
    text: The new feature pipeline computes some feature differently.
    prior: 20%
    moves_if: Both pipelines give the same features on the same rows.
    outcome: false
evidence:
  - {claim: clm-wrw3r, option: leak_fixed, effect: supports}
  - {claim: clm-qkpxv, option: drift, effect: against}
  - {claim: clm-vxwnb, option: pipeline_bug, effect: against}
```

Each piece of evidence is a claim with its basis. This one rests on an MLflow run and names the script that reproduces it:

```yaml
# sothen/claims/clm-wrw3r.yml
title: Old split shared users with train
statement: In the validation split used before the March retrain, 18% of users also had rows in train.
basis:
  - run: 3f9a1c2e
    note: MLflow run of scripts/split_overlap.py on the February split
reproduce: scripts/split_overlap.py
```

`sothen clear q-e3n9s` pins the claims the question cites. Say a bug then turns up in `split_overlap.py` and the overlap was never real. Mark the claim `status: refuted`, and the explanation that rests on it fails:

```
$ sothen check
ERROR   q-e3n9s   cites-invalid: clm-wrw3r is refuted
                  -> remove the citation of clm-wrw3r, then check that q-e3n9s still holds without it
4 items: 1 error, 0 warnings, 4 info; 0 unpinned citations, 4 unreviewed items
```

An edit to the claim's statement flags the question the same way, until someone checks that it still holds and runs `sothen clear q-e3n9s` again. So does the claim's `recheck_by` date passing.

## Status

Early, used by its author. The file format may still change.

## Install

```bash
uv tool install sothen
```

To run `sothen check` before each commit, add this to `.pre-commit-config.yaml` and run `pre-commit autoupdate`, which sets `rev` to the latest release:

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

`v0` follows the latest 0.x release. Pin an exact tag, such as one Dependabot keeps current, if a release must not change your CI.

## Commands

A claim is one fact with its basis: an assumption, a measurement or a finding. A question is a decision (`choose` mode) or a diagnosis (`explain` mode). `clear` accepts the current state of what an item cites; `review` records that a person has read the item.

| Command | Does |
|---|---|
| `sothen init` | Create `sothen/` in the current directory, with an `AGENTS.md` for the project's own rules |
| `sothen new claim [-n N] [--channel C]` | Create claim template files with fresh IDs; print paths |
| `sothen new source [-n N]` | The same for sources |
| `sothen new question [-n N] [--mode explain]` | The same for questions |
| `sothen dispute CLAIM CLAIM...` | Write a question about claims that contradict each other; print its path |
| `sothen id claim\|source\|question [-n N]` | Print fresh IDs for scripts that write files themselves |
| `sothen check [--format text\|json\|github] [-v]` | Validate everything; exit 1 on any error; writes nothing |
| `sothen set ID... FIELD=VALUE...` | Change fields of existing items, or add and remove list entries with `--add` and `--remove`, keeping each file's layout; writes nothing if an item would fail `check` |
| `sothen show` | Every question on one line: state, flags, chosen option, title |
| `sothen show ID` | The item, its basis, dependencies, citers and flags; for a question, a matrix of criteria by options. `--matrix` prints only the matrix, and `--evidence` only each claim it cites with the options and criteria it bears on |
| `sothen clear ID...` | Accept the current state of everything the items cite |
| `sothen clear --unpinned [ID...]` | Pin only citations never pinned before (all items without IDs) |
| `sothen review ID...` | Sign off on items as they are now |
| `sothen delete ID...` | Delete claims or sources that nothing needs, with their state and `[[ignore]]` entries; refuses while another item names one |
| `sothen view [--port N] [--open]` | Serve pages on 127.0.0.1; port derived from the ledger path |

Commands find the ledger by walking up from the working directory to a `sothen/sothen.toml`.

`sothen new TYPE --help` lists every field of that item type and what it holds. `sothen check --help` lists the issue codes with their severities, the exit codes and the JSON keys. `sothen --help` holds the workflow and rules for agents. Point a project's `AGENTS.md` at `sothen/AGENTS.md`, which sends agents to `sothen show` before a task and to `sothen --help` before an edit, and holds the project's own rules.

## Development

Every design decision in this repo is a question in its own ledger, in [sothen/questions/](https://github.com/i-d-lytvynenko/sothen/tree/master/sothen/questions), with the alternatives weighed and the claims they rest on. [Build on Doorstop or write an own storage layer](https://github.com/i-d-lytvynenko/sothen/blob/master/sothen/questions/q-h2st4.yml) is a good one to start with.

CI runs ruff, basedpyright and the test suite on every push. The help for `sothen new` and `sothen check` is built from the field docstrings in `src/sothen/model.py` and the issue codes in `src/sothen/issues.py`, and tests fail on a field or code without one. The YAML examples in this README are checked as valid items in the tests too.

```bash
uv run pytest
uv run --group typecheck basedpyright
uv run ruff check
uv run ruff format --check
```

## License

[Mozilla Public License 2.0](https://github.com/i-d-lytvynenko/sothen/blob/master/LICENSE).
