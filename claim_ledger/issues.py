"""Issues raised by loading and checking a ledger. Codes are a stable interface: `[[ignore]]`
entries in `ledger.toml` and `check --json` consumers refer to them."""

from dataclasses import dataclass
from enum import StrEnum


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
    DECIDED_OPEN_CHECKS = "decided-open-checks"
    EXPLAIN_UNRESOLVED = "explain-unresolved"
    REVISIT_DUE = "revisit-due"
    BREAKS_IF_WEAK = "breaks-if-weak"
    # review
    UNREVIEWED = "unreviewed"


SEVERITY: dict[Code, Severity] = {
    Code.PARSE_ERROR: Severity.ERROR,
    Code.SCHEMA: Severity.ERROR,
    Code.BAD_ID: Severity.ERROR,
    Code.STRAY_FILE: Severity.WARNING,
    Code.UNKNOWN_REF: Severity.ERROR,
    Code.UNKNOWN_ID_IN_TEXT: Severity.WARNING,
    Code.CITES_INVALID: Severity.ERROR,
    Code.CITES_CHANGED: Severity.ERROR,
    Code.CITES_STALE: Severity.WARNING,
    Code.UNPINNED: Severity.WARNING,
    Code.CYCLE: Severity.ERROR,
    Code.ORPHAN_STATE: Severity.ERROR,
    Code.STALE_ACCEPT: Severity.ERROR,
    Code.STALE: Severity.WARNING,
    Code.NO_RECHECK: Severity.WARNING,
    Code.SUPERSEDED_WITHOUT_SUCCESSOR: Severity.ERROR,
    Code.SUCCESSOR_ON_ACTIVE: Severity.ERROR,
    Code.LONG_STATEMENT: Severity.WARNING,
    Code.CLAIM_UNUSED: Severity.WARNING,
    Code.SOURCE_UNUSED: Severity.WARNING,
    Code.SOURCE_INCOMPLETE: Severity.ERROR,
    Code.UNKNOWN_CHANNEL: Severity.WARNING,
    Code.REQUIRED_FIELD: Severity.ERROR,
    Code.REPEATED_URL: Severity.INFO,
    Code.NO_OPTIONS: Severity.ERROR,
    Code.NO_CRITERIA: Severity.ERROR,
    Code.DUPLICATE_OPTION: Severity.ERROR,
    Code.DUPLICATE_CRITERION: Severity.ERROR,
    Code.UNKNOWN_OPTION: Severity.ERROR,
    Code.UNKNOWN_CRITERION: Severity.ERROR,
    Code.MODE_FIELD: Severity.ERROR,
    Code.RULES_OUT_NEEDS_OPTION: Severity.ERROR,
    Code.RULES_OUT_NEEDS_MUST: Severity.ERROR,
    Code.WEAK_RULES_OUT: Severity.WARNING,
    Code.NO_EVIDENCE: Severity.WARNING,
    Code.DECISION_INCOMPLETE: Severity.ERROR,
    Code.DECISION_WITHOUT_FORECAST: Severity.WARNING,
    Code.UNDECIDED_HAS_CHOICE: Severity.ERROR,
    Code.CHOSEN_RULED_OUT: Severity.ERROR,
    Code.CHOSEN_WEAK_SUPPORT: Severity.WARNING,
    Code.DECIDED_OPEN_CHECKS: Severity.WARNING,
    Code.EXPLAIN_UNRESOLVED: Severity.WARNING,
    Code.REVISIT_DUE: Severity.WARNING,
    Code.BREAKS_IF_WEAK: Severity.WARNING,
    Code.UNREVIEWED: Severity.INFO,
}


@dataclass(frozen=True)
class Issue:
    code: Code
    item: str | None
    message: str
    hint: str | None = None

    @property
    def severity(self) -> Severity:
        return SEVERITY[self.code]

    def as_json(self) -> dict[str, str | None]:
        return {
            "severity": self.severity.value,
            "code": self.code.value,
            "item": self.item,
            "message": self.message,
            "hint": self.hint,
        }
