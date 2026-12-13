"""`clear` and `review`: the only commands that write after creation, and only to `state/`."""

import shutil
import subprocess
from datetime import date
from pathlib import Path

from sothen.graph import Snapshot
from sothen.model import ItemState, ReviewStamp
from sothen.store import write_state


class UnknownItemError(Exception):
    pass


def _require(snapshot: Snapshot, item_ids: list[str]) -> None:
    missing = [i for i in item_ids if i not in snapshot.items]
    if missing:
        raise UnknownItemError(f"no such item: {', '.join(missing)}")


def clear(snapshot: Snapshot, root: Path, item_ids: list[str]) -> list[str]:
    """Pin the current fingerprints of everything each item cites; drop pins it no longer cites.
    Returns the items whose state changed."""
    _require(snapshot, item_ids)
    changed: list[str] = []
    for item_id in item_ids:
        state = snapshot.states.get(item_id, ItemState())
        accepted = {
            t: snapshot.fingerprints[t] for t in snapshot.targets(item_id) if t in snapshot.items
        }
        if accepted != state.accepted:
            write_state(root, item_id, state.model_copy(update={"accepted": accepted}))
            changed.append(item_id)
    return changed


def clear_unpinned(snapshot: Snapshot, root: Path, item_ids: list[str] | None = None) -> list[str]:
    """Pin only citations never pinned before, leaving existing pins alone, so a changed
    target stays flagged. Applies to every item when `item_ids` is None."""
    if item_ids is not None:
        _require(snapshot, item_ids)
    changed: list[str] = []
    for item_id in item_ids if item_ids is not None else sorted(snapshot.items):
        state = snapshot.states.get(item_id, ItemState())
        targets = [t for t in snapshot.targets(item_id) if t in snapshot.items]
        accepted = {t: state.accepted.get(t, snapshot.fingerprints[t]) for t in targets}
        if accepted != state.accepted:
            write_state(root, item_id, state.model_copy(update={"accepted": accepted}))
            changed.append(item_id)
    return changed


def reviewer(root: Path) -> str | None:
    """`git config user.name` as seen from the ledger, or None without git or a name."""
    git = shutil.which("git")
    if git is None:
        return None
    try:
        result = subprocess.run(
            [git, "-C", str(root), "config", "user.name"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def review(
    snapshot: Snapshot, root: Path, item_ids: list[str], today: date, by: str | None = None
) -> None:
    """A sign-off on the item as it is now, by the person named in `by`."""
    _require(snapshot, item_ids)
    for item_id in item_ids:
        state = snapshot.states.get(item_id, ItemState())
        stamp = ReviewStamp(fingerprint=snapshot.fingerprints[item_id], date=today, by=by)
        write_state(root, item_id, state.model_copy(update={"reviewed": stamp}))
