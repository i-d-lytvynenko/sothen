"""The `sothen` command."""

import os
from datetime import date
from enum import StrEnum
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from pydantic import TypeAdapter, ValidationError

from sothen import actions, edit
from sothen.config import (
    LEDGER_DIR,
    Config,
    ConfigError,
    config_template,
    find_root,
    load_config,
)
from sothen.github import annotation
from sothen.graph import Snapshot
from sothen.issues import CheckOutput, Code, Issue, JsonIssue, Severity, Summary
from sothen.model import Claim, ClaimStatus, ItemType, Mode, SnapshotOf, item_type_of
from sothen.reference import check_reference, field_reference
from sothen.rules import assess
from sothen.show import Focus, FocusError, disturbed_lines, overview_lines, show_lines
from sothen.store import AGENTS_FILE, create_dispute, create_items, init_ledger, load, mint_ids

# The guide for agents lives in the help text so it changes with the code; `--help` is what an
# agent tries first on an unknown command.
GUIDE = """A ledger of sources, claims and questions, kept as YAML files in sothen/.

**Workflow**

1. `sothen new claim|source|question` writes template files with fresh IDs. Scripts that write
   files in bulk take IDs from `sothen id`.
2. Fill in the templates. `sothen new TYPE --help` lists the fields of that item type.
3. Run `sothen check` and fix every error. `sothen check --help` lists the issue codes, and
   `sothen show ID` explains one item.
4. When `check` says a cited item changed, confirm the citing item still holds, edit it if not,
   then run `sothen clear ID`.
5. When `check` lists the questions after you add a claim, open the few it could disturb, settle
   any conflict (see Rules), then run `sothen clear ID` on each item you edited.
6. Commit sothen/ with the rest of the work, state/ included.

To find what the ledger already says on a topic, run `sothen show`, which lists every question
on one line, then `sothen show ID`. A claim that no question cites is not listed, so search
sothen/claims/ before adding a claim, so as not to repeat one.

**Files**

sothen/ holds sothen.toml (settings, explained by its comments), sources/, claims/ and
questions/ with one YAML file per item, and state/, which only `clear`, `review` and `delete`
write. The file name is the item's ID. Quote text that YAML would read as a number, date or
yes/no, and text that contains ` #`, which starts a comment. An ID written in text links to that
item in the viewer but does not cite it.

Change a field of an existing item with `sothen set ID FIELD=VALUE`, which checks the result
before it writes and keeps the file's layout; `sothen set --help` shows how to pick, add and
remove list entries.

**Rules**

- `sothen review` records that a person read the item. Agents do not run it.
- Do not write an ID by hand. `new` and `id` pick IDs at random and skip ones already taken;
  an ID typed by hand can overwrite an item or clash with one added on another branch.
- Delete a claim or source that nothing needs with `sothen delete ID`. When a claim turns out
  wrong or outdated, set its `status` to `refuted`, or to `superseded` with `superseded_by`, and
  say why, so the record stays. A question that ends without an answer gets `state: withdrawn`.
- One fact per claim, with its unit and period. Citations, recheck dates and change flags apply
  to a whole claim, so two facts in one claim go stale together, and a number without its unit
  and period cannot be checked again.
- A claim about a fixed past moment that no commit marks, such as a one-time test, a report of
  what happened or a survey result, is a snapshot: write its title and statement in the past
  tense and put the day of that moment in `snapshot_of`. A snapshot, of code or of a day, takes
  no `recheck_by`; `sothen new claim --snapshot` with a commit or a date writes its template. A
  claim about something that can still change, such as a person's plan or a page's current
  content, takes no `snapshot_of`.
- When a new claim contradicts an old one, refute the old one if its evidence never held, or
  supersede it if it is outdated or the new evidence is clearly stronger. Otherwise run
  `sothen dispute OLD NEW`, which writes a question about the conflict, and settle it there.
- The ledger holds only what is true or false. Handoff notes and to-do lists go elsewhere; a
  task that belongs to one question is an `open_checks` entry on it.
- This project's own rules, if any, are in sothen/AGENTS.md. Read it before writing items.

**Code projects**

- Write each part of the project a finding rests on as its own claim: what a module does, a
  setting, an input file, how results are measured, a library where a belief rests on its
  version. Write the design choices and assumptions a finding rests on as claims too, not as
  text in `reasoning`. Point a part at its files with `code` basis entries, and name the
  function after `::`, such as `src/store.py::load`, so `check` fails when it is renamed or gone.
- A finding cites each part directly. Flags reach direct citers only, so a claim that bundles
  several parts hides their changes from the findings on it.
- When a part changes, edit its claim and say why in `reasoning`. When it turns out it never
  held, as after a bug, set its `status` to `refuted`.
- A claim about data that keeps changing, such as a table appended daily, names a fixed period
  or takes a `recheck_by`. Nothing else tells the ledger the data moved on.
- A claim about code is live or a snapshot. It is live if a decision still rests on it holding
  today, such as behaviour the decision relies on or a threshold a question waits for; a live
  claim cites a test that fails when it stops holding, as a `code` basis entry that names the
  test, such as `tests/test_store.py::test_load`. Where a test would only repeat a value, such as
  a constant or a sentence of help text, name that part instead, such as
  `src/model.py::"LIMIT ="`. `check` flags the claim when a named part's text changes; confirm
  the claim still holds, then run `sothen clear ID`. A snapshot records how the code was when a
  decision was made, such as the problem the decision fixed; write its title and statement in the
  past tense ("store.py was 350 lines.") and put the commit in `snapshot_of`, not in the
  statement. `check` reads its code entries at that commit, so later edits, renames and deletions
  flag nothing. A snapshot
  cites the code it read, not a test. If a decision would be wrong once the claim stops holding,
  the claim is live and takes no `snapshot_of`.
- A claim about an output, such as a score a script writes, cites a test that reads the output
  and fails when the claim stops holding, as a `code` basis entry. sothen does not hash outputs,
  so the project's CI running the test is what notices a change.
"""

