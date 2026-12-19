"""Derived claim basis, gating and rankings (q-rrcdk)."""

from collections import Counter
from dataclasses import dataclass
from datetime import date

from sothen.config import Config
from sothen.deps import FLAGGING, DepResult, is_expired
from sothen.graph import Snapshot
from sothen.model import (
    OBSERVATION_TYPES,
    STRENGTH,
    Basis,
    Claim,
    ClaimBasis,
    ClaimStatus,
    CriterionKind,
    Effect,
    Mode,
    Question,
    QuestionState,
    SaidBasis,
    Source,
    SourceBasis,
    SourceType,
    TestedBasis,
    UrlBasis,
    WebSourceType,
)


@dataclass(frozen=True)
class DerivedBasis:
    kind: Basis
    # What gating uses: equals `kind`, except for `inferred`, which is as weak as its weakest input.
    effective: Basis


_SOURCE_BASIS: dict[SourceType, Basis] = {
    SourceType.OFFICIAL: Basis.OFFICIAL,
    SourceType.SECONDARY: Basis.SECONDARY,
    SourceType.OBSERVED: Basis.OBSERVED,
}


def _claim_inputs(claim: Claim, claims: dict[str, Claim]) -> list[str]:
    return [e.claim for e in claim.basis if isinstance(e, ClaimBasis) and e.claim in claims]


def _combine(snapshot: Snapshot, claim: Claim, done: dict[str, DerivedBasis]) -> DerivedBasis:
    direct: list[Basis] = []
    inputs: list[Basis] = []
    for entry in claim.basis:
        if isinstance(entry, UrlBasis):
            direct.append(
                Basis.OFFICIAL if entry.source_type is WebSourceType.OFFICIAL else Basis.SECONDARY
            )
        elif isinstance(entry, SourceBasis):
            source = snapshot.items.get(entry.source)
            if source is not None and isinstance(source.data, Source):
                direct.append(_SOURCE_BASIS[source.data.source_type])
            else:
                direct.append(Basis.ASSERTED)
        elif isinstance(entry, SaidBasis | TestedBasis):
            direct.append(Basis.PERSONAL)
        elif isinstance(entry, OBSERVATION_TYPES):
            direct.append(Basis.OBSERVED)
        else:
            derived = done.get(entry.claim)
            # Missing claims and cycles count as unsupported.
            inputs.append(derived.effective if derived is not None else Basis.ASSERTED)
    if direct:
        strongest = max(direct, key=STRENGTH.__getitem__)
        return DerivedBasis(strongest, strongest)
    if inputs:
        return DerivedBasis(Basis.INFERRED, min(inputs, key=STRENGTH.__getitem__))
    return DerivedBasis(Basis.ASSERTED, Basis.ASSERTED)


def derive_bases(snapshot: Snapshot) -> dict[str, DerivedBasis]:
    """Each claim's basis. A claim with direct entries takes the strongest of them; a claim
    resting only on other claims is `inferred`."""
    claims = {i: item.data for i, item in snapshot.items.items() if isinstance(item.data, Claim)}
    done: dict[str, DerivedBasis] = {}
    entered: set[str] = set()
    for start, claim in claims.items():
        if start in entered:
            continue
        entered.add(start)
        stack = [(start, iter(_claim_inputs(claim, claims)))]
        while stack:
            node, pending = stack[-1]
            following = next(pending, None)
            if following is None:
                stack.pop()
                done[node] = _combine(snapshot, claims[node], done)
            elif following not in entered:
                entered.add(following)
                stack.append((following, iter(_claim_inputs(claims[following], claims))))
    return done


def claim_cycles(snapshot: Snapshot) -> list[list[str]]:
    """Groups of claims citing each other in a loop (Tarjan's SCC, iterative)."""
    claims = {i: item.data for i, item in snapshot.items.items() if isinstance(item.data, Claim)}
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    cycles: list[list[str]] = []
    for start, claim in claims.items():
        if start in index:
            continue
        work = [(start, iter(_claim_inputs(claim, claims)))]
        index[start] = low[start] = len(index)
        stack.append(start)
        on_stack.add(start)
        while work:
            node, pending = work[-1]
            following = next(pending, None)
            if following is not None:
                if following not in index:
                    index[following] = low[following] = len(index)
                    stack.append(following)
                    on_stack.add(following)
                    work.append((following, iter(_claim_inputs(claims[following], claims))))
                elif following in on_stack:
                    low[node] = min(low[node], index[following])
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                if len(component) > 1 or node in _claim_inputs(claims[node], claims):
                    cycles.append(sorted(component))
    return cycles


