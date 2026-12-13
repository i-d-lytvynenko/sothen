"""Help text generated from the models and issue codes, so the reference cannot drift from the
code. `sothen new TYPE --help` shows the fields; `sothen check --help` shows the issue codes."""

import inspect
import types
from enum import StrEnum
from typing import Annotated, get_args, get_origin

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from sothen.fingerprint import BASIS_EXCLUDED, MEANING_FIELDS
from sothen.issues import SPEC, CheckOutput, JsonIssue, Severity, Summary
from sothen.model import (
    BASIS_KEYS,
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


def _field_row(name: str, info: FieldInfo, seen: _Seen, where: str) -> str:
    label = f"`{name}` required" if info.is_required() else f"`{name}`"
    description = _one_line(info.description)
    first = seen.setdefault((name, description), where)
    text = description if first == where else f"As in {first}."
    values = [f"`{m.value}`" for e in _enums(info.annotation) for m in e]
    if values:
        default = info.get_default()
        shown = f"; default `{default.value}`" if isinstance(default, StrEnum) else ""
        text = f"One of {', '.join(values)}{shown}. {text}"
    return f"| {label} | {text.replace('|', '\\|')} |"


# Fields go in tables so the names line up in a column of their own.
_TABLE_HEAD = ["| Field | Holds |", "|---|---|"]


def _fields(model: type[BaseModel], seen: _Seen, where: str) -> list[str]:
    """Table rows for the model's fields."""
    # Required fields first, so a reader filling in a template sees what it cannot leave out.
    ordered = sorted(model.model_fields.items(), key=lambda item: not item[1].is_required())
    return [_field_row(name, info, seen, where) for name, info in ordered]


def _part_rows(name: str, model: type[BaseModel], seen: _Seen, where: str) -> list[str]:
    """A heading row for a nested model, then its fields, in a table shared with its siblings."""
    return ["| | |", f"| **{name}** | {_one_line(model.__doc__)} |", *_fields(model, seen, where)]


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
    lines += _TABLE_HEAD
    for model, key in zip(BASIS_TYPES, BASIS_KEYS, strict=True):
        lines += _part_rows(f"{key} entry", model, seen, f"the `{key}` entry")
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
        "",
    ]
    lines += [*_TABLE_HEAD, *_fields(model, seen, f"the {item_type.value} fields")]
    lines.append("")
    if model is Claim:
        lines += _basis_section(seen)
    if _NESTED[item_type]:
        lines += ["", "**List items**", "", *_TABLE_HEAD]
    for name, nested in _NESTED[item_type]:
        lines += _part_rows(f"each of {name}", nested, seen, f"`{name}`")
    return "\n".join(lines).rstrip() + "\n"


_SEVERITY_HEADING = {Severity.ERROR: "Errors", Severity.WARNING: "Warnings", Severity.INFO: "Info"}
_SEVERITY_EFFECT = {
    Severity.ERROR: "Fail `check`.",
    Severity.WARNING: "Print, and do not fail `check`.",
    Severity.INFO: "Print only with `-v`.",
}


def check_reference() -> str:
    """The issue codes `check` reports, and which fields count as a change."""
    lines = ["**Issue codes**", "", "| Code | Means |", "|---|---|"]
    for severity in Severity:
        lines += ["| | |", f"| **{_SEVERITY_HEADING[severity]}** | {_SEVERITY_EFFECT[severity]} |"]
        lines += [
            f"| `{code.value}` | {spec.meaning} |"
            for code, spec in SPEC.items()
            if spec.severity is severity
        ]
    excluded = " and ".join(f"`{f}`" for f in sorted(BASIS_EXCLUDED))
    claim_fields = ", ".join(
        f"`{f}`" + (f" (without each entry's {excluded})" if f == "basis" else "")
        for f in Claim.model_fields
        if f in MEANING_FIELDS[ItemType.CLAIM]
    )
    source_fields = ", ".join(
        f"`{f}`"
        for f in MODEL_OF[ItemType.SOURCE].model_fields
        if f in MEANING_FIELDS[ItemType.SOURCE]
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
        "An expected issue on one item can be silenced with an `[[ignore]]` entry in sothen.toml.",
        "",
        "**Exit codes**",
        "",
        "- 0: no errors. Warnings, such as stale claims, never fail `check`, so time passing does",
        "  not fail an unrelated CI run.",
        "- 1: at least one error.",
        "- 2: nothing was checked: no ledger found, a bad sothen.toml, or bad arguments. The",
        "  message goes to stderr as plain text, also with `--format json`.",
        "",
        "**JSON output** (`--format json`). New keys may be added; existing keys keep their name and meaning.",
        *_json_rows(),
    ]
    return "\n".join(lines) + "\n"


def json_models() -> list[type[BaseModel]]:
    """The models that make up `check --format json`, outermost first."""
    return [CheckOutput, Summary, JsonIssue]


def _json_rows() -> list[str]:
    lines: list[str] = []
    for model in json_models():
        lines += ["", _one_line(model.__doc__), "", "| Key | Holds |", "|---|---|"]
        lines += [
            f"| `{name}` | {_one_line(info.description)} |"
            for name, info in model.model_fields.items()
        ]
    return lines
