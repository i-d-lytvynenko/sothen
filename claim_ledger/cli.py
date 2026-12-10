"""The `ledger` command."""

import json
from datetime import date
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from claim_ledger import actions
from claim_ledger.analysis import option_support
from claim_ledger.config import (
    LEDGER_DIR,
    Config,
    ConfigError,
    Profile,
    config_template,
    find_root,
    load_config,
)
from claim_ledger.graph import Snapshot
from claim_ledger.issues import Code, Severity
from claim_ledger.model import Claim, ItemType, Mode, Question, Source
from claim_ledger.reference import check_reference, field_reference
from claim_ledger.rules import Assessment, assess
from claim_ledger.store import create_items, init_ledger, load, mint_ids

# The guide for agents lives in the help text so it changes with the code; `--help` is what an
# agent tries first on an unknown command.
GUIDE = """A ledger of sources, claims and questions, kept as YAML files in ledger/.

**Workflow**

1. `ledger new claim|source|question` writes template files with fresh IDs. Scripts that write
   files in bulk take IDs from `ledger id`.
2. Fill in the templates. `ledger new claim --help` (or `source`, `question`) lists every
   field and what it holds.
3. Run `ledger check` and fix every error; each issue prints a hint, and `ledger check --help`
   lists the issue codes. `ledger show ID` explains one item.
4. When `check` says a cited item changed, confirm the citing item still holds, edit it if not,
   then run `ledger clear ID`.
5. Commit ledger/ with the rest of the work, state/ included.

**Files**

ledger/ holds ledger.toml (settings, explained by its comments), sources/, claims/ and
questions/ with one YAML file per item, and state/, which only `clear` and `review` write. The
file name is the item's ID. Quote text that YAML would read as a number, date or yes/no, and
text that contains ` #`, which starts a comment. An ID written in text links to that item in
the viewer but does not cite it.

**Rules**

- `ledger review` records that a person read the item. Agents do not run it: the viewer and
  `check` use it to show which items no person has read yet.
- Do not write an ID by hand. `new` and `id` pick IDs at random and skip ones already taken;
  an ID typed by hand can overwrite an item or clash with one added on another branch.
- Never delete an item. Set a claim's `status` to `superseded` (with `superseded_by`) or
  `refuted`, or a question's `state` to `withdrawn`, and say why. Deleting loses the record of
  what was believed and why it changed, and leaves the items that cite it pointing at nothing.
- One fact per claim, with its unit and period. Citations, recheck dates and change flags apply
  to a whole claim, so two facts in one claim go stale together, and a number without its unit
  and period cannot be checked again.
- A quote is copied word for word from the source, so a reader can check the statement against
  it without opening the source.
- When two claims conflict, keep both; each names the other in `reasoning`, and a question
  settles them. Dropping one hides that the sources disagree.
- The ledger holds only what is true or false. Items are cited, rechecked and flagged when they
  change, and a note or a task can be none of these. Handoff notes and to-do lists go
  elsewhere; a task that belongs to one question is an `open_checks` entry on it.
- Project conventions, if any, are in ledger/README.md. Read it before writing items.
"""

app = typer.Typer(no_args_is_help=True, help=GUIDE, rich_markup_mode="markdown")


def _fail(message: str, code: int = 2) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code)


def _config() -> Config:
    root = find_root(Path.cwd())
    if root is None:
        _fail(f"no {LEDGER_DIR}/ledger.toml here or in a parent directory; run `ledger init`")
    try:
        return load_config(root)
    except ConfigError as error:
        _fail(str(error))


def _open() -> tuple[Config, Snapshot]:
    config = _config()
    return config, Snapshot.from_loaded(load(config.root))


def _shown(path: Path) -> str:
    try:
        return str(path.relative_to(Path.cwd()))
    except ValueError:
        return str(path)


