"""Item schemas. Strings and dates are strict: YAML's silent conversions (`1.90` -> 1.9,
`no` -> False) fail validation instead of reaching the ledger."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, ClassVar

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    PlainValidator,
    Strict,
    Tag,
)


class ItemType(StrEnum):
    SOURCE = "source"
    CLAIM = "claim"
    QUESTION = "question"


PREFIX: dict[ItemType, str] = {
    ItemType.SOURCE: "src",
    ItemType.CLAIM: "clm",
    ItemType.QUESTION: "q",
}
DIRECTORY: dict[ItemType, str] = {
    ItemType.SOURCE: "sources",
    ItemType.CLAIM: "claims",
    ItemType.QUESTION: "questions",
}
# 32 characters: digits and lowercase letters without 0, 1, l, o.
ID_ALPHABET = "23456789abcdefghijkmnpqrstuvwxyz"
ID_LENGTH = 5
_ID_PATTERN = re.compile(rf"^(src|clm|q)-[{ID_ALPHABET}]{{{ID_LENGTH}}}$")
ID_IN_TEXT = re.compile(rf"\b(?:src|clm|q)-[{ID_ALPHABET}]{{{ID_LENGTH}}}\b")


def item_type_of(item_id: str) -> ItemType | None:
    """The type an ID names, or None if it is not a well-formed ID."""
    match = _ID_PATTERN.match(item_id)
    if match is None:
        return None
    prefix = match.group(1)
    return next(t for t, p in PREFIX.items() if p == prefix)


def _iso_date(value: object) -> object:
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return value
    return value


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be empty")
    return value


def _yaml_bool_to_text(value: object) -> object:
    # `outcome: true` loads as a bool; the enum value is the text "true".
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def _option_ref(value: object) -> str | list[str]:
    # One validator for both shapes: a pydantic union would report each branch's error.
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        raise ValueError("must be an option ID or a list of them; quote a number or yes/no")
    ids: list[str] = []
    for entry in value:
        if not isinstance(entry, str):
            raise ValueError(f"option IDs must be text, got {entry!r}; quote it")
        ids.append(entry)
    if not ids:
        raise ValueError("must name at least one option; use null for a fact about the criterion")
    if len(set(ids)) < len(ids):
        raise ValueError("names an option twice")
    return ids


def _disputed_ids(value: list[str]) -> list[str]:
    if len(value) == 1:
        raise ValueError("a conflict needs two or more claims")
    if len(set(value)) < len(value):
        raise ValueError("names a claim twice")
    return value


Str = Annotated[str, Strict()]
Text = Annotated[str, Strict(), AfterValidator(_not_blank)]
Date = Annotated[date, Strict(), BeforeValidator(_iso_date)]

_PARTIAL_DATE = re.compile(r"^\d{4}(-(0[1-9]|1[0-2]))?$")


def _published(value: object) -> date | str:
    """A full date, or the year (and month) when that is all the source shows."""
    if isinstance(value, date):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        raise ValueError(f"quote a year: '{value}'")
    if isinstance(value, str):
        if _PARTIAL_DATE.match(value):
            return value
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError("use YYYY, YYYY-MM or YYYY-MM-DD")


# Sources often show only a year.
PartialDate = Annotated[date | str, PlainValidator(_published)]

_LANGUAGE = re.compile(r"^[a-z]{2}$")


def _language(value: object) -> str:
    # YAML reads Norwegian `no` as false.
    if isinstance(value, bool):
        raise ValueError("quote the code: 'no'" if value is False else "quote the code")
    if isinstance(value, str) and _LANGUAGE.match(value):
        return value
    raise ValueError("use a two-letter ISO 639-1 code in lower case, such as nl")


# A fixed code, so a later tool can group by it.
Language = Annotated[str, PlainValidator(_language)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True)


# ---- derived basis (q-rrcdk) ----


class Basis(StrEnum):
    OFFICIAL = "official"
    SECONDARY = "secondary"
    PERSONAL = "personal"
    OBSERVED = "observed"
    INFERRED = "inferred"
    ASSERTED = "asserted"


# Order for "as weak as its weakest input" and "strongest direct entry"; higher is stronger.
STRENGTH: dict[Basis, int] = {
    Basis.OFFICIAL: 5,
    Basis.OBSERVED: 4,
    Basis.PERSONAL: 3,
    Basis.SECONDARY: 2,
    Basis.INFERRED: 1,
    Basis.ASSERTED: 0,
}


# ---- sources ----


class SourceType(StrEnum):
    OFFICIAL = "official"
    SECONDARY = "secondary"
    OBSERVED = "observed"


class WebSourceType(StrEnum):
    OFFICIAL = "official"
    SECONDARY = "secondary"


class Source(Model):
    """A source many claims cite, or one with a local copy. Claims cite it with a `source:` basis
    entry and keep their own quote. Official and secondary sources need `publisher` and either
    `url` or `local_copy`."""

    title: Text
    """Short name shown next to the ID."""
    source_type: SourceType
    """`official`: the publisher speaks for the fact (a government on its rules, a firm on its own
    prices). `secondary`: anyone else reporting it. `observed`: your own analysis; `url` names the
    script."""
    url: Str | None = None
    """Where the source is."""
    publisher: Str | None = None
    """Who published it."""
    channel: Str | None = None
    """Kind of publication, such as `price_list`. Must be in `[vocab] channel` when that list is
    set."""
    language: Language | None = None
    """Language of the source text: a two-letter ISO 639-1 code, such as `nl`."""
    published: PartialDate | None = None
    """Publication date: `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, quoted."""
    accessed: Date | None = None
    """Date the source was read."""
    fetched_via: Str | None = None
    """The tool or mirror it was fetched through, when not opened at `url` directly."""
    local_copy: Str | None = None
    """Path of a saved copy, relative to sothen/."""
    sha256: Str | None = None
    """Checksum of `local_copy`."""
    notes: Str | None = None
    """Prose about the source."""


# ---- basis entries ----


class UrlBasis(Model):
    """A web source written inline. Derived basis: its `source_type`."""

    KEY: ClassVar[str] = "url"
    url: Text
    """Address of the page or file."""
    publisher: Text
    """Who published it."""
    source_type: WebSourceType
    """`official`: the publisher speaks for the fact. `secondary`: anyone else reporting it."""
    channel: Str | None = None
    """Kind of publication, such as `price_list`. Must be in `[vocab] channel` when that list is
    set."""
    quote: Text
    """The source's words that back the statement, copied exactly."""
    language: Language | None = None
    """Language of the page and quote: a two-letter ISO 639-1 code, such as `nl`."""
    accessed: Date
    """Date the source was read."""
    published: PartialDate | None = None
    """Publication date: `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, quoted."""
    fetched_via: Str | None = None
    """The tool or mirror it was fetched through, when not opened at `url` directly."""
    locator: Str | None = None
    """Where in the source the quote is: page, table, column or query."""


class SourceBasis(Model):
    """A source item. Derived basis: the source's `source_type`."""

    KEY: ClassVar[str] = "source"
    source: Str
    """Source ID."""
    quote: Str | None = None
    """The source's words that back the statement, copied exactly."""
    locator: Str | None = None
    """Where in the source the quote is: page, table, column or query."""


