"""`sothen set`: change fields of existing items in place (q-fpsyj). Edits go through
ruamel.yaml's round-trip mode, which keeps the rest of the file as it was (clm-ucmpv)."""

import io
import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from pathlib import Path
from types import UnionType
from typing import Any, get_args, get_origin

import yaml
from pydantic import BaseModel, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError as RuamelError
from ruamel.yaml.representer import RoundTripRepresenter
from ruamel.yaml.scalarstring import (
    DoubleQuotedScalarString,
    FoldedScalarString,
    LiteralScalarString,
    SingleQuotedScalarString,
)

from sothen.config import Config
from sothen.graph import Snapshot
from sothen.issues import Code, Issue, Severity
from sothen.model import (
    BASIS_KEYS,
    BASIS_TYPES,
    DIRECTORY,
    MODEL_OF,
    BasisEntry,
    LedgerItem,
    item_type_of,
)
from sothen.rules import assess
from sothen.store import atomic_write, load, read_text, schema_issues, strip_type

# Folded blocks in the ledger wrap at this column.
WIDTH = 100
# Columns that each list level adds before an entry's keys: "  - ".
LIST_INDENT = 4


class EditError(Exception):
    """An edit that cannot be applied; nothing was written."""


class InvalidResultError(Exception):
    """The edited items would fail; nothing was written."""

    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("; ".join(i.message for i in issues))
        self.issues = issues


class Action(StrEnum):
    ASSIGN = "assign"
    ADD = "add"
    REMOVE = "remove"


@dataclass(frozen=True)
class Segment:
    name: str
    selector: tuple[tuple[str, str], ...] | None = None
    """Field values that pick one entry of the list `name`."""

    def __str__(self) -> str:
        if self.selector is None:
            return self.name
        return f"{self.name}[{','.join(f'{k}={v}' for k, v in self.selector)}]"


_SEGMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[([^\]]*)\])?")
_EXAMPLE = "evidence[claim=clm-x,option=y]"
# A comma starts the next FIELD=VALUE only when a field name and = follow it, so a value such as
# an open check's text can hold commas without quoting.
_PAIR_BREAK = re.compile(r",(?=\s*[A-Za-z_][A-Za-z0-9_]*\s*=)")


def parse_path(text: str) -> list[Segment]:
    segments: list[Segment] = []
    position = 0
    while True:
        match = _SEGMENT.match(text, position)
        if match is None:
            raise EditError(f"{text}: expected a field name at column {position + 1}")
        name, inside = match.group(1), match.group(2)
        selector: tuple[tuple[str, str], ...] | None = None
        if inside is not None:
            if inside.strip().lstrip("-").isdigit():
                raise EditError(
                    f"{text}: pick a list entry by its fields, not by its index, such as {_EXAMPLE}"
                )
            pairs: list[tuple[str, str]] = []
            for part in _PAIR_BREAK.split(inside):
                key, equals, value = part.partition("=")
                if not equals or not key.strip():
                    raise EditError(f"{text}: write each part of [...] as FIELD=VALUE")
                pairs.append((key.strip(), value.strip()))
            selector = tuple(pairs)
        segments.append(Segment(name, selector))
        position = match.end()
        if position == len(text):
            return segments
        if text[position] != ".":
            raise EditError(f"{text}: expected . or [ at column {position + 1}")
        position += 1


def split_assignment(text: str) -> tuple[str, str]:
    """PATH=VALUE at the first `=` outside brackets."""
    depth = 0
    for index, char in enumerate(text):
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        elif char == "=" and depth == 0:
            return text[:index], text[index + 1 :]
    raise EditError(f"{text}: expected FIELD=VALUE")


@dataclass(frozen=True)
class Edit:
    action: Action
    path: list[Segment]
    value: str | None = None
    fields: tuple[tuple[str, str], ...] = ()
    """The new entry's fields, for `add`."""


