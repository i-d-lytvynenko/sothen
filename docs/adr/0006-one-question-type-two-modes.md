# ADR-0006: One question type with `choose` and `explain` modes; findings are claims

## Status
Accepted

## Context
The ledger must support choosing among options against criteria, explaining an observation with
rival hypotheses and their priors, and findings. A set of rival hypotheses is a question with rival
answers, like a choice among options. A finding is a conclusion that cites claims.

## Decision
- A question has `mode: choose | explain`. Both have `options` and the same `evidence` entries
  `{claim, option, criterion?, effect}`. `explain` options carry `text`, `prior`, `moves_if` and
  `outcome`; criteria are optional there; `rules_out` kills a hypothesis.
- A finding is a claim whose basis is other claims (derived basis `inferred`). No finding type.

## Consequences
### Positive
- One evidence model, one gating rule, one set of checks.
- Findings can be cited by questions and by other claims like any claim.
### Negative
- Mode-dependent fields need mode-aware validation and two page layouts.
### Neutral
- A hypothesis is never an item on its own; it lives in its question.

## Alternatives Considered
- **Separate decision, hypothesis and finding types**: three schemas where
  two share evidence and gating.
- **Hypotheses as claims with a prior**: loses the rival-set structure the probabilities depend on.