@app.command()
def init(profile: Annotated[Profile, typer.Option(help="Built-in profile")] = Profile.WEB) -> None:
    """Create ledger/ with ledger.toml and empty folders in the current directory."""
    directory = Path.cwd() / LEDGER_DIR
    if directory.exists():
        _fail(f"{_shown(directory)} already exists")
    init_ledger(directory, config_template(profile))
    typer.echo(f"created {_shown(directory)} ({profile.value} profile)")
    typer.echo("tell agents in AGENTS.md: run `ledger --help` before editing ledger/")


new_app = typer.Typer(
    no_args_is_help=True,
    help="Create template files with fresh IDs and print their paths. "
    "`ledger new TYPE --help` lists the fields of that item type.",
    rich_markup_mode="markdown",
)
app.add_typer(new_app, name="new")

Count = Annotated[int, typer.Option("-n", "--count", min=1)]


def _create(item_type: ItemType, count: int, mode: Mode = Mode.CHOOSE, channel: str | None = None) -> None:
    config = _config()
    for path in create_items(config, item_type, count, date.today(), mode, channel):
        typer.echo(_shown(path))


@new_app.command("claim", epilog=field_reference(ItemType.CLAIM))
def new_claim(
    count: Count = 1,
    channel: Annotated[str | None, typer.Option(help="Sets the recheck_by default")] = None,
) -> None:
    """Create claim templates."""
    _create(ItemType.CLAIM, count, channel=channel)


@new_app.command("source", epilog=field_reference(ItemType.SOURCE))
def new_source(count: Count = 1) -> None:
    """Create source templates."""
    _create(ItemType.SOURCE, count)


@new_app.command("question", epilog=field_reference(ItemType.QUESTION))
def new_question(count: Count = 1, mode: Annotated[Mode, typer.Option(help="choose or explain")] = Mode.CHOOSE) -> None:
    """Create question templates."""
    _create(ItemType.QUESTION, count, mode=mode)


@app.command("id")
def id_(
    item_type: Annotated[ItemType, typer.Argument(help="Which prefix")],
    count: Annotated[int, typer.Option("-n", "--count", min=1)] = 1,
) -> None:
    """Print fresh IDs, for scripts that write item files themselves."""
    for item_id in mint_ids(_config().root, item_type, count):
        typer.echo(item_id)


@app.command(epilog=check_reference())
def check(
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Also print info issues")] = False,
) -> None:
    """Validate the ledger. Writes nothing; exits 1 on any error."""
    config, snapshot = _open()
    report = assess(snapshot, config, date.today()).report
    unpinned = sum(1 for i in report.issues if i.code is Code.UNPINNED)
    unreviewed = sum(1 for i in report.issues if i.code is Code.UNREVIEWED)
    summary = {
        "errors": report.count(Severity.ERROR),
        "warnings": report.count(Severity.WARNING),
        "info": report.count(Severity.INFO),
        "unpinned": unpinned,
        "unreviewed": unreviewed,
        "ignored": report.ignored,
        "items": len(snapshot.items),
    }
    if as_json:
        typer.echo(json.dumps({"issues": [i.as_json() for i in report.issues], "summary": summary}, indent=2))
    else:
        for issue in report.issues:
            if issue.severity is Severity.INFO and not verbose:
                continue
            typer.echo(f"{issue.severity.value.upper():7} {issue.item or '-':9} {issue.code.value}: {issue.message}")
            if issue.hint:
                typer.echo(f"{'':17} -> {issue.hint}")
        typer.echo(
            f"{summary['items']} items: {summary['errors']} errors, {summary['warnings']} warnings, "
            f"{summary['info']} info; {unpinned} unpinned citations, {unreviewed} unreviewed items"
            + (f"; {report.ignored} ignored" if report.ignored else "")
        )
    raise typer.Exit(0 if report.ok else 1)


def _label(assessment: Assessment, item_id: str) -> str:
    item = assessment.snapshot.items.get(item_id)
    return f"{item_id}  {item.title}" if item is not None else f"{item_id}  (missing)"