def parse_edits(assignments: list[str], add: str | None, removes: list[str]) -> list[Edit]:
    edits = [Edit(Action.REMOVE, parse_path(r)) for r in removes]
    pairs = [split_assignment(a) for a in assignments]
    if add is not None:
        if not pairs:
            raise EditError(f"--add {add} needs the new entry's fields as FIELD=VALUE")
        for key, _ in pairs:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                raise EditError(f"{key}: an entry's field is a plain name")
        edits.append(Edit(Action.ADD, parse_path(add), fields=tuple(pairs)))
    else:
        edits.extend(Edit(Action.ASSIGN, parse_path(p), value) for p, value in pairs)
    if not edits:
        raise EditError("give FIELD=VALUE, --add or --remove")
    return edits


# ---- types of fields ----


def _entry_model(annotation: object, entry: object) -> type[BaseModel] | None:
    """The model of one entry of a list with element type `annotation`."""
    if annotation is BasisEntry:
        if isinstance(entry, dict):
            for key, model in zip(BASIS_KEYS, BASIS_TYPES, strict=True):
                if key in entry:
                    return model
        return None
    inner = strip_type(annotation)
    return inner if isinstance(inner, type) and issubclass(inner, BaseModel) else None


def _field_type(model: type[BaseModel] | None, name: str) -> object:
    if model is None or name not in model.model_fields:
        return None
    return model.model_fields[name].annotation


def _list_element(annotation: object) -> object | None:
    inner = strip_type(annotation)
    if get_origin(inner) is list:
        return get_args(inner)[0]
    return None


def _coerce(annotation: object, text: str) -> object:
    """The value to store for `text`; pydantic judges it after."""
    inner = strip_type(annotation)
    if inner is date:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return text
    if inner is bool and text in ("true", "false"):
        return text == "true"
    element = _list_element(annotation)
    if element is not None and strip_type(element) is str:
        return [part.strip() for part in text.split(",") if part.strip()]
    if isinstance(inner, UnionType) and any(get_origin(a) is list for a in get_args(inner)):
        # an evidence entry's option: one ID or several
        parts = [part.strip() for part in text.split(",")]
        return parts if len(parts) > 1 else text
    return text


# ---- writing values in the ledger's layout ----


def _misread(text: str) -> bool:
    """Whether PyYAML, which sothen reads with, would load `text` written plain as other text."""
    try:
        return yaml.safe_load(f"k: {text}") != {"k": text}
    except yaml.YAMLError:
        return True


def _fold_points(text: str, start: int, kept: list[int] | None = None) -> list[int]:
    """Spaces to break `text` at so that lines indented by `start` fit in WIDTH. `kept` are
    breaks to keep from the text before the edit; wrapping starts after the last of them."""
    points = list(kept or [])
    line_start = points[-1] + 1 if points else 0
    last_space: int | None = None
    for index, char in enumerate(text):
        if index < line_start:
            continue
        # A break at a space next to another space would change the text.
        inside = 0 < index < len(text) - 1
        if char == " " and inside and text[index - 1] != " " and text[index + 1] != " ":
            last_space = index
        if start + index - line_start >= WIDTH and last_space is not None:
            points.append(last_space)
            line_start = last_space + 1
            last_space = None
    return points


def _folded(text: str, column: int, old: object = None) -> FoldedScalarString:
    kept: list[int] = []
    if isinstance(old, FoldedScalarString):
        # Lines before the first changed character stay as they were.
        same = next(
            (i for i, (a, b) in enumerate(zip(old, text, strict=False)) if a != b),
            min(len(old), len(text)),
        )
        positions: list[int] = getattr(old, "fold_pos", [])
        kept = [i for i in positions if i < same]
    folded = FoldedScalarString(text)
    folded.fold_pos = _fold_points(text, column + 2, kept)
    return folded