app = typer.Typer(no_args_is_help=True, help=GUIDE, rich_markup_mode="markdown")


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"sothen {version('sothen')}")
        raise typer.Exit()


@app.callback()
def _options(
    _show_version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_print_version, is_eager=True, help="Print the version and exit."
        ),
    ] = False,
) -> None:
    pass


def _fail(message: str, code: int = 2) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code)


def _config() -> Config:
    root = find_root(Path.cwd())
    if root is None:
        _fail(f"no {LEDGER_DIR}/sothen.toml here or in a parent directory; run `sothen init`")
    try:
        return load_config(root)
    except ConfigError as error:
        _fail(str(error))


def _open() -> tuple[Config, Snapshot]:
    config = _config()
    return config, Snapshot.from_loaded(load(config.root))


def _file_shown(issue: Issue, root: Path) -> str | None:
    file = issue.file(root)
    return None if file is None else _shown(file)


# Up to this many cleared IDs fit on one line; above it `clear` prints only the count.
CLEAR_LISTED_MAX = 5


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _shown(path: Path) -> str:
    try:
        return str(path.relative_to(Path.cwd()))
    except ValueError:
        return str(path)


@app.command()
def init() -> None:
    """Create sothen/ with sothen.toml and empty folders in the current directory."""
    directory = Path.cwd() / LEDGER_DIR
    if directory.exists():
        _fail(f"{_shown(directory)} already exists")
    init_ledger(directory, config_template())
    typer.echo(f"created {_shown(directory)}")
    agents = _shown(directory / AGENTS_FILE)
    typer.echo(f"tell agents in AGENTS.md: read {agents} before starting a task")
    typer.echo(f"write this project's own rules for the ledger in {agents}")


new_app = typer.Typer(
    no_args_is_help=True,
    help="Create template files with fresh IDs and print their paths. "
    "`sothen new TYPE --help` lists the fields of that item type.",
    rich_markup_mode="markdown",
)
app.add_typer(new_app, name="new")

Count = Annotated[int, typer.Option("-n", "--count", min=1)]


def _create(
    item_type: ItemType,
    count: int,
    mode: Mode = Mode.CHOOSE,
    channel: str | None = None,
    snapshot: str | date | None = None,
) -> None:
    config = _config()
    for path in create_items(config, item_type, count, date.today(), mode, channel, snapshot):
        typer.echo(_shown(path))


def _snapshot_option(value: str | None) -> str | date | None:
    if value is None:
        return None
    try:
        return TypeAdapter(SnapshotOf).validate_python(value)
    except ValidationError as error:
        raise typer.BadParameter(error.errors()[0]["msg"].removeprefix("Value error, ")) from None