def _show_lines(assessment: Assessment, item_id: str) -> list[str]:
    snapshot = assessment.snapshot
    item = snapshot.items[item_id]
    lines = [f"{item_id}  [{item.type.value}]  {item.title}", f"  file: {item.path}"]
    lines.append(f"  reviewed: {'yes' if assessment.is_reviewed(item_id) else 'no'}")
    match item.data:
        case Claim() as claim:
            derived = assessment.bases[item_id]
            basis = derived.kind.value
            if derived.effective is not derived.kind:
                basis += f" (as weak as {derived.effective.value})"
            lines += [
                f"  statement: {claim.statement}",
                f"  status: {claim.status.value}   basis: {basis}   recheck_by: {claim.recheck_by or '-'}",
            ]
            if claim.superseded_by:
                lines.append(f"  superseded by: {', '.join(claim.superseded_by)}")
        case Question() as question:
            lines.append(f"  question: {question.question}")
            lines.append(f"  mode: {question.mode.value}   state: {question.state.value}")
            if question.chosen:
                lines.append(f"  chosen: {question.chosen} ({question.probability or 'no probability'})")
            for support in option_support(snapshot, assessment.config, assessment.bases, question):
                status = f"ruled out by {', '.join(support.ruled_out_by)}" if support.ruled_out_by else "in play"
                weak = f", weak support: {', '.join(support.weak_support)}" if support.weak_support else ""
                lines.append(f"    option {support.option}: {status}; {support.supports} supporting{weak}")
        case Source() as source:
            lines.append(f"  source_type: {source.source_type.value}   url: {source.url or '-'}")
    dependencies = assessment.deps.get(item_id, [])
    if dependencies:
        lines.append("  depends on:")
        lines += [f"    [{d.status.value}] {d.reason}" for d in dependencies]
    cited_by = sorted(snapshot.cited_by.get(item_id, ()))
    if cited_by:
        lines.append("  cited by:")
        lines += [f"    {_label(assessment, c)}" for c in cited_by]
    upstream = sorted(assessment.affected.get(item_id, ()))
    if upstream:
        lines.append(f"  possibly affected: upstream {', '.join(upstream)} flagged")
    issues = [i for i in assessment.report.for_item(item_id) if i.severity is not Severity.INFO]
    if issues:
        lines.append("  issues:")
        lines += [f"    {i.severity.value}: {i.code.value}: {i.message}" for i in issues]
    return lines


@app.command()
def show(item_id: Annotated[str, typer.Argument(help="Item ID")]) -> None:
    """Show an item, what it cites, what cites it, and its flags."""
    config, snapshot = _open()
    if item_id not in snapshot.items:
        _fail(f"no such item: {item_id}")
    typer.echo("\n".join(_show_lines(assess(snapshot, config, date.today()), item_id)))


@app.command()
def clear(
    item_ids: Annotated[list[str] | None, typer.Argument(help="Items to clear")] = None,
    unpinned: Annotated[
        bool, typer.Option("--unpinned", help="Pin only never-pinned citations (all items if no IDs)")
    ] = False,
) -> None:
    """Accept that what the items cite changed: pin current fingerprints in state/.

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
    typer.echo(f"cleared {len(changed)} item(s)" + (f": {', '.join(changed)}" if changed else ""))


@app.command()
def review(item_ids: Annotated[list[str], typer.Argument(help="Items to mark reviewed")]) -> None:
    """Record a sign-off on items as they are now.

    This is a person's statement that they read the items. Agents do not run it.
    """
    config, snapshot = _open()
    try:
        actions.review(snapshot, config.root, item_ids, date.today())
    except actions.UnknownItemError as error:
        _fail(str(error))
    typer.echo(f"reviewed {', '.join(item_ids)}")


@app.command()
def view(
    port: Annotated[int | None, typer.Option(help="Port; default derived from the ledger path")] = None,
    open_browser: Annotated[bool, typer.Option("--open", help="Open the index in a browser")] = False,
) -> None:
    """Serve live pages on 127.0.0.1 with a review button."""
    from claim_ledger.view import serve

    serve(_config(), port, open_browser)


def main() -> None:
    app()
