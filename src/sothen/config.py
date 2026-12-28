"""Find the ledger and read `sothen.toml` (q-gmv72, q-btvai). No ledger code runs."""

import calendar
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, PositiveInt, ValidationError

from sothen.issues import Code
from sothen.model import LONG_STATEMENT, Basis, ItemType

LEDGER_DIR = "sothen"
# pytest's default test file names (q-32vsf).
TEST_PATHS = ("test_*.py", "*_test.py")
CONFIG_FILE = "sothen.toml"
STATE_DIR = "state"
# `[recheck]` key for claims with basis `personal`: a person's own statement or test.
PERSONAL_RECHECK = "personal"


class ConfigError(Exception):
    pass


class Unit(StrEnum):
    DAYS = "days"
    WEEKS = "weeks"
    MONTHS = "months"
    YEARS = "years"


@dataclass(frozen=True)
class Duration:
    amount: int
    unit: Unit

    @classmethod
    def parse(cls, text: str) -> "Duration":
        match = re.fullmatch(r"\s*(\d+)\s*(day|week|month|year)s?\s*", text)
        if match is None:
            raise ConfigError(f"bad duration {text!r}: use e.g. '3 months', '1 year', '10 days'")
        return cls(int(match.group(1)), Unit(match.group(2) + "s"))

    def after(self, start: date) -> date:
        match self.unit:
            case Unit.DAYS:
                return date.fromordinal(start.toordinal() + self.amount)
            case Unit.WEEKS:
                return date.fromordinal(start.toordinal() + 7 * self.amount)
            case Unit.MONTHS:
                return _add_months(start, self.amount)
            case Unit.YEARS:
                return _add_months(start, 12 * self.amount)


def _add_months(start: date, months: int) -> date:
    index = start.month - 1 + months
    year, month = start.year + index // 12, index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class Ignore:
    item: str
    code: Code


@dataclass(frozen=True)
class Config:
    root: Path
    can_rule_out: frozenset[Basis] = frozenset({Basis.OFFICIAL, Basis.OBSERVED})
    weak: frozenset[Basis] = frozenset({Basis.SECONDARY, Basis.ASSERTED})
    channels: frozenset[str] = frozenset()
    recheck: dict[str, Duration] = field(default_factory=dict[str, Duration])
    long_statement: int = LONG_STATEMENT
    test_paths: tuple[str, ...] = TEST_PATHS
    ignores: tuple[Ignore, ...] = ()
    required: dict[ItemType, tuple[str, ...]] = field(
        default_factory=dict[ItemType, tuple[str, ...]]
    )

    def recheck_after(self, channel: str | None) -> Duration | None:
        if channel is not None and channel in self.recheck:
            return self.recheck[channel]
        return self.recheck.get("default")

    @property
    def personal_recheck(self) -> Duration | None:
        return self.recheck.get(PERSONAL_RECHECK)


# ---- file schema ----


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _BasisSection(_Strict):
    can_rule_out: list[Basis] | None = None
    weak: list[Basis] | None = None


class _VocabSection(_Strict):
    channel: list[str] = []


class _IgnoreEntry(_Strict):
    item: str
    code: str


class _ConfigFile(_Strict):
    long_statement: PositiveInt = LONG_STATEMENT
    test_paths: list[str] = list(TEST_PATHS)
    basis: _BasisSection = _BasisSection()
    vocab: _VocabSection = _VocabSection()
    recheck: dict[str, str] = {}
    required: dict[str, list[str]] = {}
    ignore: list[_IgnoreEntry] = []


def find_root(start: Path) -> Path | None:
    """The nearest `sothen/` directory holding a `sothen.toml`, walking up from `start`."""
    for directory in [start, *start.parents]:
        candidate = directory / LEDGER_DIR
        if (candidate / CONFIG_FILE).is_file():
            return candidate
    return None


def _enum_value[E: StrEnum](enum: type[E], value: str, what: str) -> E:
    try:
        return enum(value)
    except ValueError:
        raise ConfigError(
            f"unknown {what} {value!r}; one of: {', '.join(e.value for e in enum)}"
        ) from None


