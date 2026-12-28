"""Validation rules. `check`, `show` and the viewer all go through `assess`, so they agree."""

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath

from sothen.analysis import (
    DerivedBasis,
    claim_cycles,
    derive_bases,
    disputes_in_force,
    option_support,
    possibly_affected,
    ruled_out,
)
from sothen.config import CONFIG_FILE, PERSONAL_RECHECK, Config
from sothen.deps import DepKind, DepResult, DepStatus, evaluate_all, flagged, unpinned_targets
from sothen.graph import Snapshot, text_fields
from sothen.issues import Code, Issue, Severity
from sothen.model import (
    ID_IN_TEXT,
    Basis,
    Claim,
    ClaimStatus,
    CodeBasis,
    CriterionKind,
    DatasetBasis,
    Effect,
    ItemType,
    LedgerItem,
    Mode,
    Outcome,
    Question,
    QuestionState,
    RunBasis,
    SaidBasis,
    ScriptBasis,
    Source,
    SourceType,
    TestedBasis,
    UrlBasis,
    item_type_of,
)
from sothen.parts import (
    CommitResult,
    CommitState,
    PartKey,
    PartResult,
    find_commit,
    named_parts,
    part_results,
    path_at_commit,
    pinned_parts,
)

REPEATED_URL_MIN = 3

_DEP_CODE: dict[tuple[DepKind, DepStatus], Code] = {
    (DepKind.EXPIRY, DepStatus.STALE): Code.STALE,
    (DepKind.CITES, DepStatus.INVALID): Code.CITES_INVALID,
    (DepKind.CITES, DepStatus.SUSPECT): Code.CITES_CHANGED,
    (DepKind.CITES, DepStatus.STALE): Code.CITES_STALE,
}
_SEVERITY_ORDER = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


@dataclass(frozen=True)
class Report:
    issues: list[Issue]
    ignored: int

    def count(self, severity: Severity) -> int:
        return sum(1 for issue in self.issues if issue.severity is severity)

    @property
    def ok(self) -> bool:
        return self.count(Severity.ERROR) == 0

    def for_item(self, item_id: str) -> list[Issue]:
        return [issue for issue in self.issues if issue.item == item_id]


@dataclass(frozen=True)
class Assessment:
    snapshot: Snapshot
    config: Config
    today: date
    bases: dict[str, DerivedBasis]
    deps: dict[str, list[DepResult]]
    flagged: set[str]
    affected: dict[str, set[str]]
    disputes: dict[str, list[str]]
    """Questions whose conflict still stands, with its active claims."""
    report: Report

    def disputed_in(self, claim_id: str) -> list[str]:
        """The questions in which a claim is part of a conflict that still stands."""
        return [q for q, claims in self.disputes.items() if claim_id in claims]

    @property
    def unpinned(self) -> int:
        """Citations not yet pinned, without those whose issue is ignored."""
        return sum(
            len(unpinned_targets(self.deps[issue.item]))
            for issue in self.report.issues
            if issue.code is Code.UNPINNED and issue.item is not None
        )

    def _reported_claims(self, code: Code, status: DepStatus) -> list[str]:
        """Claims cited with `status` by an item whose `code` issue is in the report."""
        targets = {
            result.target
            for issue in self.report.issues
            if issue.code is code and issue.item is not None
            for result in self.deps[issue.item]
            if result.status is status and result.target is not None
        }
        return sorted(t for t in targets if self.snapshot.claim(t) is not None)

    @property
    def new_claims(self) -> list[str]:
        """Cited claims that no item has pinned. An old claim cited in one more place is not new."""
        pinned = {t for state in self.snapshot.states.values() for t in state.accepted}
        unpinned = self._reported_claims(Code.UNPINNED, DepStatus.UNPINNED)
        return [claim_id for claim_id in unpinned if claim_id not in pinned]

    @property
    def edited_claims(self) -> list[str]:
        """Claims changed since an item that cites them was last cleared."""
        return self._reported_claims(Code.CITES_CHANGED, DepStatus.SUSPECT)

    def is_reviewed(self, item_id: str) -> bool:
        state = self.snapshot.states.get(item_id)
        return (
            state is not None
            and state.reviewed is not None
            and state.reviewed.fingerprint == self.snapshot.fingerprints.get(item_id)
        )