def _active(snapshot: Snapshot, claim_id: str) -> bool:
    claim = snapshot.claim(claim_id)
    return claim is not None and claim.status is ClaimStatus.ACTIVE


def ruled_out(
    snapshot: Snapshot, config: Config, bases: dict[str, DerivedBasis], question: Question
) -> dict[str, list[str]]:
    """Options eliminated by `rules_out` evidence from an active claim whose basis may rule out.
    In `choose` mode the criterion must be a `must` criterion."""
    kinds = {c.id: c.kind for c in question.criteria}
    out: dict[str, list[str]] = {}
    for evidence in question.evidence:
        if evidence.effect is not Effect.RULES_OUT or not evidence.option_ids:
            continue
        if (
            question.mode is Mode.CHOOSE
            and kinds.get(evidence.criterion or "") is not CriterionKind.MUST
        ):
            continue
        derived = bases.get(evidence.claim)
        if not _active(snapshot, evidence.claim) or derived is None:
            continue
        if derived.effective in config.can_rule_out:
            for option_id in evidence.option_ids:
                out.setdefault(option_id, []).append(evidence.claim)
    return out


@dataclass(frozen=True)
class OptionSupport:
    option: str
    ruled_out_by: list[str]
    by_basis: dict[Basis, int]
    weak_support: list[str]
    supports: int


def option_support(
    snapshot: Snapshot, config: Config, bases: dict[str, DerivedBasis], question: Question
) -> list[OptionSupport]:
    """Per option: evidence from active claims counted by basis, and the weak claims among
    its support."""
    eliminated = ruled_out(snapshot, config, bases, question)
    result: list[OptionSupport] = []
    for option in question.options:
        counts: Counter[Basis] = Counter()
        weak: list[str] = []
        supports = 0
        for evidence in question.evidence:
            # Option-less evidence is about the criterion, not support for every option.
            if option.id not in evidence.option_ids:
                continue
            derived = bases.get(evidence.claim)
            if derived is None or not _active(snapshot, evidence.claim):
                continue
            counts[derived.effective] += 1
            if evidence.effect is Effect.SUPPORTS:
                supports += 1
                if derived.effective in config.weak and evidence.claim not in weak:
                    weak.append(evidence.claim)
        result.append(
            OptionSupport(option.id, eliminated.get(option.id, []), dict(counts), weak, supports)
        )
    return result


@dataclass(frozen=True)
class VerifyCandidate:
    claim: str
    reasons: list[str]
    dependents: int


def verify_next(
    snapshot: Snapshot,
    config: Config,
    bases: dict[str, DerivedBasis],
    deps: dict[str, list[DepResult]],
    today: date,
) -> list[VerifyCandidate]:
    """Active claims that are stale, weak or flagged, most depended-on first."""
    candidates: list[VerifyCandidate] = []
    for claim_id, item in snapshot.items.items():
        claim = item.data
        if not isinstance(claim, Claim) or claim.status is not ClaimStatus.ACTIVE:
            continue
        reasons: list[str] = []
        if is_expired(claim, today):
            reasons.append(f"stale since {claim.recheck_by}")
        derived = bases.get(claim_id)
        if derived is not None and derived.effective in config.weak:
            reasons.append(f"weak basis ({derived.effective.value})")
        if any(r.status in FLAGGING and r.target is not None for r in deps.get(claim_id, [])):
            reasons.append("cites a flagged item")
        if reasons:
            dependents = len(snapshot.downstream([claim_id]))
            candidates.append(VerifyCandidate(claim_id, reasons, dependents))
    candidates.sort(key=lambda c: (-c.dependents, -len(c.reasons), c.claim))
    return candidates


def possibly_affected(snapshot: Snapshot, flagged_ids: set[str]) -> dict[str, set[str]]:
    """Items downstream of a flagged item that are not flagged themselves, with the flagged
    items upstream of each."""
    affected: dict[str, set[str]] = {}
    for flagged_id in flagged_ids:
        for reached in snapshot.downstream([flagged_id]):
            if reached not in flagged_ids:
                affected.setdefault(reached, set()).add(flagged_id)
    return affected


def disputes_in_force(snapshot: Snapshot) -> dict[str, list[str]]:
    """Questions whose conflict still stands, with the claims in it that are active. A conflict
    stands until fewer than two of its claims are active, or its question is withdrawn."""
    found: dict[str, list[str]] = {}
    for item_id, item in sorted(snapshot.items.items()):
        question = item.data
        if not isinstance(question, Question) or question.state is QuestionState.WITHDRAWN:
            continue
        active = [c for c in question.disputes if _active(snapshot, c)]
        if len(active) >= 2:
            found[item_id] = active
    return found