class SaidBasis(Model):
    """A person's own statement, such as a plan or a fact about themselves. Derived basis:
    `personal`."""

    KEY: ClassVar[str] = "said"
    said: Text
    """What the person said, in their words where they exist."""
    said_on: Date
    """Date they said it."""


class TestedBasis(Model):
    """A person's own test, with nothing saved to rerun. Derived basis: `personal`."""

    KEY: ClassVar[str] = "test"
    test: Text
    """What was tried and what happened."""
    done_on: Date
    """Date of the test."""


class ClaimBasis(Model):
    """Another claim. Derived basis: `inferred`, as weak as its weakest input."""

    KEY: ClassVar[str] = "claim"
    claim: Str
    """Claim ID."""
    note: Str | None = None
    """How that claim bears on this one."""


class RunBasis(Model):
    """A run that shows the claim, such as an experiment. Derived basis: `observed`."""

    KEY: ClassVar[str] = "run"
    run: Text
    """Run ID or link."""
    note: Str | None = None
    """What the run shows."""


class DatasetBasis(Model):
    """A dataset that shows the claim. Derived basis: `observed`."""

    KEY: ClassVar[str] = "dataset"
    dataset: Text
    """Dataset name, path or link."""
    note: Str | None = None
    """What in the dataset shows it."""


