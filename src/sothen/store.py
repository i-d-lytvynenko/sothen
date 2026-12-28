"""File I/O. Item files are created here; only `sothen set` rewrites them (q-fpsyj), and what
the tool records about items goes to `state/<id>.yml` (q-a6r5x)."""

import hashlib
import os
import secrets
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from types import NoneType
from typing import Annotated, Any, get_args, get_origin

import yaml
from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from sothen.config import CONFIG_FILE, STATE_DIR, Config
from sothen.issues import Code, Issue
from sothen.model import (
    BASIS_KEYS,
    BASIS_TYPES,
    DIRECTORY,
    ID_ALPHABET,
    ID_LENGTH,
    MODEL_OF,
    PREFIX,
    Claim,
    ItemState,
    ItemType,
    LedgerItem,
    Mode,
    item_type_of,
)

_BaseLoader: type[yaml.SafeLoader] = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _Loader(_BaseLoader):
    pass


def _construct_mapping(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict[Any, Any]:
    loader.flatten_mapping(node)
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key {key!r}", key_node.start_mark
            )
        seen.add(key)
    return loader.construct_mapping(node, deep=True)


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


@dataclass
class Loaded:
    items: dict[str, LedgerItem] = field(default_factory=dict[str, LedgerItem])
    states: dict[str, ItemState] = field(default_factory=dict[str, ItemState])
    issues: list[Issue] = field(default_factory=list[Issue])
    # IDs whose file exists but failed to load; references to them are not "unknown".
    broken: set[str] = field(default_factory=set[str])


def read_text(text: str) -> object:
    """YAML as sothen reads it: PyYAML, with duplicate keys an error."""
    return yaml.load(text, Loader=_Loader)