def assess(snapshot: Snapshot, config: Config, today: date) -> Assessment:
    bases = derive_bases(snapshot)
    deps = evaluate_all(snapshot, today)
    flagged_ids = flagged(deps)
    disputes = disputes_in_force(snapshot)
    issues = list(snapshot.load_issues)
    issues.extend(_reference_issues(snapshot))
    issues.extend(_text_id_issues(snapshot))
    issues.extend(_dependency_issues(snapshot, deps))
    issues.extend(_state_issues(snapshot))
    issues.extend(_cites_disputed(snapshot, disputes))
    issues.extend(
        Issue(Code.CYCLE, cycle[0], f"claims cite each other in a loop: {' -> '.join(cycle)}", None)
        for cycle in claim_cycles(snapshot)
    )
    untracked = _untracked_paths(snapshot, config)
    active = [
        item.data
        for item in snapshot.items.values()
        if isinstance(item.data, Claim) and item.data.status is ClaimStatus.ACTIVE
    ]
    commits = {
        commit: find_commit(config.root.parent, commit)
        for commit in sorted({c.snapshot_commit for c in active if c.snapshot_commit is not None})
    }
    parts = part_results(config.root.parent, active, commits)
    reads = _Reads(untracked, commits, parts)
    for item in snapshot.items.values():
        issues.extend(_required_fields(config, item))
        match item.data:
            case Claim() as claim:
                issues.extend(_claim_issues(snapshot, config, bases, reads, today, item.id, claim))
            case Source() as source:
                issues.extend(_source_issues(snapshot, config, item.id, source))
            case Question() as question:
                issues.extend(_question_issues(snapshot, config, bases, today, item.id, question))
    issues.extend(_repeated_urls(snapshot))
    issues.extend(_review_issues(snapshot))
    kept = [
        i for i in issues if not any(i.item == g.item and i.code is g.code for g in config.ignores)
    ]
    ignored = len(issues) - len(kept)
    # Added after the filter, so an entry cannot silence the warning about itself.
    kept.extend(_unknown_ignores(snapshot, config))
    kept.sort(key=lambda i: (_SEVERITY_ORDER[i.severity], i.item or "", i.code.value, i.message))
    return Assessment(
        snapshot=snapshot,
        config=config,
        today=today,
        bases=bases,
        deps=deps,
        flagged=flagged_ids,
        affected=possibly_affected(snapshot, flagged_ids),
        disputes=disputes,
        report=Report(kept, ignored),
    )


def _is_live(item: LedgerItem) -> bool:
    """Dead items (superseded or refuted claims, withdrawn questions) raise no dependency flags."""
    match item.data:
        case Claim() as claim:
            return claim.status is ClaimStatus.ACTIVE
        case Question() as question:
            return question.state is not QuestionState.WITHDRAWN
        case Source():
            return True


def _reference_issues(snapshot: Snapshot) -> Iterator[Issue]:
    for item_id, found in snapshot.cites.items():
        for citation in found:
            yield from _check_ref(
                snapshot, item_id, citation.target, citation.expected, citation.field
            )
        match snapshot.items[item_id].data:
            case Claim(superseded_by=named):
                field_name = "superseded_by"
            case Question(disputes=named):
                field_name = "disputes"
            case Source():
                continue
        for target in named:
            yield from _check_ref(snapshot, item_id, target, ItemType.CLAIM, field_name)


def _text_id_issues(snapshot: Snapshot) -> Iterator[Issue]:
    for item_id, item in snapshot.items.items():
        for where, text in text_fields(item):
            for found in dict.fromkeys(ID_IN_TEXT.findall(text or "")):
                if found not in snapshot.items and found not in snapshot.broken:
                    yield Issue(
                        Code.UNKNOWN_ID_IN_TEXT,
                        item_id,
                        f"{where}: no item {found}",
                        "fix the ID if it is a typo, or remove it if the item was deleted; text does not"
                        " cite, so this only breaks the viewer link",
                    )


def _check_ref(
    snapshot: Snapshot, item_id: str, target: str, expected: ItemType, where: str
) -> Iterator[Issue]:
    if item_type_of(target) is not expected:
        yield Issue(
            Code.UNKNOWN_REF, item_id, f"{where}: {target!r} is not a {expected.value} ID", None
        )
    elif target not in snapshot.items and target not in snapshot.broken:
        yield Issue(
            Code.UNKNOWN_REF,
            item_id,
            f"{where}: no {expected.value} {target}",
            "fix the ID if it is a typo; if the item was deleted, remove the citation",
        )


def _cites_invalid_hint(snapshot: Snapshot, item_id: str, target: str | None) -> str:
    claim = snapshot.claim(target or "")
    if claim is not None and claim.status is ClaimStatus.REFUTED:
        return f"remove the citation of {target}, then check that {item_id} still holds without it"
    named = ", ".join(claim.superseded_by) if claim is not None else ""
    return f"cite {named or 'the replacement claim'} instead"


