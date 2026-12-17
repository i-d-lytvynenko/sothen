"""Dependency engine (q-uzscn). Each kind has one evaluator."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from sothen.graph import Snapshot
from sothen.model import Claim, ClaimStatus


class DepKind(StrEnum):
    EXPIRY = "expiry"
    CITES = "cites"


class DepStatus(StrEnum):
    OK = "ok"
    STALE = "stale"
    SUSPECT = "suspect"
    INVALID = "invalid"
    UNPINNED = "unpinned"


FLAGGING = frozenset({DepStatus.STALE, DepStatus.SUSPECT, DepStatus.INVALID})


@dataclass(frozen=True)
class DepResult:
    kind: DepKind
    status: DepStatus
    target: str | None
    reason: str


def is_expired(claim: Claim, today: date) -> bool:
    return claim.recheck_by is not None and claim.recheck_by < today


def _expiry(claim: Claim, today: date) -> DepResult:
    if is_expired(claim, today):
        return DepResult(
            DepKind.EXPIRY, DepStatus.STALE, None, f"recheck_by {claim.recheck_by} has passed"
        )
    return DepResult(DepKind.EXPIRY, DepStatus.OK, None, f"recheck by {claim.recheck_by}")


def _cites(snapshot: Snapshot, item_id: str, target: str, today: date) -> list[DepResult]:
    target_item = snapshot.items.get(target)
    if target_item is None:
        return []  # reported by rules as unknown-ref
    target_claim = snapshot.claim(target)
    if target_claim is not None and target_claim.status is not ClaimStatus.ACTIVE:
        return [
            DepResult(
                DepKind.CITES, DepStatus.INVALID, target, f"{target} is {target_claim.status.value}"
            )
        ]
    results: list[DepResult] = []
    state = snapshot.states.get(item_id)
    pinned = state.accepted.get(target) if state is not None else None
    if pinned is None:
        results.append(
            DepResult(
                DepKind.CITES,
                DepStatus.UNPINNED,
                target,
                f"the citation of {target} is not pinned yet",
            )
        )
    elif pinned != snapshot.fingerprints[target]:
        results.append(
            DepResult(
                DepKind.CITES, DepStatus.SUSPECT, target, f"{target} changed since the last clear"
            )
        )
    if target_claim is not None and is_expired(target_claim, today):
        results.append(
            DepResult(
                DepKind.CITES,
                DepStatus.STALE,
                target,
                f"{target} is stale (recheck_by {target_claim.recheck_by})",
            )
        )
    if not results:
        results.append(DepResult(DepKind.CITES, DepStatus.OK, target, f"{target} unchanged"))
    return results


def evaluate(snapshot: Snapshot, item_id: str, today: date) -> list[DepResult]:
    item = snapshot.items[item_id]
    results: list[DepResult] = []
    if isinstance(item.data, Claim) and item.data.recheck_by is not None:
        results.append(_expiry(item.data, today))
    for target in snapshot.targets(item_id):
        results.extend(_cites(snapshot, item_id, target, today))
    return results


def evaluate_all(snapshot: Snapshot, today: date) -> dict[str, list[DepResult]]:
    return {item_id: evaluate(snapshot, item_id, today) for item_id in snapshot.items}


def unpinned_targets(results: list[DepResult]) -> list[str]:
    return [r.target for r in results if r.status is DepStatus.UNPINNED and r.target is not None]


def flagged(results: dict[str, list[DepResult]]) -> set[str]:
    return {
        item_id for item_id, found in results.items() if any(r.status in FLAGGING for r in found)
    }