@new_app.command("claim", epilog=field_reference(ItemType.CLAIM))
def new_claim(
    count: Count = 1,
    channel: Annotated[str | None, typer.Option(help="Sets the recheck_by default")] = None,
    snapshot: Annotated[
        str | None,
        typer.Option(
            help="For a snapshot: a commit or a date, written to snapshot_of in place of recheck_by"
        ),
    ] = None,
) -> None:
    """Create claim templates."""
    _create(ItemType.CLAIM, count, channel=channel, snapshot=_snapshot_option(snapshot))


@new_app.command("source", epilog=field_reference(ItemType.SOURCE))
def new_source(count: Count = 1) -> None:
    """Create source templates."""
    _create(ItemType.SOURCE, count)


@new_app.command("question", epilog=field_reference(ItemType.QUESTION))
def new_question(
    count: Count = 1, mode: Annotated[Mode, typer.Option(help="The question's mode")] = Mode.CHOOSE
) -> None:
    """Create question templates."""
    _create(ItemType.QUESTION, count, mode=mode)


@app.command()
def dispute(
    claim_ids: Annotated[list[str], typer.Argument(help="Two or more active claims in conflict")],
) -> None:
    """Write an explain question about claims that contradict each other, and print its path.

    The question names the claims in `disputes`, with one hypothesis that each is wrong and one
    that they hold under different conditions, at equal priors, and cites each claim for its side.
    Edit the wording and priors where needed.

    While two or more of the claims are active and the question is not withdrawn, sothen marks
    them disputed and `check` warns on each item that cites some of them but not all. Settle the
    conflict by refuting the claims found wrong, or, if they hold under different conditions, by
    superseding each with a claim that names its conditions. A conflict that cannot be settled
    ends with no hypothesis `true` and each item that cites one of the claims citing the others
    too.
    """
    config, snapshot = _open()
    if len(set(claim_ids)) < 2:
        _fail("give two or more different claim IDs")
    claims: list[tuple[str, Claim]] = []
    for claim_id in dict.fromkeys(claim_ids):
        claim = snapshot.claim(claim_id)
        if claim is None:
            _fail(f"no such claim: {claim_id}")
        if claim.status is not ClaimStatus.ACTIVE:
            _fail(f"{claim_id} is {claim.status.value}; only active claims can be in conflict")
        claims.append((claim_id, claim))
    typer.echo(_shown(create_dispute(config, claims)))


@app.command("id")
def id_(
    item_type: Annotated[ItemType, typer.Argument(help="Item type")],
    count: Annotated[int, typer.Option("-n", "--count", min=1)] = 1,
) -> None:
    """Print fresh IDs, for scripts that write item files themselves."""
    for item_id in mint_ids(_config().root, item_type, count):
        typer.echo(item_id)


class OutputFormat(StrEnum):
    TEXT = "text"
    JSON = "json"
    GITHUB = "github"


@app.command(epilog=check_reference())
def check(
    output_format: Annotated[
        OutputFormat,
        typer.Option(
            "--format",
            help="text; json for scripts; github: text plus annotations for GitHub Actions",
        ),
    ] = OutputFormat.TEXT,
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Also print info issues")
    ] = False,
) -> None:
    """Validate the ledger. Writes nothing."""
    config, snapshot = _open()
    assessment = assess(snapshot, config, date.today())
    report = assessment.report
    summary = Summary(
        errors=report.count(Severity.ERROR),
        warnings=report.count(Severity.WARNING),
        info=report.count(Severity.INFO),
        unpinned=assessment.unpinned,
        unreviewed=sum(1 for i in report.issues if i.code is Code.UNREVIEWED),
        ignored=report.ignored,
        items=len(snapshot.items) + len(snapshot.broken),
    )
    if output_format is OutputFormat.JSON:
        issues = [JsonIssue.of(i, _file_shown(i, config.root)) for i in report.issues]
        typer.echo(CheckOutput(issues=issues, summary=summary).model_dump_json(indent=2))
        raise typer.Exit(0 if report.ok else 1)
    workspace = Path(os.environ.get("GITHUB_WORKSPACE") or Path.cwd())
    for issue in report.issues:
        if issue.severity is Severity.INFO and not verbose:
            continue
        # Text lines too: GitHub drops annotations past ten per severity, and the log keeps all.
        if output_format is OutputFormat.GITHUB:
            typer.echo(annotation(issue, issue.file(config.root), workspace))
        typer.echo(
            f"{issue.severity.value.upper():7} {issue.item or '-':9} {issue.code.value}: {issue.message}"
        )
        if issue.hint:
            typer.echo(f"{'':17} -> {issue.hint}")
    # Not in CI: the one who wrote the claim is not there to answer.
    if output_format is OutputFormat.TEXT:
        for line in disturbed_lines(assessment):
            typer.echo(line)
    typer.echo(
        f"{_count(summary.items, 'item')}: {_count(summary.errors, 'error')}, "
        f"{_count(summary.warnings, 'warning')}, {summary.info} info; "
        f"{_count(summary.unpinned, 'unpinned citation')}, "
        f"{_count(summary.unreviewed, 'unreviewed item')}"
        + (f"; {summary.ignored} ignored" if summary.ignored else "")
    )
    raise typer.Exit(0 if report.ok else 1)


