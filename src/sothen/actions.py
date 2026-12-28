"""Commands that write after creation: `clear` and `review` write only to `state/`; `delete`
removes items with all that names them in `state/` and `sothen.toml` (q-cjwr7). `set` is in
edit.py."""

import shutil
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sothen.config import CONFIG_FILE, Config, without_ignores
from sothen.graph import Snapshot, text_fields
from sothen.model import (
    ID_IN_TEXT,
    Claim,
    ClaimStatus,
    ItemState,
    Question,
    ReviewStamp,
)
from sothen.parts import part_results, pinned_parts
from sothen.store import is_blank_template, item_path, state_path, write_state


class UnknownItemError(Exception):
    pass


def _require(snapshot: Snapshot, item_ids: list[str]) -> None:
    missing = [i for i in item_ids if i not in snapshot.items]
    if missing:
        raise UnknownItemError(f"no such item: {', '.join(missing)}")


def _part_pins(snapshot: Snapshot, root: Path, item_id: str, keep: bool) -> dict[str, str]:
    """A pin for each code part the claim names: the current hash, or with `keep` the old pin if
    there is one. A part git cannot find, or cannot look for, keeps its old pin."""
    claim = snapshot.claim(item_id)
    if claim is None or not pinned_parts(claim):
        return {}
    old = snapshot.states.get(item_id, ItemState()).parts
    pins: dict[str, str] = {}
    for (code, _), result in part_results(root.parent, [claim]).items():
        current = result.hash if result is not None else None
        pin = old.get(code) if keep or current is None else current
        if pin := pin or current:
            pins[code] = pin
    return pins


def clear(snapshot: Snapshot, root: Path, item_ids: list[str]) -> list[str]:
    """Pin the current fingerprints of everything each item cites, and the hashes of the code
    parts a claim names; drop pins it no longer cites. Returns the items whose state changed."""
    _require(snapshot, item_ids)
    changed: list[str] = []
    for item_id in item_ids:
        state = snapshot.states.get(item_id, ItemState())
        accepted = {
            t: snapshot.fingerprints[t] for t in snapshot.targets(item_id) if t in snapshot.items
        }
        parts = _part_pins(snapshot, root, item_id, keep=False)
        if accepted != state.accepted or parts != state.parts:
            update = {"accepted": accepted, "parts": parts}
            write_state(root, item_id, state.model_copy(update=update))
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
        parts = _part_pins(snapshot, root, item_id, keep=True)
        if accepted != state.accepted or parts != state.parts:
            update = {"accepted": accepted, "parts": parts}
            write_state(root, item_id, state.model_copy(update=update))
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


class DeleteRefusedError(Exception):
    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True)
class Deleted:
    reviewed: dict[str, ReviewStamp]
    """The deleted items a person had signed off on."""
    ignores: int
    """`[[ignore]]` entries removed from sothen.toml."""


def _names(snapshot: Snapshot, item_id: str, target: str) -> list[str]:
    """The fields of `item_id` that cite or name `target`."""
    item = snapshot.items[item_id]
    found = [c.field for c in snapshot.cites[item_id] if c.target == target]
    match item.data:
        case Claim(superseded_by=named) if target in named:
            found.append("superseded_by")
        case Question(disputes=named) if target in named:
            found.append("disputes")
        case _:
            pass
    found.extend(
        where for where, text in text_fields(item) if target in ID_IN_TEXT.findall(text or "")
    )
    return list(dict.fromkeys(found))


def _refusal(snapshot: Snapshot, config: Config, target: str, deleting: set[str]) -> str | None:
    item = snapshot.items.get(target)
    if item is None:
        if target not in snapshot.broken:
            return f"no such item: {target}"
        # A template nobody filled in fails to load, and holds nothing to keep.
        if not is_blank_template(config, target):
            return f"{target} failed to load; fix its file first"
    elif isinstance(item.data, Question):
        return f"{target} is a question; one that ends without an answer gets state: withdrawn"
    elif isinstance(item.data, Claim) and item.data.status is not ClaimStatus.ACTIVE:
        return f"{target} is {item.data.status.value} and stays as the record"
    naming = [
        f"{other} ({', '.join(fields)})"
        for other in sorted(snapshot.items)
        if other not in deleting and (fields := _names(snapshot, other, target))
    ]
    # A file that failed to load may still name the target; its text is all there is to go on.
    naming.extend(
        f"{other} (its file, which failed to load)"
        for other in sorted(snapshot.broken)
        if target in _broken_text(config.root, other)
    )
    if naming:
        return f"{target} is named by {', '.join(naming)}"
    return None


def _broken_text(root: Path, item_id: str) -> str:
    path = item_path(root, item_id)
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def delete(snapshot: Snapshot, config: Config, item_ids: list[str]) -> Deleted:
    """Delete claims and sources with their state files, the pins other state files hold on
    them and the `[[ignore]]` entries that name them, and unfilled templates of any type. Deletes
    nothing if any is refused: a question, a refuted or superseded claim, a file that failed to
    load and is not a template, or an item that an item outside the call names."""
    deleting = set(item_ids)
    reasons = [
        reason
        for target in dict.fromkeys(item_ids)
        if (reason := _refusal(snapshot, config, target, deleting)) is not None
    ]
    if reasons:
        raise DeleteRefusedError(reasons)
    config_path = config.root / CONFIG_FILE
    ignores = sum(1 for g in config.ignores if g.item in deleting)
    if ignores:
        # Raises ConfigError before anything is written.
        text = without_ignores(config_path.read_text(encoding="utf-8"), deleting)
        config_path.write_text(text, encoding="utf-8")
    # The pins are left from citations that were removed so the item could be deleted; they
    # name nothing now, so dropping them accepts no change, where `clear` on those items would
    # also accept any change to what they still cite.
    for item_id, state in snapshot.states.items():
        if item_id in deleting or not deleting & state.accepted.keys():
            continue
        accepted = {t: f for t, f in state.accepted.items() if t not in deleting}
        write_state(config.root, item_id, state.model_copy(update={"accepted": accepted}))
    reviewed: dict[str, ReviewStamp] = {}
    for item_id in deleting:
        if (stamp := snapshot.states.get(item_id, ItemState()).reviewed) is not None:
            reviewed[item_id] = stamp
        state_path(config.root, item_id).unlink(missing_ok=True)
        path = item_path(config.root, item_id)
        assert path is not None  # refused otherwise
        path.unlink()
    return Deleted(dict(sorted(reviewed.items())), ignores)
