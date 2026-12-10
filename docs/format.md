# Ledger file format

The files in `ledger/` and how `ledger check` reads them. The models are in
[claim_ledger/model.py](../claim_ledger/model.py).

The tool has no users or roles. Anyone who can write to the repository can add items, `clear`
and `review`; with git, the history shows who did what.

## Layout

```
ledger/
  ledger.toml           settings
  sources/src-*.yml     authored
  claims/clm-*.yml      authored
  questions/q-*.yml     authored
  state/<id>.yml        written by `clear` and `review` only
```

One YAML file per item. The file name is the ID: a type prefix and 5 random characters. The
tool never rewrites an authored file after `new` creates it.

Text fields are strict strings: `statement: 1.90` or `channel: no` is an error with a hint to
quote the value. An unquoted ` #` starts a YAML comment and drops the rest of the line, so quote
text that may contain one.

An item ID written in text, such as `clm-7hx3p` in a `scope` or `reasoning`, links to that item
in the viewer. An ID there that names no item stays plain, and `check` warns
(`unknown-id-in-text`). Quotes are not read. An ID in text does not count as a citation.

## Claim

A claim is one sentence currently believed, with what it rests on.

```yaml
title: Broker A outbound transfer free
statement: Broker A charges nothing for an outbound custody account transfer.
status: active            # active | superseded | refuted
superseded_by: []         # claim IDs, when superseded
recheck_by: 2027-02-28
basis:
  - url: https://example.org/broker-a/price-list.pdf
    publisher: Broker A
    source_type: official # official | secondary
    channel: price_list
    quote: "Custody account transfer (outbound): free"
    accessed: 2026-11-29
reasoning: |
  Optional prose.
components: []            # required by the ml profile
```

### Basis entries

Each entry is one of these, told apart by its first key:

| Keys | Meaning | Derived basis |
|---|---|---|
| `url`, `publisher`, `source_type`, `quote`, `accessed`; optional `channel`, `published`, `fetched_via`, `locator` | Web source written inline | `official` or `secondary` |
| `source`; optional `quote`, `locator` | A source item | the source's `source_type` |
| `said`, `said_on` | A person's own statement | `personal` |
| `test`, `done_on` | A person's own test, with nothing saved to rerun | `personal` |
| `claim`; optional `note` | Another claim | `inferred`, as weak as its weakest input |
| `run`, `dataset` or `script`; optional `note` | Observation | `observed` |
| no entries | Reasoning only | `asserted` |

A claim with several entries takes the strongest. Strength, strongest first: official, observed,
personal, secondary, inferred, asserted. Claims in a citation loop count as `asserted`.

`published` takes `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, quoted.

## Source item

For a source many claims cite, or one with a local copy. The quote stays on each claim.

```yaml
title: Broker A price list
source_type: official     # official | secondary | observed
url: https://example.org/broker-a/price-list.pdf
publisher: Broker A
local_copy: sources/files/price-list.pdf
sha256: 3f9a...
```

Optional: `channel`, `language`, `published`, `accessed`, `fetched_via`, `notes`. Official and
secondary sources need `publisher` and either `url` or `local_copy`.

## Question

```yaml
title: Broker for the ETF portfolio
question: Which broker should hold the ETF portfolio?
mode: choose              # choose | explain
state: open               # open | decided | withdrawn
options:
  - id: broker_a
  - id: broker_b
criteria:
  - {id: cost, kind: consider}     # must | consider
evidence:
  - {claim: clm-7hx3p, option: broker_a, criterion: cost, effect: supports}
open_checks:
  - {text: Does Broker B accept a proof of address other than a utility bill?, option: broker_b}
chosen: null
probability: null         # free text
decided_on: null
revisit: null
holds_if: []
breaks_if: []
scope: |
  Optional prose.
```

`effect` is `supports`, `against` or `rules_out`. In `choose` mode `rules_out` goes only on a
`must` criterion, and it eliminates the option only when the claim's basis is in
`can_rule_out`. Evidence may carry a `note`.

In `choose` mode every evidence entry names a criterion. Evidence with `option: null` is about
the criterion itself: `supports` says why it matters, `against` that it matters less. It counts
toward no option. For a fact about some options, repeat the entry once per option.

`holds_if` lists claims the choice depends on; `breaks_if` lists claims that would overturn it.
Both are citations, so a change to them flags the question like evidence does.

### Where a sentence goes

| The sentence | Goes in | Example |
|---|---|---|
| What you want from the options | a criterion: `id`, `kind`, `text` | `{id: fees, kind: must, text: Annual fees under 0.2%}` |
| A fact about one option | a claim, cited with that `option` and a `criterion` | "Broker A charges 0.35% a year": `rules_out` on `fees` |
| A fact that explains why a criterion matters, or matters less | a claim, cited with `option: null` and that `criterion` | "I plan to hold for 20 years" (`said:`): `supports` on `fees` |
| A fact the whole choice rests on, tied to no criterion | a claim in `holds_if` or `breaks_if` | "Both brokers accept clients resident in the EU" |
| What the question covers and leaves out | `scope` | |

A preference is not a claim: it is not true or false, and there is nothing to research or
recheck. Only a `must` criterion lets evidence rule an option out.

A decided `choose` question needs `chosen` and `decided_on`, and warns without `probability`
and `revisit`.

### Explain mode

Each option is a rival hypothesis and carries `text`, `prior` (free text, written before the
evidence is in), `moves_if` and `outcome` (`open`, `true`, `false` or `unresolved`). Criteria
are optional. Results go in `notes`. A decided `explain` question needs an outcome other than
`open`.

## Tool state

`state/<id>.yml` is written by the tool and committed with the ledger:

```yaml
reviewed: {fingerprint: 3f9a0c1e7b22d4a1, date: 2026-12-09}
accepted:                 # fingerprints of cited items at the last `clear`
  clm-7hx3p: 91b0e2d4c3aa7f10
```

The reviewer's name is not stored; with git, the viewer takes it from the file's last commit.

## ledger.toml

```toml
profile = "web"            # web | ml

[basis]
can_rule_out = ["official", "observed"]
weak = ["secondary", "asserted"]

[vocab]
channel = []               # allowed channel values; empty allows any

[recheck]                  # recheck_by offsets for `ledger new claim --channel C`
default = "6 months"
price_list = "3 months"
personal = "1 year"        # personal claims warn without recheck_by

[required]                 # extra required fields per item type
claim = ["components"]

[[ignore]]                 # an expected issue for one item
item = "clm-x2k9d"
code = "claim-unused"
```

The `ml` profile requires `components` on claims. Component versions and verify scripts are
not checked yet.

## What check flags

An item is flagged for its own problems: `recheck_by` passed (stale), and each citation that is
unpinned (never cleared), suspect (target changed since the last `clear`) or invalid (target
superseded or refuted). Items further downstream are shown as possibly affected in `show` and
the viewer, and do not fail `check`.

A change means a change to the target's fingerprint, taken over these fields:

- Claim: `statement`, `status`, `superseded_by`, `basis` (without `accessed` and
  `fetched_via`), `reasoning`, `components`.
- Source: `source_type`, `url`, `publisher`, `channel`, `published`, `local_copy`, `sha256`.

Runs of whitespace count as one space, and `title` and `recheck_by` never count, so reformatting
or a new title flags nothing. Issue codes and their severities are in
[claim_ledger/issues.py](../claim_ledger/issues.py).