@app.command()
def show(
    item_id: Annotated[
        str | None, typer.Argument(help="Item ID; without one, every question on one line")
    ] = None,
    matrix: Annotated[
        bool,
        typer.Option("--matrix", help="Question: print only the matrix"),
    ] = False,
    evidence: Annotated[
        bool,
        typer.Option(
            "--evidence",
            help="Question: print only each claim it cites with the options and criteria it bears on, then open checks",
        ),
    ] = False,
    options: Annotated[
        list[str] | None,
        typer.Option("--option", help="Question: show only this option; repeatable"),
    ] = None,
    criteria: Annotated[
        list[str] | None,
        typer.Option("--criterion", help="Question: show only this criterion; repeatable"),
    ] = None,
) -> None:
    """List every question, or show an item, what it cites, what cites it, and its flags.

    Without an ID, each question is one line: its state, the code of its worst issue with a
    count of other codes, the chosen option or the hypotheses found true, and the title.

    For a question, also a matrix of criteria by options with evidence and open-check counts.
    Dependencies that are unchanged are counted, not listed.

    --matrix and --evidence print only their own section after the title line; give both for
    both. --option and --criterion narrow whatever is printed.
    """
    config, snapshot = _open()
    if item_id is None:
        if matrix or evidence or options or criteria:
            _fail("--matrix, --evidence, --option and --criterion need a question ID")
        typer.echo("\n".join(overview_lines(assess(snapshot, config, date.today()))))
        return
    if item_id not in snapshot.items:
        _fail(f"no such item: {item_id}")
    focus = Focus(frozenset(options or ()), frozenset(criteria or ()))
    try:
        lines = show_lines(assess(snapshot, config, date.today()), item_id, focus, evidence, matrix)
    except FocusError as error:
        _fail(str(error))
    typer.echo("\n".join(lines))


SET_HELP = """Change fields of existing items, keeping the rest of each file as it was.

Each FIELD=VALUE sets a field; VALUE is text, as the shell passes it, and sothen writes the
quotes YAML needs. A list entry is picked by its fields, never by its position:
`evidence[claim=clm-x,option=y].note=...` changes the note of the one evidence entry with that
claim and option. Several entries matching is an error that names the fields to add. A list of
IDs, such as `holds_if` or `superseded_by`, is set whole: `superseded_by=clm-a,clm-b`. An
evidence entry's `option` takes one ID or several the same way, and `option=a,b` picks the entry
whose `option` holds both.

`--add LIST` appends an entry whose fields are the FIELD=VALUE arguments. `--remove` deletes a
list entry picked by its fields, or a field. Removes run first.

Nothing is written if a path or value is wrong, or if the edit adds a `check` error other than
change flags. With several IDs, the same edit goes to each item, all or none. A new template
can be filled one field at a time. Until its required fields are filled, `check` reads only its
fields, not what it cites, so fill them before adding evidence.

Examples:

    sothen set clm-x statement='The new statement.'
    sothen set q-x 'options[id=].id=cheap'
    sothen set q-x 'evidence[claim=clm-x,option=y,criterion=cost].note=Why it bears on y.'
    sothen set q-x --add evidence claim=clm-x effect=supports option=y criterion=cost
    sothen set q-x --remove 'evidence[claim=clm-x,option=y,criterion=cost]'
    sothen set q-x state=decided chosen=y probability=80% decided_on=2027-01-05 revisit=2027-07-05
    sothen set clm-x status=superseded superseded_by=clm-y
"""