def _read_yaml(path: Path) -> tuple[object, str | None]:
    try:
        return read_text(path.read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        return None, " ".join(str(error).split())


def _error_path(loc: tuple[int | str, ...]) -> str:
    parts: list[str] = []
    previous: int | str | None = None
    for part in loc:
        if isinstance(part, int):
            parts.append(f"[{part}]")
        elif isinstance(previous, int) and part in BASIS_KEYS and parts[:1] == ["basis"]:
            pass  # union tag inserted by pydantic, not a field
        else:
            parts.append(("." if parts else "") + part)
        previous = part
    return "".join(parts)


def strip_type(annotation: object) -> object:
    """The type inside Annotated and `X | None`."""
    while True:
        if get_origin(annotation) is Annotated:
            annotation = get_args(annotation)[0]
        elif NoneType in get_args(annotation):
            # `X | None`: a UnionType, or a typing.Union when X is Annotated
            args = [a for a in get_args(annotation) if a is not NoneType]
            if len(args) != 1:
                return annotation
            annotation = args[0]
        else:
            return annotation


def _model_at(model: type[BaseModel], loc: tuple[int | str, ...]) -> type[BaseModel] | None:
    """The model of the entry at `loc` inside `model`, or None if the path leaves the models."""
    current: object = model
    for part in loc:
        current = strip_type(current)
        if isinstance(part, int):
            if get_origin(current) is not list:
                return None
            current = get_args(current)[0]
        elif isinstance(current, type) and issubclass(current, BaseModel):
            field_info = current.model_fields.get(part)
            if field_info is None:
                return None
            current = field_info.annotation
        else:
            # pydantic puts the union tag of a basis entry in the path
            current = dict(zip(BASIS_KEYS, BASIS_TYPES, strict=True)).get(part)
            if current is None:
                return None
    current = strip_type(current)
    return current if isinstance(current, type) and issubclass(current, BaseModel) else None


def _unknown_field_hint(model: type[BaseModel], loc: tuple[int | str, ...]) -> str | None:
    owner = _model_at(model, loc[:-1])
    if owner is None:
        return None
    fields = ", ".join(owner.model_fields)
    names = [n for n in loc[:-1] if isinstance(n, str)]
    if not names:
        return f"unknown field: this file takes {fields}"
    if names[-1] in BASIS_KEYS:
        return f"unknown field: a {names[-1]} entry takes {fields}"
    return f"unknown field: each entry in {names[-1]} takes {fields}"


def _error_hint(model: type[BaseModel], error: ErrorDetails) -> str | None:
    value = error.get("input")
    match error["type"]:
        case "string_type" if value is not None:
            return "quote the value, e.g. '1.90' or 'no'"
        case "date_type" | "date_from_datetime_inexact" | "date_from_datetime_parsing":
            return "write a date as YYYY-MM-DD"
        case "extra_forbidden":
            return _unknown_field_hint(model, error["loc"])
        case "enum" if isinstance(value, bool):
            return "quote the value"
        case _:
            return None


def schema_issues(
    item_id: str, model: type[BaseModel], error: ValidationError, path: Path | None = None
) -> list[Issue]:
    issues: list[Issue] = []
    for detail in error.errors():
        where = _error_path(detail["loc"])
        shown = detail.get("input")
        got = "" if detail["type"] == "missing" else f" (got {shown!r})"
        if isinstance(shown, dict | list):
            got = ""
        issues.append(
            Issue(
                Code.SCHEMA,
                item_id,
                f"{where or 'file'}: {detail['msg'].removeprefix('Value error, ')}{got}",
                _error_hint(model, detail),
                path,
            )
        )
    return issues


def _load_items(root: Path, item_type: ItemType, loaded: Loaded) -> None:
    directory = root / DIRECTORY[item_type]
    if not directory.is_dir():
        return
    model = MODEL_OF[item_type]
    for path in sorted(directory.iterdir()):
        if path.name.startswith(".") or not path.is_file():
            continue
        relative = path.relative_to(root)
        if path.suffix != ".yml":
            loaded.issues.append(
                Issue(Code.STRAY_FILE, None, f"{relative}: not a .yml file", None, path=relative)
            )
            continue
        item_id = path.stem
        if item_type_of(item_id) is not item_type:
            loaded.issues.append(
                Issue(
                    Code.BAD_ID,
                    None,
                    f"{relative}: file name is not a {item_type.value} ID",
                    f"expected {PREFIX[item_type]}- and {ID_LENGTH} characters; mint one with `sothen id {item_type.value}`",
                    relative,
                )
            )
            continue
        raw, parse_error = _read_yaml(path)
        if parse_error is not None or not isinstance(raw, dict):
            loaded.broken.add(item_id)
            loaded.issues.append(
                Issue(
                    Code.PARSE_ERROR, item_id, parse_error or "the file is not a YAML mapping", None
                )
            )
            continue
        try:
            data = model.model_validate(raw)
        except ValidationError as error:
            loaded.broken.add(item_id)
            loaded.issues.extend(schema_issues(item_id, model, error))
            continue
        loaded.items[item_id] = LedgerItem(item_id, item_type, relative, data)


def _load_states(root: Path, loaded: Loaded) -> None:
    directory = root / STATE_DIR
    if not directory.is_dir():
        return
    for path in sorted(directory.glob("*.yml")):
        relative = path.relative_to(root)
        if item_type_of(path.stem) is None:
            loaded.issues.append(
                Issue(
                    Code.BAD_ID,
                    None,
                    f"{relative}: file name is not an item ID",
                    None,
                    path=relative,
                )
            )
            continue
        raw, parse_error = _read_yaml(path)
        if parse_error is not None or not isinstance(raw, dict | None):
            loaded.issues.append(
                Issue(
                    Code.PARSE_ERROR,
                    path.stem,
                    f"{relative}: {parse_error or 'not a YAML mapping'}",
                    None,
                    path=relative,
                )
            )
            continue
        try:
            loaded.states[path.stem] = ItemState.model_validate(raw or {})
        except ValidationError as error:
            loaded.issues.extend(schema_issues(path.stem, ItemState, error, relative))


def load(root: Path) -> Loaded:
    loaded = Loaded()
    for item_type in ItemType:
        _load_items(root, item_type, loaded)
    _load_states(root, loaded)
    return loaded


def version(root: Path) -> str:
    """Changes whenever a ledger file is added, removed or modified."""
    digest = hashlib.sha256()
    directories = [root, *(root / d for d in DIRECTORY.values()), root / STATE_DIR]
    for directory in directories:
        try:
            entries = sorted(os.scandir(directory), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            if entry.is_file():
                stat = entry.stat()
                digest.update(f"{entry.path}\0{stat.st_mtime_ns}\0{stat.st_size}\n".encode())
    return digest.hexdigest()[:16]


# ---- writing ----


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=".tmp-", suffix=".yml", delete=False
    ) as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(handle.name, path)


def _create_exclusive(path: Path, text: str) -> None:
    """Write a new file atomically; fail if it exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=".tmp-", suffix=".yml", delete=False
    ) as handle:
        handle.write(text)
    try:
        os.link(handle.name, path)
    finally:
        os.unlink(handle.name)


def state_path(root: Path, item_id: str) -> Path:
    return root / STATE_DIR / f"{item_id}.yml"


def write_state(root: Path, item_id: str, state: ItemState) -> None:
    path = state_path(root, item_id)
    if state.is_empty():
        path.unlink(missing_ok=True)
        return
    data = state.model_dump(exclude_none=True, exclude_defaults=True)
    atomic_write(path, yaml.safe_dump(data, sort_keys=True, allow_unicode=True))


def mint_ids(root: Path, item_type: ItemType, count: int) -> list[str]:
    directory = root / DIRECTORY[item_type]
    taken = {p.stem for p in directory.glob("*.yml")} if directory.is_dir() else set[str]()
    ids: list[str] = []
    while len(ids) < count:
        candidate = f"{PREFIX[item_type]}-" + "".join(
            secrets.choice(ID_ALPHABET) for _ in range(ID_LENGTH)
        )
        if candidate not in taken:
            taken.add(candidate)
            ids.append(candidate)
    return ids


def template(
    config: Config,
    item_type: ItemType,
    today: date,
    mode: Mode,
    channel: str | None,
    snapshot: str | date | None = None,
) -> str:
    match item_type:
        case ItemType.SOURCE:
            return f"""title: ""
source_type: official
url: ""
publisher: ""
accessed: {today.isoformat()}
"""
        case ItemType.CLAIM:
            if isinstance(snapshot, date):
                when = f"snapshot_of: {snapshot.isoformat()}"
            elif snapshot is not None:
                when = f'snapshot_of: "{snapshot}"'
            else:
                duration = config.recheck_after(channel)
                when = f"recheck_by: {duration.after(today).isoformat() if duration else 'null'}"
            return f'''title: ""
statement: ""
status: active
{when}
basis:
  - url: ""
    publisher: ""
    source_type: official
    channel: "{channel or ""}"
    quote: ""
    accessed: {today.isoformat()}
'''
        case ItemType.QUESTION if mode is Mode.EXPLAIN:
            return """title: ""
question: ""
mode: explain
state: open
options:
  - id: h1
    text: ""
    prior: ""
    moves_if: ""
    outcome: open
evidence: []
notes: null
"""
        case ItemType.QUESTION:
            return """title: ""
question: ""
mode: choose
state: open
options:
  - id: ""
criteria:
  - {id: "", kind: must}
evidence: []
open_checks: []
chosen: null
probability: null
decided_on: null
revisit: null
scope: null
"""


def create_items(
    config: Config,
    item_type: ItemType,
    count: int,
    today: date,
    mode: Mode = Mode.CHOOSE,
    channel: str | None = None,
    snapshot: str | date | None = None,
) -> list[Path]:
    text = template(config, item_type, today, mode, channel, snapshot)
    paths: list[Path] = []
    for item_id in mint_ids(config.root, item_type, count):
        path = config.root / DIRECTORY[item_type] / f"{item_id}.yml"
        _create_exclusive(path, text)
        paths.append(path)
    return paths


def item_path(root: Path, item_id: str) -> Path | None:
    item_type = item_type_of(item_id)
    return None if item_type is None else root / DIRECTORY[item_type] / f"{item_id}.yml"


# Set from the day `new` ran, the recheck settings of that day, or `new claim --snapshot`.
_TEMPLATE_DATES = frozenset({"accessed", "recheck_by", "snapshot_of"})


def _matches_template(value: object, blank: object) -> bool:
    if isinstance(value, dict) and isinstance(blank, dict):
        return value.keys() == blank.keys() and all(
            key in _TEMPLATE_DATES or _matches_template(value[key], blank[key]) for key in value
        )
    if isinstance(value, list) and isinstance(blank, list):
        return len(value) == len(blank) and all(map(_matches_template, value, blank))
    return value == blank


def is_blank_template(config: Config, item_id: str) -> bool:
    """Whether the item's file still holds what `sothen new` wrote, dates aside."""
    item_type = item_type_of(item_id)
    path = item_path(config.root, item_id)
    if item_type is None or path is None:
        return False
    raw, error = _read_yaml(path)
    if error is not None or not isinstance(raw, dict):
        return False
    try:
        mode = Mode(raw.get("mode", Mode.CHOOSE))
    except ValueError:
        return False
    basis = raw.get("basis")
    first = basis[0] if isinstance(basis, list) and basis else None
    channel = first.get("channel") if isinstance(first, dict) else None
    snapshot = raw.get("snapshot_of")
    text = template(
        config,
        item_type,
        date.today(),
        mode,
        channel if isinstance(channel, str) else None,
        snapshot if isinstance(snapshot, str | date) else None,
    )
    return _matches_template(raw, read_text(text))


def _listed(words: list[str]) -> str:
    return ", ".join(words[:-1]) + f" and {words[-1]}"


def dispute_text(claims: list[tuple[str, Claim]]) -> str:
    """An explain question about a conflict: one hypothesis that each claim is wrong, one that
    all hold under different conditions, at equal priors (q-5yz5a)."""
    ids = [claim_id for claim_id, _ in claims]
    both, other = ("both", "the other leaves") if len(claims) == 2 else ("all", "the others leave")
    prior = f"{round(100 / (len(claims) + 1), 1):g}%"

    def hypothesis(option_id: str, text: str) -> dict[str, object]:
        return {"id": option_id, "text": text, "prior": prior, "moves_if": "", "outcome": "open"}

    data: dict[str, object] = {
        "title": "Conflict: " + " vs ".join(claim.title for _, claim in claims),
        "question": f"Which of {_listed(ids)} holds, or do {both} hold under different conditions?",
        "mode": Mode.EXPLAIN.value,
        "state": "open",
        "disputes": ids,
        "options": [
            *(hypothesis(f"{i}-wrong", f"{i} ({claim.title}) is wrong.") for i, claim in claims),
            hypothesis(
                "conditions", f"{both.capitalize()} hold, each under conditions {other} out."
            ),
        ],
        "evidence": [
            {
                "claim": claim_id,
                "option": [f"{other}-wrong" for other in ids if other != claim_id],
                "effect": "supports",
            }
            for claim_id in ids
        ],
        "notes": None,
    }
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def create_dispute(config: Config, claims: list[tuple[str, Claim]]) -> Path:
    [question_id] = mint_ids(config.root, ItemType.QUESTION, 1)
    path = config.root / DIRECTORY[ItemType.QUESTION] / f"{question_id}.yml"
    _create_exclusive(path, dispute_text(claims))
    return path


AGENTS_FILE = "AGENTS.md"
# Only what does not change with sothen's version, since nothing rewrites the file: the rules that
# do change live in `sothen --help`.
AGENTS_TEXT = """# Rules for this ledger

Before a task, run `sothen show` to see whether a past decision covers it. Run `sothen --help`
before editing this folder; it holds the workflow and the rules for every ledger.

## Project rules

Rules of this project that `sothen check` cannot enforce go here. Rules it can enforce, such as
required fields or allowed channels, go in sothen.toml.
"""
# Claude Code reads CLAUDE.md, not AGENTS.md; this keeps the rules in one file.
CLAUDE_TEXT = "@AGENTS.md\n"


def init_ledger(directory: Path, config_text: str) -> Path:
    directory.mkdir(parents=True)
    for name in [*DIRECTORY.values(), STATE_DIR]:
        (directory / name).mkdir()
    (directory / CONFIG_FILE).write_text(config_text, encoding="utf-8")
    (directory / AGENTS_FILE).write_text(AGENTS_TEXT, encoding="utf-8")
    (directory / "CLAUDE.md").write_text(CLAUDE_TEXT, encoding="utf-8")
    return directory
