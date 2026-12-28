import subprocess
from pathlib import Path
from typing import Any

import pytest

from sothen import actions
from sothen.issues import Code
from sothen.show import show_lines
from tests.helpers import LedgerDir, choose_question, git_repo
from tests.test_parts import SOURCE, code_claim, commit, edit, messages, pin


def head(project: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@pytest.fixture
def project(ledger: LedgerDir) -> Path:
    project = ledger.root.parent
    git_repo(project)
    (project / "mod.py").write_text(SOURCE)
    (project / "lib").mkdir()
    (project / "lib" / "a.py").write_text("A = 1\n")
    (project / ".gitattributes").write_text("*.py diff=python\n")
    commit(project)
    return project


def snapshot_claim(at: object, *codes: str, **extra: Any) -> dict[str, Any]:
    return code_claim(*codes, snapshot_of=at, **extra)


READ_ISSUES = {
    Code.MISSING_PATH,
    Code.UNTRACKED_PATH,
    Code.PART_MISSING,
    Code.PART_CHANGED,
    Code.UNPINNED,
    Code.UNKNOWN_COMMIT,
}


def test_a_snapshot_is_read_at_its_commit_after_edits_renames_and_deletion(
    ledger: LedgerDir, project: Path
) -> None:
    at = head(project)
    ledger.write(
        "clm-aaaaa", snapshot_claim(at, "mod.py::test_limit", 'mod.py::"LIMIT = 3"', "lib")
    )
    assert ledger.codes("clm-aaaaa") & READ_ISSUES == set()

    edit(project, "LIMIT = 3", "LIMIT = 4")
    edit(project, "def test_limit", "def test_limits")
    assert ledger.codes("clm-aaaaa") & READ_ISSUES == set()

    (project / "mod.py").unlink()
    (project / "lib" / "a.py").unlink()
    commit(project)
    assert ledger.codes("clm-aaaaa") & READ_ISSUES == set()


def test_a_short_hash_is_enough(ledger: LedgerDir, project: Path) -> None:
    ledger.write("clm-aaaaa", snapshot_claim(head(project)[:7], "mod.py::Other.load"))

    assert ledger.codes("clm-aaaaa") & READ_ISSUES == set()


def test_a_snapshot_names_what_was_at_its_commit(ledger: LedgerDir, project: Path) -> None:
    at = head(project)
    (project / "new.py").write_text("def f():\n    pass\n")
    edit(project, "def test_other", "def test_new")
    commit(project)
    ledger.write("clm-aaaaa", snapshot_claim(at, "new.py", "mod.py::test_new", "mod.py::lib"))
    ledger.write("clm-bbbbb", snapshot_claim(at, "lib::A"))

    assert sorted(messages(ledger, Code.MISSING_PATH)) == [
        f"code path 'lib' is not a file at commit {at}",
        f"code path 'new.py' does not exist at commit {at}",
    ]
    assert sorted(messages(ledger, Code.PART_MISSING)) == [
        f"code part 'mod.py::lib' at commit {at}: git finds no function named lib",
        f"code part 'mod.py::test_new' at commit {at}: git finds no function named test_new",
    ]


@pytest.mark.usefixtures("project")
def test_a_commit_git_does_not_have_fails_and_nothing_is_read_there(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", snapshot_claim("abcdef1", "gone.py::f"))

    assert messages(ledger, Code.UNKNOWN_COMMIT) == ["snapshot_of: git has no commit abcdef1"]
    assert ledger.codes("clm-aaaaa") & READ_ISSUES == {Code.UNKNOWN_COMMIT}


def test_a_dead_snapshot_is_not_read(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", snapshot_claim("abcdef1", "gone.py", status="refuted"))

    assert ledger.codes("clm-aaaaa") & READ_ISSUES == set()


def test_outside_a_git_repo_a_snapshot_is_not_read(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", snapshot_claim("abcdef1", "gone.py::f"))

    assert ledger.codes("clm-aaaaa") & READ_ISSUES == set()


def test_a_shallow_clone_skips_a_commit_it_lacks(project: Path) -> None:
    old = head(project)
    edit(project, "LIMIT = 3", "LIMIT = 4")
    commit(project)
    clone = project.parent / "clone"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{project}", str(clone)], check=True
    )
    cloned = LedgerDir(clone / "sothen")
    (cloned.root / "claims").mkdir(exist_ok=True)
    cloned.write("clm-aaaaa", snapshot_claim(old, "gone.py::f"))
    cloned.write("clm-bbbbb", snapshot_claim(head(clone), "gone.py"))

    assert cloned.codes("clm-aaaaa") & READ_ISSUES == set()
    assert cloned.codes("clm-bbbbb") & READ_ISSUES == {Code.MISSING_PATH}


def test_clear_pins_no_part_of_a_snapshot(ledger: LedgerDir, project: Path) -> None:
    ledger.write("clm-aaaaa", code_claim("mod.py::test_limit"))
    pin(ledger)
    ledger.write("clm-aaaaa", snapshot_claim(head(project), "mod.py::test_limit"))

    assert messages(ledger, Code.STALE_ACCEPT) == [
        "state pins code part 'mod.py::test_limit', which clm-aaaaa no longer names"
    ]
    actions.clear(ledger.snapshot(), ledger.root, ["clm-aaaaa"])
    assert not (ledger.root / "state" / "clm-aaaaa.yml").exists()
    assert ledger.codes("clm-aaaaa") & ({Code.STALE_ACCEPT} | READ_ISSUES) == set()


def test_adding_snapshot_of_flags_the_citers(ledger: LedgerDir, project: Path) -> None:
    ledger.write("clm-aaaaa", code_claim("mod.py"))
    ledger.write("clm-bbbbb", {"title": "t", "statement": "s", "basis": [{"claim": "clm-aaaaa"}]})
    pin(ledger)
    ledger.write("clm-aaaaa", snapshot_claim(head(project), "mod.py"))

    assert Code.CITES_CHANGED in ledger.codes("clm-bbbbb")


@pytest.mark.parametrize(
    ("config", "path", "warned"),
    [
        ("", "tests/test_store.py", True),
        ("", "src/store_test.py::f", True),
        ("", "src/store.py", False),
        ('test_paths = ["*.spec.ts"]\n', "src/store.spec.ts", True),
        ('test_paths = ["*.spec.ts"]\n', "tests/test_store.py", False),
        ('test_paths = ["tests/*"]\n', "pkg/tests/store.rs", True),
    ],
)
def test_a_snapshot_that_cites_a_test_file_warns(
    ledger: LedgerDir, config: str, path: str, warned: bool
) -> None:
    ledger.configure(config)
    ledger.write("clm-aaaaa", snapshot_claim("abcdef1", path))
    ledger.write("clm-bbbbb", code_claim(path))

    assert (Code.SNAPSHOT_CITES_TEST in ledger.codes("clm-aaaaa")) is warned
    assert Code.SNAPSHOT_CITES_TEST not in ledger.codes("clm-bbbbb")


@pytest.mark.parametrize(
    ("fields", "warned"),
    [
        ({"holds_if": ["clm-aaaaa"]}, True),
        ({"breaks_if": ["clm-aaaaa"]}, True),
        ({"holds_if": ["clm-aaaaa"], "state": "withdrawn"}, False),
        ({"holds_if": ["clm-bbbbb"]}, False),
    ],
)
def test_a_question_that_needs_a_snapshot_to_hold_warns(
    ledger: LedgerDir, fields: dict[str, Any], warned: bool
) -> None:
    ledger.write("clm-aaaaa", snapshot_claim("abcdef1"))
    ledger.write("clm-bbbbb", code_claim())
    evidence = [{"claim": "clm-aaaaa", "criterion": "cost", "effect": "supports"}]
    ledger.write("q-qqqqq", choose_question(evidence, **fields))

    found = messages(ledger, Code.SNAPSHOT_STANDING)
    assert bool(found) is warned


@pytest.mark.parametrize(
    "value", ["main", "HEAD~1", "abc12", "ABCDEF1", 1234567, "2026-13-01", "2026-12-01 10:00"]
)
def test_snapshot_of_takes_only_a_hash_or_a_date(ledger: LedgerDir, value: object) -> None:
    ledger.write("clm-aaaaa", snapshot_claim(value))

    assert Code.SCHEMA in ledger.codes("clm-aaaaa")


def test_show_marks_a_snapshot(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", snapshot_claim("abcdef1234"))
    evidence = [
        {"claim": "clm-aaaaa", "option": "alpha", "criterion": "cost", "effect": "supports"}
    ]
    ledger.write("q-qqqqq", choose_question(evidence))
    assessment = ledger.assess()

    assert "  snapshot of: commit abcdef1234" in show_lines(assessment, "clm-aaaaa")
    assert "    clm-aaaaa [asserted] [at abcdef1] s" in show_lines(
        assessment, "q-qqqqq", evidence=True
    )


def dated_snapshot(at: object, done_on: str = "2026-11-05", **extra: Any) -> dict[str, Any]:
    return {
        "title": "t",
        "statement": "s",
        "conclusion": True,
        "basis": [{"test": "ran it once", "done_on": done_on}],
        "snapshot_of": at,
        **extra,
    }


DATE_ISSUES = {Code.SCHEMA, Code.SNAPSHOT_DATE, Code.SNAPSHOT_NEEDS_COMMIT}


def test_a_snapshot_of_a_date_passes_without_git(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", dated_snapshot("2026-11-05"))

    assert ledger.codes("clm-aaaaa") & (DATE_ISSUES | READ_ISSUES) == set()


def test_a_quoted_and_an_unquoted_snapshot_date_mean_the_same(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", dated_snapshot("2026-11-05"))
    quoted = ledger.snapshot().fingerprints["clm-aaaaa"]

    ledger.write(
        "clm-aaaaa",
        "title: t\nstatement: s\nconclusion: true\nbasis:\n  - test: ran it once\n"
        "    done_on: 2026-11-05\nsnapshot_of: 2026-11-05\n",
    )

    assert ledger.snapshot().fingerprints["clm-aaaaa"] == quoted


@pytest.mark.parametrize(
    ("at", "done_on", "flagged"),
    [
        ("2026-12-09", "2026-12-09", True),
        ("2026-11-06", "2026-11-05", True),
        ("2026-11-04", "2026-11-05", False),
    ],
)
def test_a_snapshot_date_may_not_be_later_than_today_or_its_entries(
    ledger: LedgerDir, at: str, done_on: str, flagged: bool
) -> None:
    ledger.write("clm-aaaaa", dated_snapshot(at, done_on))

    assert (Code.SNAPSHOT_DATE in ledger.codes("clm-aaaaa")) is flagged


def test_a_snapshot_of_a_date_with_code_entries_asks_for_a_commit(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", snapshot_claim("2026-11-05", "mod.py"))

    assert ledger.codes("clm-aaaaa") & (DATE_ISSUES | READ_ISSUES) == {Code.SNAPSHOT_NEEDS_COMMIT}


def test_a_question_that_needs_a_snapshot_of_a_date_to_hold_warns(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", dated_snapshot("2026-11-05"))
    evidence = [{"claim": "clm-aaaaa", "criterion": "cost", "effect": "supports"}]
    ledger.write("q-qqqqq", choose_question(evidence, holds_if=["clm-aaaaa"]))

    assert messages(ledger, Code.SNAPSHOT_STANDING)


def test_show_marks_a_snapshot_of_a_date(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", dated_snapshot("2026-11-05"))
    evidence = [
        {"claim": "clm-aaaaa", "option": "alpha", "criterion": "cost", "effect": "supports"}
    ]
    ledger.write("q-qqqqq", choose_question(evidence))
    assessment = ledger.assess()

    assert "  snapshot of: 2026-11-05" in show_lines(assessment, "clm-aaaaa")
    assert any(
        "[at 2026-11-05]" in line for line in show_lines(assessment, "q-qqqqq", evidence=True)
    )