def _dependency_issues(snapshot: Snapshot, deps: dict[str, list[DepResult]]) -> Iterator[Issue]:
    for item_id, results in deps.items():
        item = snapshot.items[item_id]
        if not _is_live(item):
            continue
        # Refuting or superseding the claims in a conflict is how its question settles it.
        settled = item.data.disputes if isinstance(item.data, Question) else []
        for result in results:
            code = _DEP_CODE.get((result.kind, result.status))
            if code is None or (code is Code.CITES_INVALID and result.target in settled):
                continue
            hint: str | None = None
            match code:
                case Code.CITES_CHANGED:
                    hint = f"check that {item_id} still holds, then `sothen clear {item_id}`"
                case Code.CITES_INVALID:
                    hint = _cites_invalid_hint(snapshot, item_id, result.target)
                case Code.STALE:
                    hint = "re-verify the basis and move recheck_by forward"
                case _:
                    pass
            yield Issue(code, item_id, result.reason, hint)
        # One issue per citing item, with the fix in the message: a new item often has many
        # unpinned citations, and one command pins them all.
        if targets := unpinned_targets(results):
            cited = ", ".join(targets)
            subject = (
                f"the citation of {cited} is"
                if len(targets) == 1
                else f"the citations of {cited} are"
            )
            yield Issue(
                Code.UNPINNED,
                item_id,
                f"{subject} not pinned yet; run `sothen clear --unpinned {item_id}`",
                None,
            )


def _cites_disputed(snapshot: Snapshot, disputes: dict[str, list[str]]) -> Iterator[Issue]:
    """An item that cites every claim in a conflict has weighed them, so it is not warned."""
    for item_id, item in snapshot.items.items():
        if not _is_live(item):
            continue
        cited = set(snapshot.targets(item_id))
        for question_id, claims in disputes.items():
            some = [c for c in claims if c in cited]
            missing = [c for c in claims if c not in cited]
            if question_id == item_id or not some or not missing:
                continue
            yield Issue(
                Code.CITES_DISPUTED,
                item_id,
                f"cites {', '.join(some)}, which {question_id} disputes,"
                f" but not {', '.join(missing)}",
                f"see {question_id}; until it settles the conflict, cite {', '.join(missing)}"
                " too if this item still holds with both sides weighed",
            )


def _is_active_claim(snapshot: Snapshot, claim_id: str) -> bool:
    claim = snapshot.claim(claim_id)
    return claim is not None and claim.status is ClaimStatus.ACTIVE


def _dispute_issues(snapshot: Snapshot, item_id: str, question: Question) -> Iterator[Issue]:
    if question.state is QuestionState.OPEN:
        for target in question.disputes:
            claim = snapshot.claim(target)
            if claim is None or claim.status is ClaimStatus.ACTIVE:
                continue
            if claim.status is ClaimStatus.SUPERSEDED:
                hint = f"name {', '.join(claim.superseded_by) or 'its replacement'} in disputes and evidence instead"
            else:
                hint = "record the outcomes and decide the question, or name another claim"
            yield Issue(
                Code.DISPUTED_INACTIVE,
                item_id,
                f"disputes {target}, which is {claim.status.value}",
                hint,
            )
    elif question.state is QuestionState.DECIDED:
        active = [c for c in question.disputes if _is_active_claim(snapshot, c)]
        if len(active) >= 2 and any(o.outcome is Outcome.TRUE for o in question.options):
            yield Issue(
                Code.DISPUTE_UNSETTLED,
                item_id,
                f"decided, but {', '.join(active)} are still active",
                "refute the claims found wrong, or supersede each with a claim that names its"
                " conditions; if the conflict cannot be settled, mark no hypothesis true",
            )


def _unknown_ignores(snapshot: Snapshot, config: Config) -> Iterator[Issue]:
    for item_id in sorted({g.item for g in config.ignores}):
        if item_id not in snapshot.items and item_id not in snapshot.broken:
            yield Issue(
                Code.UNKNOWN_IGNORE,
                item_id,
                f"an [[ignore]] entry names {item_id}, which does not exist",
                "remove the entry",
                Path(CONFIG_FILE),
            )


def _state_issues(snapshot: Snapshot) -> Iterator[Issue]:
    for item_id, state in snapshot.states.items():
        if item_id not in snapshot.items:
            if item_id not in snapshot.broken:
                yield Issue(
                    Code.ORPHAN_STATE,
                    item_id,
                    f"state/{item_id}.yml has no item",
                    "delete the state file",
                )
            continue
        cited = set(snapshot.targets(item_id))
        for target in sorted(set(state.accepted) - cited):
            yield Issue(
                Code.STALE_ACCEPT,
                item_id,
                f"state pins {target}, which {item_id} no longer cites",
                f"`sothen clear {item_id}`",
            )
        named = (
            {code for code, _, _ in pinned_parts(claim)}
            if (claim := snapshot.claim(item_id)) is not None
            else set[str]()
        )
        for code in sorted(set(state.parts) - named):
            yield Issue(
                Code.STALE_ACCEPT,
                item_id,
                f"state pins code part {code!r}, which {item_id} no longer names",
                f"`sothen clear {item_id}`",
            )


def _required_fields(config: Config, item: LedgerItem) -> Iterator[Issue]:
    for name in config.required.get(item.type, ()):
        value: object = getattr(item.data, name, None)
        if value is None or value == [] or value == "":
            yield Issue(
                Code.REQUIRED_FIELD,
                item.id,
                f"{name} is required by [required] in sothen.toml",
                None,
            )


