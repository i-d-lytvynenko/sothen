import subprocess
from pathlib import Path
from typing import Any

import pytest

from sothen import actions
from sothen.issues import Code
from tests.helpers import LedgerDir, git_repo

SOURCE = """\
LIMIT = 3


class Store:
    def load(self):
        return 1


class Other:
    def load(self):
        return 2


def test_limit():
    assert LIMIT == 3


def test_other():
    pass
"""


def code_claim(*codes: str, **extra: Any) -> dict[str, Any]:
    return {
        "title": "t",
        "statement": "s",
        "conclusion": True,
        "basis": [{"code": code} for code in codes],
        **extra,
    }


def commit(project: Path) -> None:
    subprocess.run(["git", "-C", str(project), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(project), "-c", "user.email=t@example.org", "commit", "-qm", "c"],
        check=True,
    )


@pytest.fixture
def project(ledger: LedgerDir) -> Path:
    """A committed repo with mod.py, whose methods are found through the python driver."""
    project = ledger.root.parent
    git_repo(project)
    (project / "mod.py").write_text(SOURCE)
    (project / ".gitattributes").write_text("*.py diff=python\n")
    commit(project)
    return project


def messages(ledger: LedgerDir, code: Code) -> list[str]:
    return [i.message for i in ledger.assess().report.issues if i.code is code]


def edit(project: Path, old: str, new: str) -> None:
    path = project / "mod.py"
    path.write_text(path.read_text().replace(old, new))


def pin(ledger: LedgerDir) -> None:
    actions.clear_unpinned(ledger.snapshot(), ledger.root)


@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    "code", ["mod.py::test_limit", "mod.py::Other.load", 'mod.py::"LIMIT = 3"']
)
def test_a_named_part_git_finds_waits_to_be_pinned(ledger: LedgerDir, code: str) -> None:
    ledger.write("clm-aaaaa", code_claim(code))
    assert messages(ledger, Code.PART_MISSING) == []
    assert Code.UNPINNED in ledger.codes("clm-aaaaa")

    pin(ledger)
    assert Code.UNPINNED not in ledger.codes("clm-aaaaa")


@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("mod.py::lod", "git finds no function named lod"),
        ("mod.py::test", "git finds no function named test"),
        ("mod.py::Other.save", "git finds no function named save after Other"),
        ('mod.py::"LIMIT = 4"', "git grep finds the text 'LIMIT = 4' on no line"),
        ('mod.py::"LIMIT"', "git grep finds the text 'LIMIT' on 2 lines"),
    ],
)
def test_a_named_part_git_does_not_find_fails(ledger: LedgerDir, code: str, message: str) -> None:
    ledger.write("clm-aaaaa", code_claim(code))

    assert messages(ledger, Code.PART_MISSING) == [f"code part {code!r}: {message}"]


def test_an_uncommitted_rename_is_seen(ledger: LedgerDir, project: Path) -> None:
    ledger.write("clm-aaaaa", code_claim("mod.py::test_limit"))
    edit(project, "def test_limit", "def test_limits")

    assert Code.PART_MISSING in ledger.codes("clm-aaaaa")


def test_an_edit_to_the_part_flags_the_claim_until_cleared(
    ledger: LedgerDir, project: Path
) -> None:
    ledger.write("clm-aaaaa", code_claim("mod.py::test_limit"))
    pin(ledger)
    edit(project, "LIMIT == 3", "LIMIT >= 3")

    assert messages(ledger, Code.PART_CHANGED) == [
        "code part 'mod.py::test_limit' changed since the last clear"
    ]

    actions.clear(ledger.snapshot(), ledger.root, ["clm-aaaaa"])
    assert ledger.codes("clm-aaaaa") & {Code.PART_CHANGED, Code.UNPINNED} == set()


def test_clear_unpinned_keeps_a_changed_part_flagged(ledger: LedgerDir, project: Path) -> None:
    ledger.write("clm-aaaaa", code_claim("mod.py::test_limit"))
    pin(ledger)
    edit(project, "LIMIT == 3", "LIMIT >= 3")
    pin(ledger)

    assert Code.PART_CHANGED in ledger.codes("clm-aaaaa")


def test_a_skip_marker_above_the_part_flags_the_claim(ledger: LedgerDir, project: Path) -> None:
    ledger.write("clm-aaaaa", code_claim("mod.py::test_limit"))
    pin(ledger)
    edit(project, "def test_limit", "@skip\ndef test_limit")

    assert Code.PART_CHANGED in ledger.codes("clm-aaaaa")


@pytest.mark.parametrize("code", ["mod.py::test_limit", "mod.py::Store.load"])
def test_an_edit_elsewhere_in_the_file_flags_nothing(
    ledger: LedgerDir, project: Path, code: str
) -> None:
    ledger.write("clm-aaaaa", code_claim(code))
    pin(ledger)
    edit(project, "return 2", "return 3")
    edit(project, "    pass", "    assert True")

    assert Code.PART_CHANGED not in ledger.codes("clm-aaaaa")


@pytest.mark.usefixtures("project")
def test_a_part_the_claim_no_longer_names_leaves_a_stale_pin(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", code_claim("mod.py::test_limit"))
    pin(ledger)
    ledger.write("clm-aaaaa", code_claim("mod.py"))

    assert messages(ledger, Code.STALE_ACCEPT) == [
        "state pins code part 'mod.py::test_limit', which clm-aaaaa no longer names"
    ]
    actions.clear(ledger.snapshot(), ledger.root, ["clm-aaaaa"])
    assert ledger.codes("clm-aaaaa") & {Code.STALE_ACCEPT} == set()


@pytest.mark.usefixtures("project")
def test_parts_of_dead_claims_are_not_checked(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", code_claim("mod.py::gone", status="refuted"))

    assert ledger.codes("clm-aaaaa") & {Code.PART_MISSING, Code.UNPINNED} == set()


def test_parts_are_not_checked_outside_a_git_repo(ledger: LedgerDir) -> None:
    (ledger.root.parent / "mod.py").write_text(SOURCE)
    ledger.write("clm-aaaaa", code_claim("mod.py::gone"))

    assert ledger.codes("clm-aaaaa") & {Code.PART_MISSING, Code.UNPINNED} == set()


def test_a_part_of_an_untracked_file_is_not_looked_for(ledger: LedgerDir, project: Path) -> None:
    (project / "new.py").write_text("def f():\n    pass\n")
    ledger.write("clm-aaaaa", code_claim("new.py::gone"))

    assert Code.UNTRACKED_PATH in ledger.codes("clm-aaaaa")
    assert Code.PART_MISSING not in ledger.codes("clm-aaaaa")


def test_a_part_must_be_in_a_file(ledger: LedgerDir, project: Path) -> None:
    (project / "src").mkdir()
    ledger.write("clm-aaaaa", code_claim("src::load"))

    assert messages(ledger, Code.MISSING_PATH) == ["code path 'src' is not a file"]


@pytest.mark.parametrize(
    "code", ["mod.py::", "::load", "mod.py::load-all", "mod.py::Store.", 'mod.py::""']
)
def test_a_malformed_part_is_a_schema_error(ledger: LedgerDir, code: str) -> None:
    ledger.write("clm-aaaaa", code_claim(code))

    assert Code.SCHEMA in ledger.codes("clm-aaaaa")