def styled(text: str, key: str, column: int, old: object = None) -> object:
    """`text` in the style of the value it replaces, so the diff shows only the change. A new
    value is plain when its line fits in WIDTH, else a folded block."""
    if isinstance(old, str) and not old:
        old = None  # a template's empty value sets no style
    if "\n" in text:
        return LiteralScalarString(text)
    foldable = text == text.strip() and bool(text)
    if isinstance(old, FoldedScalarString) and foldable:
        return _folded(text, column, old)
    if isinstance(old, SingleQuotedScalarString | DoubleQuotedScalarString):
        return type(old)(text)
    one_line = isinstance(old, str) and not isinstance(old, LiteralScalarString)
    if not one_line and foldable and column + len(key) + 2 + len(text) > WIDTH:
        return _folded(text, column)
    return SingleQuotedScalarString(text) if _misread(text) else text


def _stored(value: object, key: str, column: int, old: object = None) -> object:
    if isinstance(value, str):
        if isinstance(old, str) and str(old) == value:
            return old
        return styled(value, key, column, old)
    if isinstance(value, list):
        items: list[object] = value
        if any(_misread(i) for i in items if isinstance(i, str)):
            seq = CommentedSeq(
                SingleQuotedScalarString(i) if isinstance(i, str) and _misread(i) else i
                for i in items
            )
        else:
            seq = CommentedSeq(items)
        seq.fa.set_flow_style()
        return seq
    return value


def _insert(mapping: CommentedMap, model: type[BaseModel] | None, key: str, value: object) -> None:
    """Set `key`, putting a new key where the model's field order puts it."""
    if key in mapping:
        # Assigning over a quoted value would keep its quotes, so the key is put back new,
        # with its comment.
        position = list(mapping).index(key)
        comment = mapping.ca.items.get(key)
        del mapping[key]
        mapping.insert(position, key, value)
        if comment is not None:
            mapping.ca.items[key] = comment
        return
    if model is None or key not in model.model_fields:
        mapping[key] = value
        return
    order = list(model.model_fields)
    later = set(order[order.index(key) + 1 :])
    position = next((i for i, k in enumerate(mapping) if k in later), len(mapping))
    mapping.insert(position, key, value)


# ---- applying edits ----


@dataclass
class _Place:
    mapping: CommentedMap
    model: type[BaseModel] | None
    column: int
    where: str


def _pick(seq: CommentedSeq, segment: Segment, where: str) -> int:
    assert segment.selector is not None

    def matches(entry: object) -> bool:
        if not isinstance(entry, dict):
            return False
        for key, wanted in segment.selector or ():
            value = entry.get(key)
            if isinstance(value, list):
                held = {str(v) for v in value}
                if not all(part.strip() in held for part in wanted.split(",")):
                    return False
            elif value is None or str(value) != wanted:
                return False
        return True

    found = [i for i, entry in enumerate(seq) if matches(entry)]
    if len(found) == 1:
        return found[0]
    picked = ",".join(f"{k}={v}" for k, v in segment.selector)
    if not found:
        raise EditError(f"{where}: no entry in {segment.name} has {picked}")
    entries = [seq[i] for i in found]
    keys = sorted({k for e in entries for k in e if len({str(x.get(k)) for x in entries}) > 1})
    hint = f"; add {' or '.join(keys)} to tell them apart" if keys else ""
    raise EditError(f"{where}: {len(found)} entries in {segment.name} have {picked}{hint}")


def _walk(
    root: CommentedMap, model: type[BaseModel], path: list[Segment]
) -> tuple[_Place, Segment]:
    """The mapping that holds the path's last segment."""
    place = _Place(root, model, 0, "")
    for segment in path[:-1]:
        place = _enter(place, segment)
    return place, path[-1]


