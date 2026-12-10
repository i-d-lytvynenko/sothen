"""Help text generated from the models and issue codes, so the reference cannot drift from the
code. `ledger new TYPE --help` shows the fields; `ledger check --help` shows the issue codes."""

import inspect
import types
from enum import StrEnum
from typing import Annotated, get_args, get_origin

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from claim_ledger.fingerprint import BASIS_EXCLUDED, MEANING_FIELDS
from claim_ledger.issues import SPEC, Severity
from claim_ledger.model import (
    BASIS_TYPES,
    DIRECTORY,
    MODEL_OF,
    PREFIX,
    STRENGTH,
    Claim,
    Criterion,
    Evidence,
    ItemType,
    OpenCheck,
    Option,
)

# Lists of nested models described after the item's own fields.
_NESTED: dict[ItemType, list[tuple[str, type[BaseModel]]]] = {
    ItemType.SOURCE: [],
    ItemType.CLAIM: [],
    ItemType.QUESTION: [
        ("options", Option),
        ("criteria", Criterion),
        ("evidence", Evidence),
        ("open_checks", OpenCheck),
    ],
}


def _enums(annotation: object) -> list[type[StrEnum]]:
    if isinstance(annotation, type) and issubclass(annotation, StrEnum):
        return [annotation]
    origin = get_origin(annotation)
    if origin is Annotated:
        return _enums(get_args(annotation)[0])
    if origin is types.UnionType:
        return [e for arg in get_args(annotation) for e in _enums(arg)]
    return []


def _doc(text: str | None) -> str:
    return inspect.cleandoc(text or "")


def _one_line(text: str | None) -> str:
    return " ".join(_doc(text).split())


# Text already shown on this page, by field name and description, mapped to where it was shown.
_Seen = dict[tuple[str, str], str]


def _field_line(name: str, info: FieldInfo, seen: _Seen, where: str) -> str:
    facts: list[str] = []
    if info.is_required():
        facts.append("required")
    values = [m.value for e in _enums(info.annotation) for m in e]
    if values:
        facts.append(" | ".join(values))
    default = info.get_default()
    if isinstance(default, StrEnum):
        facts.append(f"default {default.value}")
    shown = f" ({'; '.join(facts)})" if facts else ""
    description = _one_line(info.description)
    first = seen.setdefault((name, description), where)
    text = description if first == where else f"as in {first}."
    return f"- `{name}`{shown}: {text}"


def _fields(model: type[BaseModel], seen: _Seen, where: str) -> list[str]:
    # Required fields first, so a reader filling in a template sees what it cannot leave out.
    ordered = sorted(model.model_fields.items(), key=lambda item: not item[1].is_required())
    return [_field_line(name, info, seen, where) for name, info in ordered]


def documented_models() -> list[type[BaseModel]]:
    """Every model whose fields the reference lists."""
    models: list[type[BaseModel]] = list(MODEL_OF.values())
    models += [m for nested in _NESTED.values() for _, m in nested]
    models += list(BASIS_TYPES)
    return models


def _basis_section(seen: _Seen) -> list[str]:
    order = ", ".join(b.value for b in sorted(STRENGTH, key=lambda b: -STRENGTH[b]))
    lines = [
        "**Basis entries** (each item of `basis`; the first key tells the kind apart).",
        f"A claim takes its strongest entry. Strength, strongest first: {order}.",
        "",
    ]
    for model in BASIS_TYPES:
        key = str(getattr(model, "KEY"))
        lines.append(f"- *`{key}` entry*: {_one_line(model.__doc__)}")
        lines += ["  " + line for line in _fields(model, seen, f"the `{key}` entry")]
    lines.append("")
    return lines


def field_reference(item_type: ItemType) -> str:
    """Every authored field of one item type, its allowed values and what it holds."""
    model = MODEL_OF[item_type]
    seen: _Seen = {}
    lines = [
        f"**{item_type.value.capitalize()}**: `{DIRECTORY[item_type]}/{PREFIX[item_type]}-xxxxx.yml`",
        "",
        _doc(model.__doc__),
        "",
        "**Fields**",
    ]
    lines += _fields(model, seen, f"the {item_type.value} fields")
    lines.append("")
    if model is Claim:
        lines += _basis_section(seen)
    if _NESTED[item_type]:
        lines += ["", "**List items**"]
    for name, nested in _NESTED[item_type]:
        lines.append(f"- *`{name}`*: {_one_line(nested.__doc__)}")
        lines += ["  " + line for line in _fields(nested, seen, f"`{name}`")]
    return "\n".join(lines).rstrip() + "\n"


def check_reference() -> str:
    """The issue codes `check` reports, and which fields count as a change."""
    lines = ["**Issue codes**", ""]
    for severity in Severity:
        for code, spec in SPEC.items():
            if spec.severity is severity:
                lines.append(f"- `{code.value}` ({severity.value}): {spec.meaning}")
    excluded = " and ".join(f"`{f}`" for f in sorted(BASIS_EXCLUDED))
    claim_fields = ", ".join(
        f"`{f}`" + (f" (without each entry's {excluded})" if f == "basis" else "")
        for f in Claim.model_fields
        if f in MEANING_FIELDS[ItemType.CLAIM]
    )
    source_fields = ", ".join(
        f"`{f}`" for f in MODEL_OF[ItemType.SOURCE].model_fields if f in MEANING_FIELDS[ItemType.SOURCE]
    )
    lines += [
        "",
        "**What counts as a change** to a cited item",
        "",
        f"- Claim: {claim_fields}.",
        f"- Source: {source_fields}.",
        "- Runs of whitespace count as one space. Other fields, such as `title` and `recheck_by`, never count.",
        "",
        "Items further from a flagged item, such as a question citing a claim that cites a changed",
        "claim, show as possibly affected in `show` and the viewer, and do not fail `check`.",
        "",
        "Errors fail `check`. Info issues print only with `-v`. An expected issue on one item can be",
        "silenced with an `[[ignore]]` entry in ledger.toml.",
    ]
    return "\n".join(lines) + "\n"

