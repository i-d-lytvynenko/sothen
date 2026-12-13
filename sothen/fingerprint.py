"""Semantic fingerprints (ADR-0007): sha256 over canonical JSON of an item's meaning fields.
Key order, quoting, whitespace runs, `title` and `recheck_by` do not change it."""

import hashlib
import json

from sothen.model import ItemType, LedgerItem, Question

MEANING_FIELDS: dict[ItemType, frozenset[str]] = {
    ItemType.SOURCE: frozenset(
        {"source_type", "url", "publisher", "channel", "published", "local_copy", "sha256"}
    ),
    ItemType.CLAIM: frozenset(
        {"statement", "status", "superseded_by", "basis", "reasoning", "components"}
    ),
    # Questions are never cited; their fingerprint only dates the last review.
    ItemType.QUESTION: frozenset(Question.model_fields) - {"title"},
}
# Re-fetching a page updates these without changing what the entry says.
BASIS_EXCLUDED = frozenset({"accessed", "fetched_via"})


def _normalize(value: object) -> object:
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, dict):
        return {str(k): _normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    return value


def fingerprint(item: LedgerItem) -> str:
    data = item.data.model_dump(
        mode="json",
        include=set(MEANING_FIELDS[item.type]),
        exclude_none=True,
        exclude_defaults=True,
    )
    basis = data.get("basis")
    if isinstance(basis, list):
        data["basis"] = [
            {k: v for k, v in entry.items() if k not in BASIS_EXCLUDED}
            for entry in basis
            if isinstance(entry, dict)
        ]
    canonical = json.dumps(
        _normalize(data), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]