class ScriptBasis(Model):
    """A script whose output shows the claim. Derived basis: `observed`."""

    KEY: ClassVar[str] = "script"
    script: Text
    """Path of the script. Commit it with the project, so the claim can be rerun later."""
    note: Str | None = None
    """What the output shows."""


PART_SEPARATOR = "::"
_PART_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class CodePart:
    """The part of a file a code entry names: names from the outside in, or a quoted text."""

    names: tuple[str, ...] = ()
    text: str | None = None


def split_code(value: str) -> tuple[str, CodePart | None]:
    """The path and the named part of a code entry. Raises ValueError for a malformed part."""
    path, separator, part = value.partition(PART_SEPARATOR)
    if not separator:
        return value, None
    if not path.strip():
        raise ValueError(f"give the file before {PART_SEPARATOR}")
    if len(part) >= 2 and part.startswith('"') and part.endswith('"'):
        text = part[1:-1]
        if not text.strip() or "\n" in text:
            raise ValueError("a quoted text must be one line and not empty")
        return path, CodePart(text=text)
    names = tuple(part.split("."))
    if not all(_PART_NAME.match(name) for name in names):
        raise ValueError(
            f"after {PART_SEPARATOR}, name a function such as load or Store.load, or quote a text"
            ' from its line, such as "LIMIT ="'
        )
    return path, CodePart(names=names)


def _code_target(value: str) -> str:
    split_code(value)
    return value


class CodeBasis(Model):
    """A file or folder of the project that sets up what the claim describes, for claims about
    parts of a project. Derived basis: `observed`."""

    KEY: ClassVar[str] = "code"
    code: Annotated[Text, AfterValidator(_code_target)]
    """Path of the file or folder. To point at a part of a file, add `::` and a function, such
    as `tests/test_store.py::test_load`; a method through its class, such as
    `src/store.py::Store.load`; or a quoted text from the part's line, such as
    `src/model.py::"LIMIT ="`. `check` fails if the path does not exist, and in a git repo if git
    finds no such function or finds the text on other than one line. It also fails when the
    part's text changed since the last `sothen clear`. git's funcname rules find a function; for
    methods or nested functions, set a driver in `.gitattributes`, such as `*.py diff=python`.
    git has no driver for JavaScript or TypeScript, so there only top-level functions are found.
    A function whose name is the first text on its line, as in some C code, is not found, nor is
    a name with characters other than letters, digits and `_`. Use a quoted text for these."""
    note: Str | None = None
    """What in it to look at; this is not checked."""

    @property
    def path(self) -> str:
        return split_code(self.code)[0]

    @property
    def part(self) -> CodePart | None:
        return split_code(self.code)[1]


BASIS_TYPES: tuple[type[Model], ...] = (
    UrlBasis,
    SourceBasis,
    SaidBasis,
    TestedBasis,
    ClaimBasis,
    RunBasis,
    DatasetBasis,
    ScriptBasis,
    CodeBasis,
)
BASIS_KEYS: tuple[str, ...] = tuple(str(t.KEY) for t in BASIS_TYPES)


