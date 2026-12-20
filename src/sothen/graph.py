"""An immutable view of all items and the citation edges between them."""

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cached_property

from sothen.fingerprint import fingerprint
from sothen.issues import Issue
from sothen.model import (
    Claim,
    ClaimBasis,
    ItemState,
    ItemType,
    LedgerItem,
    Question,
    Source,
    SourceBasis,
)
from sothen.store import Loaded


@dataclass(frozen=True)
class Citation:
    target: str
    expected: ItemType
    field: str


@dataclass(frozen=True)
class Branch:
    """An item that rests on the tree's root, with the items that cite it."""

    item_id: str
    citers: "list[Branch]"
    shown_above: bool = False
    """The item appeared earlier in the tree; its citers are listed there."""


def citations(item: LedgerItem) -> list[Citation]:
    data = item.data
    found: list[Citation] = []
    if isinstance(data, Claim):
        for index, entry in enumerate(data.basis):
            if isinstance(entry, ClaimBasis):
                found.append(Citation(entry.claim, ItemType.CLAIM, f"basis[{index}]"))
            elif isinstance(entry, SourceBasis):
                found.append(Citation(entry.source, ItemType.SOURCE, f"basis[{index}]"))
    elif isinstance(data, Question):
        for index, evidence in enumerate(data.evidence):
            found.append(Citation(evidence.claim, ItemType.CLAIM, f"evidence[{index}]"))
        for name, ids in (("holds_if", data.holds_if), ("breaks_if", data.breaks_if)):
            found.extend(Citation(target, ItemType.CLAIM, name) for target in ids)
    return found


def text_fields(item: LedgerItem) -> Iterator[tuple[str, str | None]]:
    """Authored text the viewer links IDs in. Quotes are left out: they are the source's words."""
    match item.data:
        case Claim() as claim:
            yield "statement", claim.statement
            yield "reasoning", claim.reasoning
            for index, entry in enumerate(claim.basis):
                for name in ("said", "test", "note"):
                    yield f"basis[{index}].{name}", getattr(entry, name, None)
        case Source() as source:
            yield "notes", source.notes
        case Question() as question:
            yield "scope", question.scope
            yield "notes", question.notes
            for option in question.options:
                for name in ("text", "prior", "moves_if"):
                    yield f"option {option.id}: {name}", getattr(option, name)
            for criterion in question.criteria:
                yield f"criterion {criterion.id}: text", criterion.text
            for index, evidence in enumerate(question.evidence):
                yield f"evidence[{index}].note", evidence.note
            for index, check in enumerate(question.open_checks):
                yield f"open_checks[{index}]", check.text


@dataclass
class Snapshot:
    items: dict[str, LedgerItem]
    states: dict[str, ItemState] = field(default_factory=dict[str, ItemState])
    load_issues: list[Issue] = field(default_factory=list[Issue])
    broken: set[str] = field(default_factory=set[str])

    @classmethod
    def from_loaded(cls, loaded: Loaded) -> "Snapshot":
        return cls(loaded.items, loaded.states, loaded.issues, loaded.broken)

    @cached_property
    def cites(self) -> dict[str, list[Citation]]:
        return {item_id: citations(item) for item_id, item in self.items.items()}

    @cached_property
    def cited_by(self) -> dict[str, set[str]]:
        reverse: dict[str, set[str]] = {}
        for item_id, found in self.cites.items():
            for citation in found:
                reverse.setdefault(citation.target, set()).add(item_id)
        return reverse

    @cached_property
    def fingerprints(self) -> dict[str, str]:
        return {item_id: fingerprint(item) for item_id, item in self.items.items()}

    def targets(self, item_id: str) -> list[str]:
        """Distinct cited IDs, in file order."""
        return list(dict.fromkeys(c.target for c in self.cites.get(item_id, [])))

    def downstream(self, seeds: Iterable[str]) -> set[str]:
        """Everything that cites any seed, directly or transitively; seeds only if reached again."""
        reached: set[str] = set()
        queue = deque(seeds)
        while queue:
            for citer in self.cited_by.get(queue.popleft(), ()):
                if citer not in reached:
                    reached.add(citer)
                    queue.append(citer)
        return reached

    def downstream_tree(self, item_id: str) -> list[Branch]:
        """Citers of `item_id`, each with its own citers, depth first in ID order. An item reached
        twice keeps its citers at its first place only, so the tree has at most one full entry per
        item and cycles end."""
        seen = {item_id}

        def grow(target: str) -> list[Branch]:
            branches: list[Branch] = []
            for citer in sorted(self.cited_by.get(target, ())):
                if citer in seen:
                    branches.append(Branch(citer, [], shown_above=True))
                else:
                    seen.add(citer)
                    branches.append(Branch(citer, grow(citer)))
            return branches

        return grow(item_id)

    def claim(self, item_id: str) -> Claim | None:
        item = self.items.get(item_id)
        return item.data if item is not None and isinstance(item.data, Claim) else None