def _enter(place: _Place, segment: Segment) -> _Place:
    where = f"{place.where}.{segment}" if place.where else str(segment)
    value = place.mapping.get(segment.name)
    annotation = _field_type(place.model, segment.name)
    if segment.selector is None:
        if isinstance(value, list):
            raise EditError(f"{where} is a list; pick an entry by its fields, such as {_EXAMPLE}")
        raise EditError(f"{where}: no fields inside it to change")
    if not isinstance(value, CommentedSeq):
        raise EditError(f"{where}: the item has no list {segment.name}")
    entry = value[_pick(value, segment, where)]
    if not isinstance(entry, CommentedMap):
        raise EditError(f"{where}: the entry is not a mapping")
    element = _list_element(annotation)
    return _Place(entry, _entry_model(element, entry), place.column + LIST_INDENT, where)


def _assign(root: CommentedMap, model: type[BaseModel], edit: Edit) -> None:
    place, last = _walk(root, model, edit.path)
    assert edit.value is not None
    annotation = _field_type(place.model, last.name)
    element = _list_element(annotation)
    if last.selector is not None or (element is not None and strip_type(element) is not str):
        raise EditError(
            f"{_joined(edit.path)}: change an entry's fields, such as {_EXAMPLE}.note=..., "
            "or add and remove entries with --add and --remove"
        )
    value = _coerce(annotation, edit.value)
    old = place.mapping.get(last.name)
    _insert(place.mapping, place.model, last.name, _stored(value, last.name, place.column, old))


def _add(root: CommentedMap, model: type[BaseModel], edit: Edit) -> None:
    place, last = _walk(root, model, edit.path)
    if last.selector is not None:
        raise EditError(f"--add {_joined(edit.path)}: name the list, such as --add evidence")
    annotation = _field_type(place.model, last.name)
    element = _list_element(annotation)
    if element is None or strip_type(element) is str:
        raise EditError(
            f"--add {_joined(edit.path)}: not a list of entries; "
            f"set a list of IDs whole, such as {last.name}=clm-a,clm-b"
        )
    seq = place.mapping.get(last.name)
    if not isinstance(seq, CommentedSeq):
        seq = CommentedSeq()
        _insert(place.mapping, place.model, last.name, seq)
    if seq.fa.flow_style():
        seq.fa.set_block_style()
    names = [k for k, _ in edit.fields]
    entry_model = _entry_model(element, dict.fromkeys(names))
    # Follow the key order of the entries already there.
    order = [
        *(list(seq[-1]) if seq and isinstance(seq[-1], dict) else []),
        *(entry_model.model_fields if entry_model else []),
    ]
    rank = {k: i for i, k in reversed(list(enumerate(order)))}
    entry = CommentedMap()
    column = place.column + LIST_INDENT
    for key, text in sorted(edit.fields, key=lambda f: rank.get(f[0], len(rank))):
        if key in entry:
            raise EditError(f"--add {last.name}: {key} given twice")
        value = _coerce(_field_type(entry_model, key), text)
        entry[key] = _stored(value, key, column)
    seq.append(entry)


def _remove(root: CommentedMap, model: type[BaseModel], edit: Edit) -> None:
    place, last = _walk(root, model, edit.path)
    where = _joined(edit.path)
    if last.selector is None:
        if last.name not in place.mapping:
            raise EditError(f"--remove {where}: the item has no field {last.name}")
        del place.mapping[last.name]
        return
    seq = place.mapping.get(last.name)
    if not isinstance(seq, CommentedSeq):
        raise EditError(f"--remove {where}: the item has no list {last.name}")
    del seq[_pick(seq, last, where)]


def _joined(path: list[Segment]) -> str:
    return ".".join(str(s) for s in path)


APPLY = {Action.ASSIGN: _assign, Action.ADD: _add, Action.REMOVE: _remove}


# ---- reading and writing files ----


def _yaml() -> YAML:
    handler = YAML()
    handler.preserve_quotes = True
    handler.width = 4096
    handler.indent(mapping=2, sequence=4, offset=2)

    def null(representer: RoundTripRepresenter, _: None) -> Any:
        return representer.represent_scalar("tag:yaml.org,2002:null", "null")

    handler.representer.add_representer(type(None), null)
    return handler


