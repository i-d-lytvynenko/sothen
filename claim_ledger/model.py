"""Item schemas. Strings and dates are strict: YAML's silent conversions (`1.90` -> 1.9,
`no` -> False) fail validation instead of reaching the ledger."""

import re
from dataclasses import dataclass
from datetime import date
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


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---- derived basis (ADR-0008) ----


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
    title: Text
    source_type: SourceType
    url: Str | None = None
    publisher: Str | None = None
    channel: Str | None = None
    language: Str | None = None
    published: PartialDate | None = None
    accessed: Date | None = None
    fetched_via: Str | None = None
    local_copy: Str | None = None
    sha256: Str | None = None
    notes: Str | None = None


# ---- basis entries ----


class UrlBasis(Model):
    KEY: ClassVar[str] = "url"
    url: Text
    publisher: Text
    source_type: WebSourceType
    channel: Str | None = None
    quote: Text
    accessed: Date
    published: PartialDate | None = None
    fetched_via: Str | None = None
    locator: Str | None = None


class SourceBasis(Model):
    KEY: ClassVar[str] = "source"
    source: Str
    quote: Str | None = None
    locator: Str | None = None


class SaidBasis(Model):
    KEY: ClassVar[str] = "said"
    said: Text
    said_on: Date


class TestedBasis(Model):
    KEY: ClassVar[str] = "test"
    test: Text
    done_on: Date


class ClaimBasis(Model):
    KEY: ClassVar[str] = "claim"
    claim: Str
    note: Str | None = None


class RunBasis(Model):
    KEY: ClassVar[str] = "run"
    run: Text
    note: Str | None = None


class DatasetBasis(Model):
    KEY: ClassVar[str] = "dataset"
    dataset: Text
    note: Str | None = None


class ScriptBasis(Model):
    KEY: ClassVar[str] = "script"
    script: Text
    note: Str | None = None


BASIS_TYPES: tuple[type[Model], ...] = (
    UrlBasis,
    SourceBasis,
    SaidBasis,
    TestedBasis,
    ClaimBasis,
    RunBasis,
    DatasetBasis,
    ScriptBasis,
)
BASIS_KEYS: tuple[str, ...] = tuple(str(getattr(t, "KEY")) for t in BASIS_TYPES)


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
    | Annotated[ScriptBasis, Tag("script")],
    Discriminator(
        _basis_tag,
        custom_error_type="basis_kind",
        custom_error_message=f"a basis entry needs one of the keys: {', '.join(BASIS_KEYS)}",
    ),
]

OBSERVATION_TYPES = (RunBasis, DatasetBasis, ScriptBasis)


# ---- claims ----


class ClaimStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    REFUTED = "refuted"


class Claim(Model):
    title: Text
    statement: Text
    status: ClaimStatus = ClaimStatus.ACTIVE
    superseded_by: list[Str] = []
    recheck_by: Date | None = None
    basis: list[BasisEntry] = []
    reasoning: Str | None = None
    components: list[Str] = []
    verify: Str | None = None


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
    id: Text
    text: Str | None = None
    # explain mode only
    prior: Str | None = None
    moves_if: Str | None = None
    outcome: Annotated[Outcome, BeforeValidator(_yaml_bool_to_text)] | None = None


class Criterion(Model):
    id: Text
    kind: CriterionKind
    text: Str | None = None


class Evidence(Model):
    claim: Str
    option: Str | None = None
    criterion: Str | None = None
    effect: Effect
    note: Str | None = None


class OpenCheck(Model):
    text: Text
    option: Str | None = None
    criterion: Str | None = None


class Question(Model):
    title: Text
    question: Text
    mode: Mode
    state: QuestionState = QuestionState.OPEN
    options: list[Option] = []
    criteria: list[Criterion] = []
    evidence: list[Evidence] = []
    open_checks: list[OpenCheck] = []
    chosen: Str | None = None
    probability: Str | None = None
    decided_on: Date | None = None
    revisit: Date | None = None
    holds_if: list[Str] = []
    breaks_if: list[Str] = []
    scope: Str | None = None
    notes: Str | None = None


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


# ---- tool state (ADR-0003) ----


class ReviewStamp(Model):
    fingerprint: Str
    date: Date


class ItemState(Model):
    reviewed: ReviewStamp | None = None
    accepted: dict[Str, Str] = {}

    def is_empty(self) -> bool:
        return self.reviewed is None and not self.accepted