def _basis_tag(value: Any) -> str | None:
    if isinstance(value, dict):
        return next((key for key in BASIS_KEYS if key in value), None)
    key = getattr(value, "KEY", None)
    return key if isinstance(key, str) else None


BasisEntry = Annotated[
    Annotated[UrlBasis, Tag("url")]
    | Annotated[SourceBasis, Tag("source")]
    | Annotated[SaidBasis, Tag("said")]
    | Annotated[TestedBasis, Tag("test")]
    | Annotated[ClaimBasis, Tag("claim")]
    | Annotated[RunBasis, Tag("run")]
    | Annotated[DatasetBasis, Tag("dataset")]
    | Annotated[ScriptBasis, Tag("script")]
    | Annotated[CodeBasis, Tag("code")],
    Discriminator(
        _basis_tag,
        custom_error_type="basis_kind",
        custom_error_message=f"a basis entry needs one of the keys: {', '.join(BASIS_KEYS)}",
    ),
]

OBSERVATION_TYPES = (RunBasis, DatasetBasis, ScriptBasis, CodeBasis)


# ---- claims ----


class ClaimStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    REFUTED = "refuted"


# Default for `long_statement` in sothen.toml.
LONG_STATEMENT = 300


_COMMIT = re.compile(r"^[0-9a-f]{7,64}$")


def _snapshot(value: object) -> str | date:
    # A hash, not a branch or tag name, which would move and freeze nothing; or a day, for a
    # moment no commit marks (q-89sbp).
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        raise ValueError(f"quote a hash of digits only: '{value}'")
    if isinstance(value, str):
        if _COMMIT.match(value):
            return value
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(
        "use a commit hash of 7 to 64 lowercase hex characters, such as 462e257, or a date"
        " YYYY-MM-DD"
    )


SnapshotOf = Annotated[str | date, PlainValidator(_snapshot)]


class Claim(Model):
    """One sentence currently believed, with what it rests on. Its basis is derived from the
    `basis` entries: the strongest entry counts, and a claim with no entries is `asserted`. Paths
    are relative to the project root, the folder that holds sothen/."""

    title: Text
    """Short name shown next to the ID. Editing it flags nothing."""
    statement: Text
    """The claim in one sentence, with its unit and period, and the context a reader who was not
    there needs."""
    status: ClaimStatus = ClaimStatus.ACTIVE
    """`active`: believed now. `superseded`: replaced by the claims in `superseded_by`.
    `refuted`: shown to be false. Items citing a superseded or refuted claim fail `check`."""
    superseded_by: list[Str] = []
    """IDs of the claims that replace this one; set only when `status` is `superseded`."""
    recheck_by: Date | None = None
    """Date after which the claim is stale and its citers are flagged. Web-sourced claims need
    one, and so do personal claims when `[recheck] personal` is set, unless they have
    `snapshot_of`; `[recheck]` in sothen.toml sets the default for `sothen new claim --channel`."""
    basis: list[BasisEntry] = []
    """What the claim rests on: a list of basis entries, listed below."""
    reasoning: Str | None = None
    """Prose: how the basis supports the statement and its limits. On a claim with no basis, the
    argument or examples for it. A premise the claim rests on is a claim
    of its own, cited in `basis`: an ID written here is a link and is not flagged when it changes."""
    conclusion: Annotated[bool, Strict()] = False
    """`true` for a claim that ends a line of reasoning, such as a finding, which nothing is meant
    to cite: `check` does not warn that it is unused. Editing it flags nothing."""
    reproduce: Text | None = None
    """Path of one file that reproduces the claim's evidence. A module or a command with
    arguments goes in a short wrapper script. sothen shows it and never runs it. Needed, unless a
    `script` entry is given, on a claim with a `run` or `dataset` entry. Editing it flags
    nothing."""
    snapshot_of: SnapshotOf | None = None
    """Only for a claim about a fixed past moment. For how the project was at one commit, such as
    the problem a decision fixed: the commit, as a hash of at least 7 characters. `check` confirms
    that git has the commit and reads each `code` entry there, so later edits and deletions flag
    nothing. For a moment no commit marks, such as a one-time test, a report of what happened or
    a survey: its date, which may not be later than today or than a date in the claim's entries;
    such a claim has no `code` entries. The statement then needs no commit or date, and the claim
    takes no `recheck_by`, since nothing about a past moment goes stale. A claim a decision relies
    on holding today takes none, even if it was first seen at a commit; `check` warns when a
    question lists a claim with this field in `holds_if` or `breaks_if`, or when one of its code
    entries is a test file."""

    @property
    def snapshot_commit(self) -> str | None:
        """The commit a snapshot is read at; None for a live claim or a snapshot of a date."""
        return self.snapshot_of if isinstance(self.snapshot_of, str) else None

    @property
    def snapshot_label(self) -> str:
        """The snapshot's short commit or its date; empty for a live claim."""
        match self.snapshot_of:
            case str() as commit:
                return commit[:7]
            case date() as moment:
                return moment.isoformat()
            case None:
                return ""