@app.command("set", help=SET_HELP)
def set_(
    args: Annotated[
        list[str],
        typer.Argument(help="Item IDs, then FIELD=VALUE arguments", metavar="ID|FIELD=VALUE"),
    ],
    add: Annotated[
        str | None, typer.Option("--add", help="List to append an entry to", metavar="LIST")
    ] = None,
    remove: Annotated[
        list[str] | None,
        typer.Option("--remove", help="Entry or field to delete; repeatable", metavar="PATH"),
    ] = None,
) -> None:
    config = _config()
    item_ids = [a for a in args if "=" not in a]
    assignments = [a for a in args if "=" in a]
    try:
        if not item_ids:
            raise edit.EditError("give one or more item IDs")
        for item_id in item_ids:
            if item_type_of(item_id) is None:
                raise edit.EditError(f"not an item ID or FIELD=VALUE: {item_id}")
        edits = edit.parse_edits(assignments, add, remove or [])
        paths = edit.set_fields(config, item_ids, edits, date.today())
    except edit.EditError as error:
        _fail(f"nothing written: {error}", 1)
    except edit.InvalidResultError as error:
        lines: list[str] = []
        for issue in error.issues:
            lines.append(f"  {issue.item} {issue.code.value}: {issue.message}")
            if issue.hint:
                lines.append(f"    -> {issue.hint}")
        _fail("nothing written\n" + "\n".join(lines), 1)
    for path in paths:
        typer.echo(f"wrote {_shown(path)}")


@app.command()
def clear(
    item_ids: Annotated[list[str] | None, typer.Argument(help="Items to clear")] = None,
    unpinned: Annotated[
        bool,
        typer.Option("--unpinned", help="Pin only never-pinned citations (all items if no IDs)"),
    ] = False,
) -> None:
    """Accept that what the items cite changed.

    Clear an item only after confirming it still holds with what it cites as they are now.
    """
    config, snapshot = _open()
    if not item_ids and not unpinned:
        _fail("give item IDs, or --unpinned")
    try:
        if unpinned:
            changed = actions.clear_unpinned(snapshot, config.root, item_ids or None)
        else:
            changed = actions.clear(snapshot, config.root, item_ids or [])
    except actions.UnknownItemError as error:
        _fail(str(error))
    listed = f": {', '.join(changed)}" if 0 < len(changed) <= CLEAR_LISTED_MAX else ""
    typer.echo(f"cleared {_count(len(changed), 'item')}{listed}")


@app.command()
def review(item_ids: Annotated[list[str], typer.Argument(help="Items to mark reviewed")]) -> None:
    """Record a sign-off on items as they are now.

    This is a person's statement that they read the items. Agents do not run it.
    """
    config, snapshot = _open()
    try:
        actions.review(snapshot, config.root, item_ids, date.today(), actions.reviewer(config.root))
    except actions.UnknownItemError as error:
        _fail(str(error))
    typer.echo(f"reviewed {', '.join(item_ids)}")


@app.command()
def delete(
    item_ids: Annotated[list[str], typer.Argument(help="Claims and sources to delete")],
) -> None:
    """Delete claims and sources that nothing needs, and what names them in state/ and
    sothen.toml.

    Deletes nothing while another item names one of them; it lists those items to edit first.
    Items deleted in one call may name each other. A file that `sothen new` wrote and nobody filled in can be deleted whatever
    its type.
    """
    config, snapshot = _open()
    try:
        deleted = actions.delete(snapshot, config, item_ids)
    except actions.DeleteRefusedError as error:
        _fail("nothing deleted\n" + "\n".join(f"  {r}" for r in error.reasons), 1)
    except ConfigError as error:
        _fail(f"nothing deleted: {error}")
    typer.echo(f"deleted {', '.join(dict.fromkeys(item_ids))}")
    if deleted.ignores:
        entries = "entry" if deleted.ignores == 1 else "entries"
        typer.echo(f"removed {deleted.ignores} [[ignore]] {entries} from sothen.toml")
    for item_id, stamp in deleted.reviewed.items():
        by = f" by {stamp.by}" if stamp.by else ""
        typer.echo(f"{item_id} had been reviewed{by} on {stamp.date.isoformat()}")


@app.command()
def view(
    port: Annotated[
        int | None, typer.Option(help="Port; default derived from the ledger path")
    ] = None,
    open_browser: Annotated[
        bool, typer.Option("--open", help="Open the index in a browser")
    ] = False,
) -> None:
    """Serve live pages on 127.0.0.1 with a review button."""
    from sothen.view import serve

    serve(_config(), port, open_browser)


def main() -> None:
    app()