def _unknown_channel(
    config: Config, item_id: str, where: str, channel: str | None
) -> Iterator[Issue]:
    if channel and config.channels and channel not in config.channels:
        yield Issue(
            Code.UNKNOWN_CHANNEL,
            item_id,
            f"{where}channel {channel!r} is not in the ledger's vocabulary",
            "use a [vocab] channel value from sothen.toml, or add it there",
        )


def _missing_recheck(config: Config, item_id: str, claim: Claim, kind: Basis) -> Iterator[Issue]:
    if kind in (Basis.OFFICIAL, Basis.SECONDARY):
        yield Issue(Code.NO_RECHECK, item_id, "web-sourced claim without recheck_by", None)
    elif kind is Basis.PERSONAL and (duration := config.personal_recheck) is not None:
        latest = max(
            e.said_on if isinstance(e, SaidBasis) else e.done_on
            for e in claim.basis
            if isinstance(e, SaidBasis | TestedBasis)
        )
        yield Issue(
            Code.NO_RECHECK,
            item_id,
            "personal claim without recheck_by",
            f"set recheck_by: {duration.after(latest).isoformat()} ([recheck] {PERSONAL_RECHECK} after {latest})",
        )


@dataclass(frozen=True)
class _Reads:
    """What git said about the paths, commits and code parts active claims name."""

    untracked: set[str]
    commits: dict[str, CommitResult]
    parts: dict[PartKey, PartResult | None]


def _claim_issues(
    snapshot: Snapshot,
    config: Config,
    bases: dict[str, DerivedBasis],
    reads: _Reads,
    today: date,
    item_id: str,
    claim: Claim,
) -> Iterator[Issue]:
    if claim.status is ClaimStatus.SUPERSEDED and not claim.superseded_by:
        yield Issue(
            Code.SUPERSEDED_WITHOUT_SUCCESSOR,
            item_id,
            "superseded claim without superseded_by",
            None,
        )
    if claim.status is not ClaimStatus.SUPERSEDED and claim.superseded_by:
        yield Issue(
            Code.SUCCESSOR_ON_ACTIVE,
            item_id,
            f"superseded_by is set but status is {claim.status.value}",
            None,
        )
    for index, entry in enumerate(claim.basis):
        if isinstance(entry, UrlBasis):
            yield from _unknown_channel(config, item_id, f"basis[{index}]: ", entry.channel)
    if claim.status is not ClaimStatus.ACTIVE:
        return
    derived = bases.get(item_id)
    if claim.snapshot_of is not None:
        if claim.recheck_by is not None:
            yield Issue(
                Code.SNAPSHOT_RECHECK,
                item_id,
                "claim has both snapshot_of and recheck_by",
                "remove recheck_by: a snapshot is about a past moment, so nothing about it goes"
                " stale",
            )
    elif claim.recheck_by is None and derived is not None:
        yield from _missing_recheck(config, item_id, claim, derived.kind)
    if len(claim.statement) > config.long_statement:
        yield Issue(
            Code.LONG_STATEMENT,
            item_id,
            f"statement is {len(claim.statement)} characters (limit {config.long_statement})",
            "keep the statement to one sentence; move explanation to `reasoning`",
        )
    if not claim.conclusion and not snapshot.cited_by.get(item_id):
        yield Issue(
            Code.CLAIM_UNUSED,
            item_id,
            "no question or claim cites this claim",
            "cite it from the item that rests on it, or delete it if nothing does",
        )
    yield from _reproduction_issues(config, reads.untracked, item_id, claim)
    if claim.snapshot_of is None:
        yield from _part_issues(snapshot, config, reads, item_id, claim)
    elif isinstance(claim.snapshot_of, str):
        yield from _snapshot_issues(config, reads, item_id, claim, claim.snapshot_of)
    else:
        yield from _dated_snapshot_issues(today, item_id, claim, claim.snapshot_of)


def _code_paths(claim: Claim) -> list[tuple[str, bool]]:
    """(path, must be a file) for each code entry. A code entry may name a folder, unless it
    names a part of a file."""
    return [(e.path, e.part is not None) for e in claim.basis if isinstance(e, CodeBasis)]


def _named_paths(claim: Claim) -> list[tuple[str, str, bool]]:
    """(field name, path, must be a file) for each path the claim names in the working tree. A
    snapshot's code entries are read at its commit instead."""
    named = [("reproduce", claim.reproduce, True)] if claim.reproduce is not None else []
    named += [("script", e.script, True) for e in claim.basis if isinstance(e, ScriptBasis)]
    if claim.snapshot_of is None:
        named += [("code", path, must_be_file) for path, must_be_file in _code_paths(claim)]
    return named


def _entry_dates(claim: Claim) -> list[tuple[str, date]]:
    dates: list[tuple[str, date]] = []
    for entry in claim.basis:
        match entry:
            case SaidBasis():
                dates.append(("said_on", entry.said_on))
            case TestedBasis():
                dates.append(("done_on", entry.done_on))
            case UrlBasis():
                dates.append(("accessed", entry.accessed))
            case _:
                pass
    return dates