def load_config(root: Path) -> Config:
    path = root / CONFIG_FILE
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"{path}: {error}") from error
    try:
        parsed = _ConfigFile.model_validate(raw)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise ConfigError(f"{path}: {problems}") from error
    required = {
        _enum_value(ItemType, type_name, "item type in [required]"): tuple(fields)
        for type_name, fields in parsed.required.items()
    }
    base = Config(root=root)
    return Config(
        root=root,
        can_rule_out=frozenset(parsed.basis.can_rule_out)
        if parsed.basis.can_rule_out is not None
        else base.can_rule_out,
        weak=frozenset(parsed.basis.weak) if parsed.basis.weak is not None else base.weak,
        channels=frozenset(parsed.vocab.channel),
        recheck={key: Duration.parse(value) for key, value in parsed.recheck.items()},
        long_statement=parsed.long_statement,
        test_paths=tuple(parsed.test_paths),
        ignores=tuple(
            Ignore(entry.item, _enum_value(Code, entry.code, "issue code in [[ignore]]"))
            for entry in parsed.ignore
        ),
        required=required,
    )


def config_template() -> str:
    return f"""# `check` warns on claim statements longer than this many characters.
long_statement = {LONG_STATEMENT}

# Test files, matched from the end of a code entry's path, so `test_*.py` matches in any folder.
# `check` warns when a claim with snapshot_of cites one. Set these to your language's test files.
test_paths = [{", ".join(f'"{p}"' for p in TEST_PATHS)}]

[basis]
# Bases whose rules_out evidence may eliminate an option, and bases counted as weak.
can_rule_out = ["official", "observed"]
weak = ["secondary", "asserted"]

[vocab]
# Allowed `channel` values; empty allows any.
channel = []

[recheck]
# Default recheck_by offsets used by `sothen new claim --channel ...`.
default = "6 months"
# price_list = "3 months"
# Claims with basis personal (a person's own statement or test): `check` warns when one has no recheck_by.
personal = "1 year"

# [required]
# Extra required fields per item type.
# claim = ["reproduce"]

# [[ignore]]
# An expected issue on one item; codes are listed in `sothen check --help`.
# item = "clm-xxxxx"
# code = "long-statement"
"""


_TABLE_HEADER = re.compile(r"\s*\[")
_IGNORE_HEADER = re.compile(r"\s*\[\[\s*ignore\s*\]\]\s*(#.*)?")


def _entry_end(lines: list[str], start: int) -> int:
    """The line after the `[[ignore]]` table that starts at `start`: it runs to the next table
    header or blank line, so a comment above the next table stays with that table."""
    end = start + 1
    while end < len(lines) and lines[end].strip() and not _TABLE_HEADER.match(lines[end]):
        end += 1
    return end


def without_ignores(text: str, item_ids: set[str]) -> str:
    """`sothen.toml` text with the `[[ignore]]` tables that name these items cut out, the rest
    left as written. Raises ConfigError when the entries are not plain tables it can cut."""
    lines = text.splitlines(keepends=True)
    kept: list[str] = []
    index = 0
    while index < len(lines):
        if not _IGNORE_HEADER.fullmatch(lines[index].rstrip("\r\n")):
            kept.append(lines[index])
            index += 1
            continue
        end = _entry_end(lines, index)
        try:
            entry = tomllib.loads("".join(lines[index + 1 : end]))
        except tomllib.TOMLDecodeError:
            entry = {}
        if entry.get("item") not in item_ids:
            kept.extend(lines[index:end])
        elif end < len(lines) and not lines[end].strip() and (not kept or not kept[-1].strip()):
            end += 1  # no double blank line where the table was
        index = end
    result = "".join(kept)
    before, after = tomllib.loads(text), tomllib.loads(result)
    before["ignore"] = [e for e in before.get("ignore", []) if e.get("item") not in item_ids]
    if not before["ignore"]:
        del before["ignore"]
    if before != after:
        raise ConfigError(
            f"could not remove the [[ignore]] entries for {', '.join(sorted(item_ids))} from"
            f" {CONFIG_FILE}; remove them by hand"
        )
    return result
