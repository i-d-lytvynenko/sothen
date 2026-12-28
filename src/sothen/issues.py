"""Issues raised by loading and checking a ledger. Codes are a stable interface: `[[ignore]]`
entries in `sothen.toml` and `check --format json` consumers refer to them."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from sothen.model import DIRECTORY, LONG_STATEMENT, item_type_of


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class Code(StrEnum):
    # loading
    PARSE_ERROR = "parse-error"
    SCHEMA = "schema"
    BAD_ID = "bad-id"
    STRAY_FILE = "stray-file"
    # references and dependencies
    UNKNOWN_REF = "unknown-ref"
    UNKNOWN_ID_IN_TEXT = "unknown-id-in-text"
    CITES_INVALID = "cites-invalid"
    CITES_CHANGED = "cites-changed"
    CITES_STALE = "cites-stale"
    CITES_DISPUTED = "cites-disputed"
    UNPINNED = "unpinned"
    CYCLE = "cycle"
    # state files
    ORPHAN_STATE = "orphan-state"
    STALE_ACCEPT = "stale-accept"
    # claims and sources
    STALE = "stale"
    NO_RECHECK = "no-recheck"
    SUPERSEDED_WITHOUT_SUCCESSOR = "superseded-without-successor"
    SUCCESSOR_ON_ACTIVE = "successor-on-active"
    LONG_STATEMENT = "long-statement"
    CLAIM_UNUSED = "claim-unused"
    SOURCE_UNUSED = "source-unused"
    SOURCE_INCOMPLETE = "source-incomplete"
    UNKNOWN_CHANNEL = "unknown-channel"
    REQUIRED_FIELD = "required-field"
    REPEATED_URL = "repeated-url"
    NO_REPRODUCTION = "no-reproduction"
    MISSING_PATH = "missing-path"
    UNTRACKED_PATH = "untracked-path"
    PART_MISSING = "part-missing"
    PART_CHANGED = "part-changed"
    UNKNOWN_COMMIT = "unknown-commit"
    SNAPSHOT_CITES_TEST = "snapshot-cites-test"
    SNAPSHOT_DATE = "snapshot-date"
    SNAPSHOT_NEEDS_COMMIT = "snapshot-needs-commit"
    SNAPSHOT_RECHECK = "snapshot-recheck"
    # settings
    UNKNOWN_IGNORE = "unknown-ignore"
    # questions
    NO_OPTIONS = "no-options"
    NO_CRITERIA = "no-criteria"
    DUPLICATE_OPTION = "duplicate-option"
    DUPLICATE_CRITERION = "duplicate-criterion"
    UNKNOWN_OPTION = "unknown-option"
    UNKNOWN_CRITERION = "unknown-criterion"
    MODE_FIELD = "mode-field"
    RULES_OUT_NEEDS_OPTION = "rules-out-needs-option"
    RULES_OUT_NEEDS_MUST = "rules-out-needs-must"
    WEAK_RULES_OUT = "weak-rules-out"
    NO_EVIDENCE = "no-evidence"
    DECISION_INCOMPLETE = "decision-incomplete"
    DECISION_WITHOUT_FORECAST = "decision-without-forecast"
    UNDECIDED_HAS_CHOICE = "undecided-has-choice"
    CHOSEN_RULED_OUT = "chosen-ruled-out"
    CHOSEN_WEAK_SUPPORT = "chosen-weak-support"
    CHOSEN_MUST_UNSUPPORTED = "chosen-must-unsupported"
    DECIDED_OPEN_CHECKS = "decided-open-checks"
    EXPLAIN_UNRESOLVED = "explain-unresolved"
    BAD_PRIOR = "bad-prior"
    PRIORS_SUM = "priors-sum"
    REVISIT_DUE = "revisit-due"
    BREAKS_IF_WEAK = "breaks-if-weak"
    SNAPSHOT_STANDING = "snapshot-standing"
    DISPUTED_INACTIVE = "disputed-inactive"
    DISPUTE_UNSETTLED = "dispute-unsettled"
    # review
    UNREVIEWED = "unreviewed"


@dataclass(frozen=True)
class CodeSpec:
    severity: Severity
    meaning: str
    """What `check` found, as listed in `sothen check --help`."""


_E, _W, _I = Severity.ERROR, Severity.WARNING, Severity.INFO

SPEC: dict[Code, CodeSpec] = {
    Code.PARSE_ERROR: CodeSpec(_E, "the file is not valid YAML, or not a mapping"),
    Code.SCHEMA: CodeSpec(_E, "a field is missing, unknown, or has the wrong type or value"),
    Code.BAD_ID: CodeSpec(_E, "a file name is not a well-formed ID for its folder"),
    Code.STRAY_FILE: CodeSpec(_W, "a file in an item folder is not a .yml file"),
    Code.UNKNOWN_REF: CodeSpec(_E, "a citation names no item of the expected type"),
    Code.UNKNOWN_ID_IN_TEXT: CodeSpec(_W, "an ID written in text names no item"),
    Code.CITES_INVALID: CodeSpec(_E, "a cited claim is superseded or refuted"),
    Code.CITES_CHANGED: CodeSpec(_E, "a cited item changed since the last `sothen clear`"),
    Code.CITES_STALE: CodeSpec(_W, "a cited claim is past its recheck_by"),
    Code.CITES_DISPUTED: CodeSpec(
        _W, "an item cites a claim in a conflict that still stands, but not every claim in it"
    ),
    Code.UNPINNED: CodeSpec(
        _W, "a citation, or a code part a claim names, is not yet pinned by `sothen clear`"
    ),
    Code.CYCLE: CodeSpec(_E, "claims cite each other in a loop"),
    Code.ORPHAN_STATE: CodeSpec(_E, "a state file has no item"),
    Code.STALE_ACCEPT: CodeSpec(
        _E,
        "the state file pins an item the item no longer cites, or a code part it no longer names",
    ),
    Code.STALE: CodeSpec(_W, "the claim is past its recheck_by"),
    Code.NO_RECHECK: CodeSpec(
        _W,
        "a web-sourced claim, or a personal one while `[recheck] personal` is set, has no recheck_by",
    ),
    Code.SUPERSEDED_WITHOUT_SUCCESSOR: CodeSpec(_E, "a superseded claim has no superseded_by"),
    Code.SUCCESSOR_ON_ACTIVE: CodeSpec(
        _E, "superseded_by is set on a claim that is not superseded"
    ),
    Code.LONG_STATEMENT: CodeSpec(
        _W,
        f"a statement is longer than `long_statement` in sothen.toml (default {LONG_STATEMENT} characters)",
    ),
    Code.CLAIM_UNUSED: CodeSpec(
        _W, "no question or claim cites the claim, and it is not a `conclusion`"
    ),
    Code.SOURCE_UNUSED: CodeSpec(_W, "no claim cites the source"),
    Code.SOURCE_INCOMPLETE: CodeSpec(
        _E, "an official or secondary source has no publisher, or neither url nor local_copy"
    ),
    Code.UNKNOWN_CHANNEL: CodeSpec(_W, "a channel is not in `[vocab] channel`"),
    Code.REQUIRED_FIELD: CodeSpec(_E, "a field `[required]` in sothen.toml asks for is missing"),
    Code.REPEATED_URL: CodeSpec(_I, "one URL is written inline in several claims"),
    Code.NO_REPRODUCTION: CodeSpec(
        _E, "an active claim has a run or dataset entry but no script entry or reproduce"
    ),
    Code.MISSING_PATH: CodeSpec(
        _E,
        "an active claim's reproduce, script or code path does not exist under the project root,"
        " or a reproduce or script path is not a file; a code path of a claim with snapshot_of"
        " is looked up at that commit",
    ),
    Code.UNTRACKED_PATH: CodeSpec(
        _W,
        "an active claim's reproduce, script or code path exists but git does not track it;"
        " not checked outside a git repo, nor for the code path of a claim with snapshot_of",
    ),
    Code.PART_MISSING: CodeSpec(
        _E,
        "git finds no function an active claim's code entry names, or finds its quoted text on no"
        " line or on more than one; not checked outside a git repo, and a function not before the"
        " first commit; for a claim with snapshot_of, looked for at that commit",
    ),
    Code.PART_CHANGED: CodeSpec(
        _E,
        "the text of a code part an active claim names changed since the last `sothen clear`;"
        " a claim with snapshot_of is read at a fixed commit and never gets it",
    ),
    Code.UNKNOWN_COMMIT: CodeSpec(
        _E,
        "git has no commit an active claim's snapshot_of names, or the short hash names several;"
        " not checked outside a git repo or in a shallow clone, where its code entries are not"
        " read either",
    ),
    Code.SNAPSHOT_CITES_TEST: CodeSpec(
        _W,
        "a claim with snapshot_of has a code entry that matches `test_paths` in sothen.toml",
    ),
    Code.SNAPSHOT_DATE: CodeSpec(
        _E,
        "an active claim's snapshot_of is a date later than today, or than a said_on, done_on or"
        " accessed date in its basis",
    ),
    Code.SNAPSHOT_NEEDS_COMMIT: CodeSpec(
        _E, "an active claim's snapshot_of is a date, but the claim has code entries"
    ),
    Code.SNAPSHOT_RECHECK: CodeSpec(_W, "an active claim has both snapshot_of and recheck_by"),
    Code.UNKNOWN_IGNORE: CodeSpec(_W, "an `[[ignore]]` entry in sothen.toml names no item"),
    Code.NO_OPTIONS: CodeSpec(_E, "a question has no options"),
    Code.NO_CRITERIA: CodeSpec(_E, "a choose question has no criteria"),
    Code.DUPLICATE_OPTION: CodeSpec(_E, "two options share an id"),
    Code.DUPLICATE_CRITERION: CodeSpec(_E, "two criteria share an id"),
    Code.UNKNOWN_OPTION: CodeSpec(
        _E, "evidence, an open check or chosen names an option not in options"
    ),
    Code.UNKNOWN_CRITERION: CodeSpec(
        _E,
        "evidence or an open check names a criterion not in criteria, or choose evidence has none",
    ),
    Code.MODE_FIELD: CodeSpec(
        _E, "prior, moves_if, outcome or disputes in choose mode, or a hypothesis without text"
    ),
    Code.RULES_OUT_NEEDS_OPTION: CodeSpec(_E, "rules_out evidence has no option"),
    Code.RULES_OUT_NEEDS_MUST: CodeSpec(_E, "rules_out is on a consider criterion"),
    Code.WEAK_RULES_OUT: CodeSpec(
        _W, "rules_out rests on a basis not in `[basis] can_rule_out`, so the option stays in"
    ),
    Code.NO_EVIDENCE: CodeSpec(_W, "an open question cites no evidence"),
    Code.DECISION_INCOMPLETE: CodeSpec(_E, "a decided choose question has no chosen or decided_on"),
    Code.DECISION_WITHOUT_FORECAST: CodeSpec(
        _W, "a decided choose question has no probability or revisit"
    ),
    Code.UNDECIDED_HAS_CHOICE: CodeSpec(
        _E, "an open or withdrawn question has chosen, probability or decided_on"
    ),
    Code.CHOSEN_RULED_OUT: CodeSpec(_E, "the chosen option is ruled out"),
    Code.CHOSEN_WEAK_SUPPORT: CodeSpec(
        _W, "the chosen option has no supporting evidence, or only weak"
    ),
    Code.CHOSEN_MUST_UNSUPPORTED: CodeSpec(
        _W, "no evidence supports the chosen option on a must criterion"
    ),
    Code.DECIDED_OPEN_CHECKS: CodeSpec(_W, "a decided question still has open checks"),
    Code.EXPLAIN_UNRESOLVED: CodeSpec(_W, "a decided explain question has every outcome open"),
    Code.BAD_PRIOR: CodeSpec(
        _W, "a prior is not a percentage such as 30% or a decimal from 0 to 1"
    ),
    Code.PRIORS_SUM: CodeSpec(
        _W, "every hypothesis has a prior and together they are more than 1 point off 100%"
    ),
    Code.REVISIT_DUE: CodeSpec(_W, "a decided question is past its revisit date"),
    Code.BREAKS_IF_WEAK: CodeSpec(_W, "a breaks_if claim rests on a weak basis"),
    Code.SNAPSHOT_STANDING: CodeSpec(
        _W,
        "a question that is not withdrawn lists a claim with snapshot_of in holds_if or breaks_if",
    ),
    Code.DISPUTED_INACTIVE: CodeSpec(
        _W, "a claim in disputes is superseded or refuted while the question is open"
    ),
    Code.DISPUTE_UNSETTLED: CodeSpec(
        _W,
        "a decided question found a hypothesis true, but two or more claims in disputes are"
        " still active",
    ),
    Code.UNREVIEWED: CodeSpec(_I, "an item was never reviewed, or changed since its review"),
}


@dataclass(frozen=True)
class Issue:
    code: Code
    item: str | None
    message: str
    hint: str | None
    # Set by the loader, relative to the ledger root, for issues about a file other than the
    # item's own: a stray file, a misnamed file or a state file.
    path: Path | None = None

    @property
    def severity(self) -> Severity:
        return SPEC[self.code].severity

    def file(self, root: Path) -> Path | None:
        """The file the issue is about, or None for one about the ledger as a whole."""
        if self.path is not None:
            return root / self.path
        item_type = item_type_of(self.item or "")
        if item_type is None:
            return None
        return root / DIRECTORY[item_type] / f"{self.item}.yml"


# The models below are the `check --format json` format. Their fields are listed in `check --help`, and
# tests lock the key names: a consumer such as a CI action may rely on them.


class JsonIssue(BaseModel):
    """One entry of `issues`."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    severity: Severity
    """`error`, `warning` or `info`."""
    code: Code
    """The issue code, as in the table above."""
    item: str | None
    """The item's ID, or null for an issue that is not about one item."""
    path: str | None
    """The file the issue is about, relative to the current directory, or null for an issue
    about the ledger as a whole."""
    message: str
    """What is wrong."""
    hint: str | None
    """How to fix it, or null."""

    @classmethod
    def of(cls, issue: Issue, path: str | None) -> "JsonIssue":
        return cls(
            severity=issue.severity,
            code=issue.code,
            item=issue.item,
            path=path,
            message=issue.message,
            hint=issue.hint,
        )


class Summary(BaseModel):
    """The `summary` object."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    errors: int
    """Issues that fail `check`."""
    warnings: int
    """Issues that print and do not fail `check`."""
    info: int
    """Issues printed only with `-v`; `issues` holds them all the same."""
    unpinned: int
    """Citations not yet pinned with `sothen clear`."""
    unreviewed: int
    """Items no person has reviewed since they last changed."""
    ignored: int
    """Issues silenced by `[[ignore]]` entries; they are not in `issues`."""
    items: int
    """Item files in the ledger, those that fail to load included."""


class CheckOutput(BaseModel):
    """The top-level object."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    issues: list[JsonIssue]
    """Every issue, info included, in the order `check` prints them."""
    summary: Summary
    """Counts over the whole ledger."""