def _dated_snapshot_issues(
    today: date, item_id: str, claim: Claim, moment: date
) -> Iterator[Issue]:
    """A snapshot of a date is read without git, so it cannot hold code entries (q-89sbp)."""
    if any(isinstance(e, CodeBasis) for e in claim.basis):
        yield Issue(
            Code.SNAPSHOT_NEEDS_COMMIT,
            item_id,
            f"snapshot_of is a date, {moment}, but the claim has code entries",
            "a snapshot of code names the commit it read in snapshot_of",
        )
    if moment > today:
        yield Issue(
            Code.SNAPSHOT_DATE,
            item_id,
            f"snapshot_of {moment} is in the future",
            "set it to the day the claim is about",
        )
    for field, day in _entry_dates(claim):
        if moment > day:
            yield Issue(
                Code.SNAPSHOT_DATE,
                item_id,
                f"snapshot_of {moment} is after the {field} {day} of a basis entry",
                "a moment comes before the test, statement or page that reports it: set"
                " snapshot_of to the day the claim is about",
            )


def _snapshot_issues(
    config: Config, reads: _Reads, item_id: str, claim: Claim, commit: str
) -> Iterator[Issue]:
    """Code entries are looked up at the commit, and only when git has it: a shallow clone may
    lack it, and outside a repo there is nothing to read (q-32vsf)."""
    for path, _ in _code_paths(claim):
        if any(PurePosixPath(path).match(glob) for glob in config.test_paths):
            yield Issue(
                Code.SNAPSHOT_CITES_TEST,
                item_id,
                f"code path {path!r} is a test file, but the claim has snapshot_of",
                "a claim that cites a test is about the code now: remove snapshot_of, or cite"
                " the code the snapshot read",
            )
    found = reads.commits.get(commit)
    if found is None or found.state is CommitState.UNKNOWN:
        return
    if found.state is CommitState.MISSING:
        yield Issue(
            Code.UNKNOWN_COMMIT,
            item_id,
            f"snapshot_of: {found.problem}",
            "fix the hash; a commit lost to a squash merge is on the main branch under a new hash",
        )
        return
    project = config.root.parent
    for path, must_be_file in _code_paths(claim):
        problem = path_at_commit(project, commit, path, must_be_file)
        if problem is not None:
            yield Issue(
                Code.MISSING_PATH,
                item_id,
                f"code path {path!r} {problem}",
                "paths are relative to the folder that holds sothen/",
            )
    for code, path, _ in named_parts(claim):
        if path_at_commit(project, commit, path, must_be_file=True) is not None:
            continue
        result = reads.parts.get((code, commit))
        if result is not None and result.hash is None:
            yield Issue(
                Code.PART_MISSING,
                item_id,
                f"code part {code!r} at commit {commit}: {result.problem}",
                "fix the name to the one the file had at that commit",
            )


def _part_issues(
    snapshot: Snapshot, config: Config, reads: _Reads, item_id: str, claim: Claim
) -> Iterator[Issue]:
    """A part of a missing or untracked file is not looked for: those paths are flagged already."""
    state = snapshot.states.get(item_id)
    unpinned: list[str] = []
    for code, path, _ in pinned_parts(claim):
        if path in reads.untracked or _path_problem(config.root.parent, path, must_be_file=True):
            continue
        result = reads.parts.get((code, None))
        if result is None:
            continue
        if result.hash is None:
            yield Issue(
                Code.PART_MISSING,
                item_id,
                f"code part {code!r}: {result.problem}",
                "fix the name if it was renamed or moved; if the part is gone, edit the claim",
            )
            continue
        pinned = state.parts.get(code) if state is not None else None
        if pinned is None:
            unpinned.append(code)
        elif pinned != result.hash:
            yield Issue(
                Code.PART_CHANGED,
                item_id,
                f"code part {code!r} changed since the last clear",
                f"check that {item_id} still holds with the part as it is now, then"
                f" `sothen clear {item_id}`",
            )
    if unpinned:
        subject = "the code part" if len(unpinned) == 1 else "the code parts"
        verb = "is" if len(unpinned) == 1 else "are"
        yield Issue(
            Code.UNPINNED,
            item_id,
            f"{subject} {', '.join(unpinned)} {verb} not pinned yet;"
            f" run `sothen clear --unpinned {item_id}`",
            None,
        )