# ---- questions ----


class Mode(StrEnum):
    CHOOSE = "choose"
    EXPLAIN = "explain"


class QuestionState(StrEnum):
    OPEN = "open"
    DECIDED = "decided"
    WITHDRAWN = "withdrawn"


class CriterionKind(StrEnum):
    MUST = "must"
    CONSIDER = "consider"


class Effect(StrEnum):
    SUPPORTS = "supports"
    AGAINST = "against"
    RULES_OUT = "rules_out"


class Outcome(StrEnum):
    OPEN = "open"
    TRUE = "true"
    FALSE = "false"
    UNRESOLVED = "unresolved"


class Option(Model):
    """In `choose` mode, an option to pick. In `explain` mode, a rival hypothesis."""

    id: Text
    """Short name that evidence, open checks and `chosen` refer to."""
    text: Str | None = None
    """What the option or hypothesis is, in terms a reader who was not there can follow. Required
    in `explain` mode."""
    # explain mode only
    prior: Str | None = None
    """`explain` only: how likely it is before the evidence, as a percentage such as `30%` or a
    decimal from 0 to 1. A question's priors sum to 100%. Written before the check runs and not
    edited after."""
    moves_if: Str | None = None
    """`explain` only: the result that would count most against it, written before the check."""
    outcome: Annotated[Outcome, BeforeValidator(_yaml_bool_to_text)] | None = None
    """`explain` only: what the evidence showed."""


class Criterion(Model):
    """What you want from the options. A preference is a criterion, not a claim: it is not true or
    false, and there is nothing to recheck."""

    id: Text
    """Short name that evidence and open checks refer to."""
    kind: CriterionKind
    """`must`: an option that fails it is out; only `must` criteria take `rules_out`. check warns
    when no evidence supports the chosen option on one. `consider`: weighed with the rest."""
    text: Str | None = None
    """What the criterion asks for, such as "Annual fees under 0.2%"."""


class Evidence(Model):
    """A claim cited for or against options. Evidence is a citation: a change to the claim flags
    the question until `sothen clear`."""

    claim: Str
    """Claim ID."""
    option: Annotated[str | list[str], PlainValidator(_option_ref)] | None = None
    """Option ID, or a list of option IDs for a fact that bears the same way on each. `null` for a
    fact about the criterion itself: `supports` says why the criterion matters, `against` that it
    matters less; it counts toward no option."""
    criterion: Str | None = None
    """Criterion ID; required in `choose` mode."""
    effect: Effect
    """`supports` or `against` the option. `rules_out` eliminates it, only on a `must` criterion and
    only when the claim's basis is in `[basis] can_rule_out`."""
    note: Str | None = None
    """How the claim bears on the option."""

    @property
    def option_ids(self) -> list[str]:
        """The options this entry counts toward; empty for a fact about the criterion."""
        if self.option is None:
            return []
        return [self.option] if isinstance(self.option, str) else self.option


