"""The text `sothen show` prints."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

import typer

from sothen.analysis import option_support
from sothen.deps import DepStatus
from sothen.graph import Branch
from sothen.issues import Severity
from sothen.model import (
    Claim,
    ClaimStatus,
    Effect,
    ItemType,
    Outcome,
    Question,
    QuestionState,
    Source,
    item_type_of,
)
from sothen.rules import Assessment

_MARK = {Effect.SUPPORTS: "+", Effect.AGAINST: "-", Effect.RULES_OUT: "X"}
NO_OPTION = "(no option)"
NO_CRITERION = "(no criterion)"


class FocusError(ValueError):
    pass


@dataclass(frozen=True)
class Focus:
    """Which options and criteria of a question to show; empty means all."""

    options: frozenset[str] = frozenset()
    criteria: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.options or self.criteria)


def _label(assessment: Assessment, item_id: str) -> str:
    item = assessment.snapshot.items.get(item_id)
    return f"{item_id}  {item.title}" if item is not None else f"{item_id}  (missing)"


def _basis(assessment: Assessment, claim_id: str) -> str:
    derived = assessment.bases.get(claim_id)
    if derived is None:
        return "-"
    if derived.effective is not derived.kind:
        return f"{derived.kind.value} (as weak as {derived.effective.value})"
    return derived.kind.value


def _tree_lines(assessment: Assessment, branches: list[Branch], depth: int) -> list[str]:
    lines: list[str] = []
    for branch in branches:
        above = "  (shown above)" if branch.shown_above else ""
        lines.append("  " * depth + _label(assessment, branch.item_id) + above)
        lines += _tree_lines(assessment, branch.citers, depth + 1)
    return lines


def _reviewed(assessment: Assessment, item_id: str) -> str:
    stamp = (
        assessment.snapshot.states[item_id].reviewed if assessment.is_reviewed(item_id) else None
    )
    if stamp is None:
        return "no"
    return f"yes, {stamp.date}" + (f" by {stamp.by}" if stamp.by else "")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _keys(
    declared: list[str], used: Iterable[str | None], chosen: frozenset[str], keep_none: bool
) -> list[str | None]:
    """Declared IDs in order, then IDs used but not declared, then None if used and either nothing
    is chosen or `keep_none`. Undeclared IDs are `check` errors, but `show` still lists what cites
    them."""
    used = list(used)
    keys: list[str | None] = list(dict.fromkeys([*declared, *(u for u in used if u is not None)]))
    if chosen:
        keys = [k for k in keys if k in chosen]
    if None in used and (keep_none or not chosen):
        keys.append(None)
    return keys


def _layout(question: Question, focus: Focus) -> tuple[list[str | None], list[str | None]]:
    columns = _keys(
        [o.id for o in question.options],
        [
            *(o for e in question.evidence for o in (e.option_ids or [None])),
            *(c.option for c in question.open_checks),
        ],
        focus.options,
        # Evidence with no option is about the criterion, so it stays beside any option shown.
        keep_none=True,
    )
    rows = _keys(
        [c.id for c in question.criteria],
        [*(e.criterion for e in question.evidence), *(c.criterion for c in question.open_checks)],
        focus.criteria,
        keep_none=False,
    )
    return columns, rows


def check_focus(question: Question, focus: Focus) -> None:
    for kind, chosen, declared in (
        ("option", focus.options, {o.id for o in question.options}),
        ("criterion", focus.criteria, {c.id for c in question.criteria}),
    ):
        unknown = sorted(chosen - declared)
        if unknown:
            raise FocusError(f"no such {kind} on this question: {', '.join(unknown)}")


def _matrix(question: Question, focus: Focus) -> list[str]:
    columns, rows = _layout(question, focus)
    if not columns or not rows:
        return []
    marks: dict[tuple[str | None, str | None], Counter[Effect]] = {}
    for evidence in question.evidence:
        for option in evidence.option_ids or [None]:
            marks.setdefault((option, evidence.criterion), Counter())[evidence.effect] += 1
    checks = Counter((c.option, c.criterion) for c in question.open_checks)
    kinds = {c.id: c.kind.value for c in question.criteria}

    def cell(option: str | None, criterion: str | None) -> str:
        counts = marks.get((option, criterion), Counter())
        parts = [f"{_MARK[effect]}{counts[effect]}" for effect in Effect if counts[effect]]
        if checks[(option, criterion)]:
            parts.append(f"?{checks[(option, criterion)]}")
        return " ".join(parts) or "."

    def row_label(criterion: str | None) -> str:
        if criterion is None:
            return NO_CRITERION
        return f"{criterion} ({kinds[criterion]})" if criterion in kinds else criterion

    table = [["criterion", *(o or NO_OPTION for o in columns)]]
    table += [[row_label(r), *(cell(o, r) for o in columns)] for r in rows]
    widths = [max(len(line[i]) for line in table) for i in range(len(table[0]))]
    lines = ["  matrix (+ supports, - against, X rules out, ? open checks):"]
    lines += [
        "    " + "  ".join(text.ljust(w) for text, w in zip(line, widths, strict=True)).rstrip()
        for line in table
    ]
    return lines


def _claim_line(assessment: Assessment, claim_id: str) -> str:
    claim = assessment.snapshot.claim(claim_id)
    if claim is None:
        return f"    {claim_id} (missing)"
    status = f" [{claim.status.value}]" if claim.status is not ClaimStatus.ACTIVE else ""
    status += f" [at {claim.snapshot_label}]" if claim.snapshot_of is not None else ""
    status += "".join(f" [disputed in {q}]" for q in assessment.disputed_in(claim_id))
    return f"    {claim_id} [{_basis(assessment, claim_id)}]{status} {_one_line(claim.statement)}"


def _evidence(assessment: Assessment, question: Question, focus: Focus) -> list[str]:
    """One entry per claim, so a claim cited for several options is read once. A citation line
    joins the options that share its effect, criterion and note."""
    columns, rows = _layout(question, focus)
    kinds = {c.id: c.kind.value for c in question.criteria}
    uses: dict[str, dict[tuple[Effect, str | None, str | None], list[str | None]]] = {}
    for evidence in question.evidence:
        if evidence.criterion not in rows:
            continue
        options = [o for o in evidence.option_ids or [None] if o in columns]
        if options:
            key = (evidence.effect, evidence.criterion, evidence.note)
            uses.setdefault(evidence.claim, {}).setdefault(key, []).extend(options)
    # Claims follow the criteria they bear on, so one option's case reads in criterion order.
    order = sorted(uses, key=lambda c: min(rows.index(k[1]) for k in uses[c]))
    stands: dict[str, list[str]] = {}
    if not focus:
        for field, claims in (("holds_if", question.holds_if), ("breaks_if", question.breaks_if)):
            for claim_id in claims:
                stands.setdefault(claim_id, []).append(field)
    order += [c for c in stands if c not in uses]

    lines = ["  evidence (+ supports, - against, X rules out):"]
    for claim_id in order:
        lines.append(_claim_line(assessment, claim_id))
        for (effect, criterion, note), options in uses.get(claim_id, {}).items():
            label = (
                NO_CRITERION
                if criterion is None
                else f"{criterion} ({kinds.get(criterion, 'undeclared')})"
            )
            names = ", ".join(dict.fromkeys(o or NO_OPTION for o in options))
            lines.append(f"      {_MARK[effect]} {label}: {names}")
            if note:
                lines.append(f"          note: {_one_line(note)}")
        lines += [f"      {field}" for field in stands.get(claim_id, [])]
    checks = [
        f"    ? {c.option or NO_OPTION} / {c.criterion or NO_CRITERION}: {_one_line(c.text)}"
        for c in question.open_checks
        if c.option in columns and c.criterion in rows
    ]
    if len(lines) == 1:
        lines = ["  evidence: none"]
    if checks:
        lines += ["  open checks:", *checks]
    return lines


def overview_lines(assessment: Assessment) -> list[str]:
    """One line per question: open ones first, then decided, newest first, then withdrawn. The
    title comes last and nothing is cut, so a line is whole for grep (q-s99mw)."""
    states = list(QuestionState)
    questions = [
        (item_id, item.data)
        for item_id, item in sorted(assessment.snapshot.items.items())
        if isinstance(item.data, Question)
    ]
    questions.sort(key=lambda q: q[1].decided_on or date.min, reverse=True)
    questions.sort(key=lambda q: states.index(q[1].state))

    def flags(item_id: str) -> str:
        # The report puts errors first. Naming only the first code keeps one question with many
        # from widening every line.
        issues = assessment.report.for_item(item_id)
        codes = list(dict.fromkeys(i.code.value for i in issues if i.severity is not Severity.INFO))
        more = f"+{len(codes) - 1}" if len(codes) > 1 else ""
        return codes[0] + more if codes else "-"

    def answer(question: Question) -> str:
        true = [o.id for o in question.options if o.outcome is Outcome.TRUE]
        return question.chosen or ",".join(true) or "-"

    # A question that failed to load may hold a decision, so it is listed, not left out.
    rows = [
        [item_id, "unreadable", flags(item_id), "-", "run sothen check"]
        for item_id in sorted(assessment.snapshot.broken)
        if item_type_of(item_id) is ItemType.QUESTION
    ]
    rows += [
        [item_id, q.state.value, flags(item_id), answer(q), _one_line(q.title)]
        for item_id, q in questions
    ]
    if not rows:
        return ["no questions yet"]
    rows.insert(0, ["question", "state", "flags", "chosen", "title"])
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
    lines: list[str] = []
    for index, row in enumerate(rows):
        cells = [text.ljust(width) for text, width in zip(row, widths, strict=False)]
        if index == 0:
            lines.append(typer.style("  ".join([*cells, row[-1]]), bold=True))
            continue
        if row[2] != "-":
            cells[2] = typer.style(cells[2], fg=typer.colors.YELLOW)
        lines.append("  ".join([*cells, row[-1]]))
    return lines


def disturbed_lines(assessment: Assessment) -> list[str]:
    """Asks which questions a new or edited claim could disturb, so that its author finds the old
    claims it replaces (q-9u8eq). Empty when there is no such claim or no question."""
    snapshot = assessment.snapshot
    if not any(item_type_of(i) is ItemType.QUESTION for i in {*snapshot.items, *snapshot.broken}):
        return []
    lines: list[str] = []
    if new := assessment.new_claims:
        one = len(new) == 1
        old = "the new one replaces or contradicts" if one else "the new ones replace or contradict"
        lines += [
            (
                f"New {'claim' if one else 'claims'}: {', '.join(new)}. "
                f"Which of these questions could {'it' if one else 'they'} disturb?"
            ),
            f"Before clearing, open only those with `sothen show ID --evidence` and look for claims {old}.",
            *(f"  {line}" for line in overview_lines(assessment)),
        ]
    if edited := assessment.edited_claims:
        one = len(edited) == 1
        lines.append(
            f"Edited {'claim' if one else 'claims'}: {', '.join(edited)}. If the meaning changed, "
            f"check which other questions {'it' if one else 'they'} could disturb "
            "(`sothen show` lists them)."
        )
    return lines


def show_lines(
    assessment: Assessment,
    item_id: str,
    focus: Focus = Focus(),
    evidence: bool = False,
    matrix: bool = False,
) -> list[str]:
    """With `matrix` or `evidence`, a question prints only its title line and those sections."""
    snapshot = assessment.snapshot
    item = snapshot.items[item_id]
    if (focus or evidence or matrix) and not isinstance(item.data, Question):
        raise FocusError("--matrix, --evidence, --option and --criterion apply only to questions")
    lines = [f"{item_id}  [{item.type.value}]  {item.title}"]
    if isinstance(item.data, Question) and (matrix or evidence):
        check_focus(item.data, focus)
        if matrix:
            lines += _matrix(item.data, focus) or ["  matrix: none"]
        if evidence:
            lines += _evidence(assessment, item.data, focus)
        return lines
    lines.append(f"  file: {item.path}")
    lines.append(f"  reviewed: {_reviewed(assessment, item_id)}")
    match item.data:
        case Claim() as claim:
            lines += [
                f"  statement: {claim.statement}",
                f"  status: {claim.status.value}   basis: {_basis(assessment, item_id)}   recheck_by: {claim.recheck_by or '-'}",
            ]
            if claim.snapshot_commit is not None:
                lines.append(f"  snapshot of: commit {claim.snapshot_commit}")
            elif claim.snapshot_of is not None:
                lines.append(f"  snapshot of: {claim.snapshot_label}")
            if claim.superseded_by:
                lines.append(f"  superseded by: {', '.join(claim.superseded_by)}")
            for question_id in assessment.disputed_in(item_id):
                others = [c for c in assessment.disputes[question_id] if c != item_id]
                lines.append(f"  disputed in {question_id} by {', '.join(others)}")
            if claim.reproduce:
                lines.append(f"  reproduce: {claim.reproduce}")
        case Question() as question:
            check_focus(question, focus)
            lines.append(f"  question: {question.question}")
            lines.append(f"  mode: {question.mode.value}   state: {question.state.value}")
            if question.disputes:
                lines.append(f"  disputes: {', '.join(question.disputes)}")
            if question.chosen:
                lines.append(
                    f"  chosen: {question.chosen} ({question.probability or 'no probability'})"
                )
            texts = {o.id: o.text for o in question.options}
            for support in option_support(snapshot, assessment.config, assessment.bases, question):
                if focus.options and support.option not in focus.options:
                    continue
                status = (
                    f"ruled out by {', '.join(support.ruled_out_by)}"
                    if support.ruled_out_by
                    else "in play"
                )
                weak = (
                    f", weak support: {', '.join(support.weak_support)}"
                    if support.weak_support
                    else ""
                )
                lines.append(
                    f"    option {support.option}: {status}; {support.supports} supporting{weak}"
                )
                text = texts.get(support.option)
                if text:
                    lines.append(f"      {_one_line(text)}")
            lines += _matrix(question, focus)
            criteria = [
                c
                for c in question.criteria
                if c.text and (not focus.criteria or c.id in focus.criteria)
            ]
            if criteria:
                lines.append("  criteria:")
                lines += [
                    f"    {c.id} ({c.kind.value}): {_one_line(c.text or '')}" for c in criteria
                ]
            if evidence:
                lines += _evidence(assessment, question, focus)
        case Source() as source:
            lines.append(f"  source_type: {source.source_type.value}   url: {source.url or '-'}")
    dependencies = assessment.deps.get(item_id, [])
    if dependencies:
        listed = [d for d in dependencies if d.status is not DepStatus.OK]
        unchanged = len(dependencies) - len(listed)
        if listed:
            lines.append(
                "  depends on" + (f" ({unchanged} more unchanged)" if unchanged else "") + ":"
            )
            lines += [f"    [{d.status.value}] {d.reason}" for d in listed]
        else:
            lines.append(f"  depends on: {unchanged} unchanged")
    tree = snapshot.downstream_tree(item_id)
    if tree:
        lines.append("  cited by (indented: what cites that):")
        lines += _tree_lines(assessment, tree, 2)
    upstream = sorted(assessment.affected.get(item_id, ()))
    if upstream:
        lines.append(f"  possibly affected: upstream {', '.join(upstream)} flagged")
    issues = [i for i in assessment.report.for_item(item_id) if i.severity is not Severity.INFO]
    if issues:
        lines.append("  issues:")
        lines += [f"    {i.severity.value}: {i.code.value}: {i.message}" for i in issues]
    return lines