def _reproduction_issues(
    config: Config, untracked: set[str], item_id: str, claim: Claim
) -> Iterator[Issue]:
    """Only active claims: a dead claim's scripts may be deleted with it."""
    scripts = [e.script for e in claim.basis if isinstance(e, ScriptBasis)]
    observed = any(isinstance(e, RunBasis | DatasetBasis) for e in claim.basis)
    if observed and claim.reproduce is None and not scripts:
        yield Issue(
            Code.NO_REPRODUCTION,
            item_id,
            "claim rests on a run or dataset but names no way to reproduce it",
            "set `reproduce`, or add a `script` basis entry",
        )
    project = config.root.parent
    for field_name, path, must_be_file in _named_paths(claim):
        problem = _path_problem(project, path, must_be_file)
        if problem is not None:
            yield Issue(
                Code.MISSING_PATH,
                item_id,
                f"{field_name} path {path!r} {problem}",
                "paths are relative to the folder that holds sothen/",
            )
        elif path in untracked:
            yield Issue(
                Code.UNTRACKED_PATH,
                item_id,
                f"{field_name} path {path!r} is not tracked by git",
                "commit it with the project, so a clone has it",
            )


def _untracked_paths(snapshot: Snapshot, config: Config) -> set[str]:
    """Paths named by active claims that exist but that git does not track. A folder counts as
    tracked when git tracks a file in it. Empty when git is missing or the project is not in a
    repo, since then there is nothing to commit to."""
    project = config.root.parent
    paths = {
        path
        for item in snapshot.items.values()
        if isinstance(item.data, Claim) and item.data.status is ClaimStatus.ACTIVE
        for _, path, must_be_file in _named_paths(item.data)
        if _path_problem(project, path, must_be_file) is None
    }
    git = shutil.which("git")
    if not paths or git is None:
        return set()
    normal = {path: os.path.normpath(path) for path in paths}
    try:
        # Files in the index count, so `git add` clears the warning before the commit.
        result = subprocess.run(
            [git, "--literal-pathspecs", "-C", str(project), "ls-files", "-z", "--"]
            + sorted(set(normal.values())),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if result.returncode != 0:
        return set()
    tracked = [name for name in result.stdout.split("\0") if name]

    def is_tracked(path: str) -> bool:
        if path == ".":
            return bool(tracked)
        return any(name == path or name.startswith(path + "/") for name in tracked)

    return {path for path, norm in normal.items() if not is_tracked(norm)}


def _path_problem(project: Path, path: str, must_be_file: bool) -> str | None:
    # Checked by its text, not resolved, so a symlink inside the project that points out of it
    # is still allowed.
    relative = Path(os.path.normpath(path))
    if relative.is_absolute() or relative.parts[:1] == ("..",):
        return f"is outside {project}"
    target = project / relative
    if not target.exists():
        return f"does not exist under {project}"
    if must_be_file and not target.is_file():
        return "is not a file"
    return None


def _source_issues(
    snapshot: Snapshot, config: Config, item_id: str, source: Source
) -> Iterator[Issue]:
    if source.source_type in (SourceType.OFFICIAL, SourceType.SECONDARY):
        if not (source.url or source.local_copy):
            yield Issue(
                Code.SOURCE_INCOMPLETE,
                item_id,
                f"{source.source_type.value} source without url or local_copy",
                None,
            )
        if not source.publisher:
            yield Issue(
                Code.SOURCE_INCOMPLETE,
                item_id,
                f"{source.source_type.value} source without publisher",
                None,
            )
    yield from _unknown_channel(config, item_id, "", source.channel)
    if not snapshot.cited_by.get(item_id):
        yield Issue(
            Code.SOURCE_UNUSED,
            item_id,
            "no claim cites this source",
            "cite it from the claim that rests on it, or delete it if nothing does",
        )


def _duplicates(ids: list[str]) -> list[str]:
    seen: set[str] = set()
    return sorted({i for i in ids if i in seen or seen.add(i)})


_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_DECIMAL = re.compile(r"0(?:\.\d+)?|1(?:\.0+)?|\.\d+")
PRIOR_SUM_SLACK = 1.0  # percentage points; lets 33% three times pass


def prior_percent(text: str) -> float | None:
    """A prior as a percentage, or None if it is not `N%` or a decimal from 0 to 1."""
    text = text.strip()
    if match := _PERCENT.fullmatch(text):
        value = float(match.group(1))
        return value if value <= 100 else None
    if _DECIMAL.fullmatch(text):
        return float(text) * 100
    return None


def _prior_issues(item_id: str, question: Question) -> Iterator[Issue]:
    percents: list[float] = []
    for option in question.options:
        if option.prior is None or not option.prior.strip():
            continue
        percent = prior_percent(option.prior)
        if percent is None:
            yield Issue(
                Code.BAD_PRIOR,
                item_id,
                f"hypothesis {option.id}: prior {option.prior!r} is not a probability",
                "write a percentage such as 30% or a decimal from 0 to 1",
            )
        else:
            percents.append(percent)
    if percents and len(percents) == len(question.options):
        total = sum(percents)
        if abs(total - 100) > PRIOR_SUM_SLACK:
            yield Issue(
                Code.PRIORS_SUM,
                item_id,
                f"priors sum to {total:g}%",
                "the hypotheses are rivals: add one for something not listed, or rescale",
            )


def _question_issues(
    snapshot: Snapshot,
    config: Config,
    bases: dict[str, DerivedBasis],
    today: date,
    item_id: str,
    question: Question,
) -> Iterator[Issue]:
    option_ids = [o.id for o in question.options]
    kinds = {c.id: c.kind for c in question.criteria}
    choose = question.mode is Mode.CHOOSE

    if not option_ids:
        yield Issue(Code.NO_OPTIONS, item_id, "options must be a non-empty list", None)
    for duplicate in _duplicates(option_ids):
        yield Issue(Code.DUPLICATE_OPTION, item_id, f"option {duplicate} appears twice", None)
    for duplicate in _duplicates([c.id for c in question.criteria]):
        yield Issue(Code.DUPLICATE_CRITERION, item_id, f"criterion {duplicate} appears twice", None)
    if choose and not question.criteria:
        yield Issue(Code.NO_CRITERIA, item_id, "a choose question needs criteria", None)
    for option in question.options:
        if choose:
            extra = [n for n in ("prior", "moves_if", "outcome") if getattr(option, n) is not None]
            if extra:
                yield Issue(
                    Code.MODE_FIELD,
                    item_id,
                    f"option {option.id}: {', '.join(extra)} belong to explain mode",
                    None,
                )
        elif not option.text:
            yield Issue(Code.MODE_FIELD, item_id, f"hypothesis {option.id} needs text", None)
    if not choose:
        yield from _prior_issues(item_id, question)
    elif question.disputes:
        yield Issue(
            Code.MODE_FIELD,
            item_id,
            "disputes belongs to explain mode",
            "`sothen dispute` writes an explain question for a conflict",
        )
    yield from _dispute_issues(snapshot, item_id, question)

    for index, evidence in enumerate(question.evidence):
        where = f"evidence[{index}] ({evidence.claim})"
        for option_id in evidence.option_ids:
            if option_id not in option_ids:
                yield Issue(
                    Code.UNKNOWN_OPTION, item_id, f"{where}: unknown option {option_id}", None
                )
        if choose and evidence.criterion is None:
            yield Issue(
                Code.UNKNOWN_CRITERION,
                item_id,
                f"{where}: evidence in a choose question needs a criterion",
                "for a fact the whole choice rests on, list the claim in holds_if or breaks_if",
            )
        elif evidence.criterion is not None and evidence.criterion not in kinds:
            yield Issue(
                Code.UNKNOWN_CRITERION,
                item_id,
                f"{where}: unknown criterion {evidence.criterion}",
                None,
            )
        if evidence.effect is not Effect.RULES_OUT:
            continue
        if not evidence.option_ids:
            yield Issue(
                Code.RULES_OUT_NEEDS_OPTION, item_id, f"{where}: rules_out needs an option", None
            )
            continue
        if choose and kinds.get(evidence.criterion or "") is not CriterionKind.MUST:
            yield Issue(
                Code.RULES_OUT_NEEDS_MUST,
                item_id,
                f"{where}: rules_out is only allowed on a must criterion",
                "use effect: against for consider criteria",
            )
            continue
        derived = bases.get(evidence.claim)
        claim = snapshot.claim(evidence.claim)
        if (
            derived is not None
            and claim is not None
            and claim.status is ClaimStatus.ACTIVE
            and derived.effective not in config.can_rule_out
        ):
            yield Issue(
                Code.WEAK_RULES_OUT,
                item_id,
                f"{where}: basis {derived.effective.value} cannot rule out {', '.join(evidence.option_ids)}",
                f"allowed: {', '.join(sorted(b.value for b in config.can_rule_out))}",
            )

    for check in question.open_checks:
        if check.option is not None and check.option not in option_ids:
            yield Issue(
                Code.UNKNOWN_OPTION, item_id, f"open check: unknown option {check.option}", None
            )
        if check.criterion is not None and check.criterion not in kinds:
            yield Issue(
                Code.UNKNOWN_CRITERION,
                item_id,
                f"open check: unknown criterion {check.criterion}",
                None,
            )

    for field_name, targets in (("holds_if", question.holds_if), ("breaks_if", question.breaks_if)):
        for target in targets:
            claim = snapshot.claim(target)
            if (
                claim is not None
                and claim.snapshot_of is not None
                and question.state is not QuestionState.WITHDRAWN
            ):
                yield Issue(
                    Code.SNAPSHOT_STANDING,
                    item_id,
                    f"{field_name} {target} has snapshot_of, so it is about a past moment",
                    f"if the choice needs {target} to hold today, remove its snapshot_of; if it"
                    " led to the choice, cite it as evidence instead",
                )

    for target in question.breaks_if:
        derived = bases.get(target)
        if derived is not None and derived.effective in config.weak:
            yield Issue(
                Code.BREAKS_IF_WEAK,
                item_id,
                f"breaks_if {target} rests on a {derived.effective.value} basis",
                None,
            )

    if question.state is QuestionState.DECIDED:
        yield from _decided_issues(snapshot, config, bases, today, item_id, question, option_ids)
    else:
        present = [
            n for n in ("chosen", "probability", "decided_on") if getattr(question, n) is not None
        ]
        if present:
            yield Issue(
                Code.UNDECIDED_HAS_CHOICE,
                item_id,
                f"{question.state.value} question has {', '.join(present)}",
                "set state: decided, or clear these fields",
            )
        if question.state is QuestionState.OPEN and not question.evidence:
            yield Issue(Code.NO_EVIDENCE, item_id, "no evidence yet", None)


def _decided_issues(
    snapshot: Snapshot,
    config: Config,
    bases: dict[str, DerivedBasis],
    today: date,
    item_id: str,
    question: Question,
    option_ids: list[str],
) -> Iterator[Issue]:
    if question.chosen is not None and question.chosen not in option_ids:
        yield Issue(
            Code.UNKNOWN_OPTION, item_id, f"chosen option {question.chosen} is not in options", None
        )
    if question.revisit is not None and question.revisit < today:
        yield Issue(Code.REVISIT_DUE, item_id, f"revisit date {question.revisit} has passed", None)
    if question.mode is Mode.EXPLAIN:
        if all(o.outcome in (None, Outcome.OPEN) for o in question.options):
            yield Issue(
                Code.EXPLAIN_UNRESOLVED,
                item_id,
                "decided, but every hypothesis outcome is open",
                None,
            )
        return
    missing = [n for n in ("chosen", "decided_on") if getattr(question, n) is None]
    if missing:
        yield Issue(
            Code.DECISION_INCOMPLETE,
            item_id,
            f"decided question without {', '.join(missing)}",
            None,
        )
    unforecast = [n for n in ("probability", "revisit") if getattr(question, n) is None]
    if unforecast:
        yield Issue(
            Code.DECISION_WITHOUT_FORECAST,
            item_id,
            f"decided question without {', '.join(unforecast)}",
            None,
        )
    if question.open_checks:
        left = len(question.open_checks)
        yield Issue(
            Code.DECIDED_OPEN_CHECKS,
            item_id,
            f"decided with {left} open check{'s' if left > 1 else ''} left",
            "do each open check and remove it, or remove the ones that no longer matter",
        )
    if question.chosen is None or question.chosen not in option_ids:
        return
    eliminated = ruled_out(snapshot, config, bases, question)
    if question.chosen in eliminated:
        yield Issue(
            Code.CHOSEN_RULED_OUT,
            item_id,
            f"chosen option {question.chosen} is ruled out by {', '.join(eliminated[question.chosen])}",
            None,
        )
    support = next(
        s for s in option_support(snapshot, config, bases, question) if s.option == question.chosen
    )
    if support.supports == 0:
        yield Issue(
            Code.CHOSEN_WEAK_SUPPORT,
            item_id,
            f"chosen option {question.chosen} has no supporting evidence",
            None,
        )
    elif len(support.weak_support) == support.supports:
        yield Issue(
            Code.CHOSEN_WEAK_SUPPORT,
            item_id,
            f"all support for chosen option {question.chosen} is weak: {', '.join(support.weak_support)}",
            None,
        )
    for criterion in question.criteria:
        if criterion.kind is not CriterionKind.MUST:
            continue
        if not any(
            e.criterion == criterion.id
            and e.effect is Effect.SUPPORTS
            and question.chosen in e.option_ids
            for e in question.evidence
        ):
            yield Issue(
                Code.CHOSEN_MUST_UNSUPPORTED,
                item_id,
                f"no evidence supports chosen option {question.chosen} on must criterion {criterion.id}",
                None,
            )


def _repeated_urls(snapshot: Snapshot) -> Iterator[Issue]:
    users: dict[str, list[str]] = {}
    for item_id, item in snapshot.items.items():
        if isinstance(item.data, Claim):
            for url in dict.fromkeys(
                e.url.strip() for e in item.data.basis if isinstance(e, UrlBasis)
            ):
                users.setdefault(url, []).append(item_id)
    for url, claim_ids in sorted(users.items()):
        if len(claim_ids) >= REPEATED_URL_MIN:
            yield Issue(
                Code.REPEATED_URL,
                None,
                f"{url} is inline in {len(claim_ids)} claims: {', '.join(claim_ids)}",
                "consider a source item (`sothen new source`) cited with `source:`",
            )


def _review_issues(snapshot: Snapshot) -> Iterator[Issue]:
    for item_id in snapshot.items:
        state = snapshot.states.get(item_id)
        if state is None or state.reviewed is None:
            yield Issue(Code.UNREVIEWED, item_id, "never reviewed", None)
        elif state.reviewed.fingerprint != snapshot.fingerprints[item_id]:
            yield Issue(
                Code.UNREVIEWED, item_id, f"changed since its review on {state.reviewed.date}", None
            )