class OpenCheck(Model):
    """A task that belongs to this question, such as a fact still to look up."""

    text: Text
    """What to check."""
    option: Str | None = None
    """Option ID it concerns, if one."""
    criterion: Str | None = None
    """Criterion ID it concerns, if one."""


class Question(Model):
    """A question worked in one of two modes. `choose`: options weighed against criteria, ending in
    `chosen`. `explain`: options are rival hypotheses with priors, ending in outcomes; criteria are
    optional and results go in `notes`.

    Where a sentence goes:

    - What you want from the options: a criterion.
    - A fact about an option: a claim, cited as evidence with that option, or a list of the
      options it bears on the same way, and a criterion.
    - A fact that explains why a criterion matters, or matters less: a claim, cited as evidence
      with `option: null` and that criterion.
    - A fact that must stay true for the whole choice to hold, tied to no criterion: a claim in
      `holds_if`. A fact that would overturn the choice: a claim in `breaks_if`.
    - A past event that led to the choice, such as the problem it fixed: evidence, since it
      cannot stop holding.
    - What the question covers and leaves out: `scope`."""

    title: Text
    """Short name shown next to the ID."""
    question: Text
    """The question in one sentence."""
    mode: Mode
    """See the modes above."""
    state: QuestionState = QuestionState.OPEN
    """A decided `choose` question needs `chosen` and `decided_on`, and warns without
    `probability` and `revisit`. A decided `explain` question needs an outcome other than
    `open`."""
    options: list[Option] = []
    """The options, or in `explain` mode the hypotheses."""
    criteria: list[Criterion] = []
    """What you want from the options; required in `choose` mode."""
    evidence: list[Evidence] = []
    """Claims cited for or against options."""
    open_checks: list[OpenCheck] = []
    """Tasks left on this question."""
    chosen: Str | None = None
    """`choose` only: ID of the option picked; set when decided."""
    probability: Str | None = None
    """How likely the choice is to turn out right, free text; set when decided."""
    decided_on: Date | None = None
    """Date of the decision."""
    revisit: Date | None = None
    """Date to look at the decision again; `check` warns once it passes."""
    holds_if: list[Str] = []
    """Claim IDs that must stay true for the choice to hold. These are citations, like evidence.
    A past event that led to the choice goes in evidence, since it cannot stop holding."""
    breaks_if: list[Str] = []
    """Claim IDs that would overturn the choice. These are citations; `check` warns when one rests
    on a weak basis."""
    disputes: Annotated[list[Str], AfterValidator(_disputed_ids)] = []
    """`explain` only: the IDs of two or more claims in conflict, which `sothen dispute` writes.
    `sothen dispute --help` says how a conflict is marked and settled."""
    scope: Str | None = None
    """Prose: what the question covers and leaves out."""
    notes: Str | None = None
    """Prose. In `explain` mode, the results."""


ItemData = Source | Claim | Question
MODEL_OF: dict[ItemType, type[Source] | type[Claim] | type[Question]] = {
    ItemType.SOURCE: Source,
    ItemType.CLAIM: Claim,
    ItemType.QUESTION: Question,
}


@dataclass(frozen=True)
class LedgerItem:
    id: str
    type: ItemType
    path: Path
    data: ItemData

    @property
    def title(self) -> str:
        return self.data.title


# ---- tool state (q-a6r5x) ----


class ReviewStamp(Model):
    fingerprint: Str
    date: Date
    by: Str | None = None


class ItemState(Model):
    reviewed: ReviewStamp | None = None
    accepted: dict[Str, Str] = {}
    parts: dict[Str, Str] = {}
    """Hash of each named code part a claim cites, by its code entry (q-zcjkm)."""

    def is_empty(self) -> bool:
        return self.reviewed is None and not self.accepted and not self.parts