def plain(value: object) -> object:
    """ruamel's nodes as the dicts, lists and scalars PyYAML loads."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, str):
        return str(value)
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    return value


@dataclass(frozen=True)
class Edited:
    item_id: str
    path: Path
    text: str
    # None when the result fails the schema, as a template still being filled does.
    item: LedgerItem | None
    schema: list[Issue]


def _edit_one(root: Path, item_id: str, edits: list[Edit]) -> Edited:
    item_type = item_type_of(item_id)
    if item_type is None:
        raise EditError(f"not an item ID: {item_id}")
    relative = Path(DIRECTORY[item_type]) / f"{item_id}.yml"
    path = root / relative
    if not path.is_file():
        raise EditError(f"no such item: {item_id}")
    handler = _yaml()
    try:
        tree = handler.load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, RuamelError) as error:
        raise EditError(
            f"{item_id}: cannot read its file: {' '.join(str(error).split())}"
        ) from None
    if not isinstance(tree, CommentedMap):
        raise EditError(f"{item_id}: its file is not a YAML mapping")
    model = MODEL_OF[item_type]
    for edit in edits:
        try:
            APPLY[edit.action](tree, model, edit)
        except EditError as error:
            raise EditError(f"{item_id}: {error}") from None
    intended = plain(tree)
    item: LedgerItem | None = None
    schema: list[Issue] = []
    try:
        item = LedgerItem(item_id, item_type, relative, model.model_validate(intended))
    except ValidationError as error:
        schema = schema_issues(item_id, model, error, relative)
    out = io.StringIO()
    handler.dump(tree, out)
    text = out.getvalue()
    # sothen reads with PyYAML, which differs from ruamel on some plain scalars.
    if read_text(text) != intended:
        raise EditError(f"{item_id}: the written file would read back differently; edit it by hand")
    return Edited(item_id, path, text, item, schema)


# Errors that an edit raises on the way and `sothen clear` settles after it.
CLEARED_AFTER = frozenset({Code.STALE_ACCEPT, Code.CITES_CHANGED})


def _errors(snapshot: Snapshot, config: Config, today: date, ids: set[str]) -> list[Issue]:
    report = assess(snapshot, config, today).report
    return [
        i
        for i in report.issues
        if i.item in ids and i.severity is Severity.ERROR and i.code not in CLEARED_AFTER
    ]


def _key(issue: Issue) -> tuple[str | None, Code, str | None]:
    """Most errors are counted by code, since messages name list positions that an edit can
    shift. Schema errors share one code, so the message, which names the field, tells them
    apart: an edit that fills one field of a template and breaks another adds an error."""
    return (issue.item, issue.code, issue.message if issue.code is Code.SCHEMA else None)


def set_fields(config: Config, item_ids: list[str], edits: list[Edit], today: date) -> list[Path]:
    """Apply `edits` to each item and write them all, or write nothing if any edit fails or
    leaves an item with an error it did not have."""
    ids = list(dict.fromkeys(item_ids))
    edited = [_edit_one(config.root, item_id, edits) for item_id in ids]
    loaded = load(config.root)
    before = _errors(Snapshot.from_loaded(loaded), config, today, set(ids))
    items = {i: item for i, item in loaded.items.items() if i not in ids}
    items.update({e.item_id: e.item for e in edited if e.item is not None})
    after_loaded = replace(
        loaded,
        items=items,
        issues=[i for i in loaded.issues if i.item not in ids]
        + [i for e in edited for i in e.schema],
        broken=(loaded.broken - set(ids)) | {e.item_id for e in edited if e.item is None},
    )
    after = _errors(Snapshot.from_loaded(after_loaded), config, today, set(ids))
    allowed = Counter(_key(i) for i in before)
    new: list[Issue] = []
    for issue in after:
        key = _key(issue)
        if allowed[key] > 0:
            allowed[key] -= 1
        else:
            new.append(issue)
    if new:
        raise InvalidResultError(new)
    for entry in edited:
        atomic_write(entry.path, entry.text)
    return [e.path for e in edited]
