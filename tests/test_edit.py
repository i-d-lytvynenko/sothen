from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from sothen.cli import app

runner = CliRunner()

CLAIM = """\
title: Broker X fees
statement: >-
  Broker X charges nothing for outbound transfers of ETFs to another broker, as its price list
  for 2026 says.
status: active
recheck_by: 2027-06-01
basis:
  - url: "https://example.org/prices.pdf"
    publisher: Broker X
    source_type: official
    quote: Outbound transfer free
    accessed: 2026-11-29
reasoning: null  # kept as written
"""

QUESTION = """\
title: Broker
question: Which broker should hold the ETFs?
mode: choose
state: open
options:
  - id: alpha
  - id: beta
criteria:
  - {id: eligible, kind: must}
  - {id: cost, kind: consider}
evidence:
  - claim: "clm-aaaaa"
    effect: supports
    option: alpha
    criterion: cost
    note: Free transfers.
  - claim: "clm-aaaaa"
    effect: against
    option: beta
    criterion: cost
    note: Beta charges for them.
open_checks: []
chosen: null
probability: null
decided_on: null
revisit: null
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init"]).exit_code == 0
    root = tmp_path / "sothen"
    (root / "claims" / "clm-aaaaa.yml").write_text(CLAIM)
    (root / "claims" / "clm-bbbbb.yml").write_text(CLAIM.replace("Broker X fees", "Other fees"))
    (root / "questions" / "q-ccccc.yml").write_text(QUESTION)
    return root


def sothen_set(*args: str) -> tuple[int, str]:
    result = runner.invoke(app, ["set", *args])
    return result.exit_code, result.output


def changed_lines(before: str, after: str) -> tuple[list[str], list[str]]:
    old, new = before.splitlines(), after.splitlines()
    return [line for line in old if line not in new], [line for line in new if line not in old]


def test_setting_a_field_changes_only_its_lines(project: Path) -> None:
    path = project / "claims" / "clm-aaaaa.yml"

    code, output = sothen_set("clm-aaaaa", "status=refuted")

    assert code == 0, output
    assert "wrote" in output
    assert changed_lines(CLAIM, path.read_text()) == (["status: active"], ["status: refuted"])


def test_a_long_value_is_folded_within_the_line_width_and_reads_back_whole(project: Path) -> None:
    path = project / "claims" / "clm-aaaaa.yml"
    long = " ".join(["Broker X charges nothing for transfers."] * 8)

    code, output = sothen_set("clm-aaaaa", f"reasoning={long}")

    assert code == 0, output
    text = path.read_text()
    assert "reasoning: >-" in text
    assert max(len(line) for line in text.splitlines()) <= 100
    assert yaml.safe_load(text)["reasoning"] == long


def test_a_changed_folded_block_keeps_its_lines_before_the_change(project: Path) -> None:
    path = project / "claims" / "clm-aaaaa.yml"
    statement = yaml.safe_load(CLAIM)["statement"]

    code, _ = sothen_set("clm-aaaaa", f"statement={statement} It was checked again in 2027.")

    assert code == 0
    removed, added = changed_lines(CLAIM, path.read_text())
    assert removed == ["  for 2026 says."]
    assert added == ["  for 2026 says. It was checked again in 2027."]


def test_a_value_set_to_its_own_text_leaves_the_file_as_it_was(project: Path) -> None:
    path = project / "claims" / "clm-aaaaa.yml"
    statement = yaml.safe_load(CLAIM)["statement"]

    assert sothen_set("clm-aaaaa", f"statement={statement}")[0] == 0
    assert path.read_text() == CLAIM


@pytest.mark.parametrize("value", ["no", "1.90", "2026-01-01", "a: b", "it's", "x #y", "'quoted'"])
def test_values_read_back_as_the_text_given(project: Path, value: str) -> None:
    path = project / "claims" / "clm-aaaaa.yml"

    code, output = sothen_set("clm-aaaaa", f"reasoning={value}")

    assert code == 0, output
    assert yaml.safe_load(path.read_text())["reasoning"] == value


def test_a_list_entry_is_picked_by_its_fields(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"

    code, _ = sothen_set(
        "q-ccccc", "evidence[claim=clm-aaaaa,option=beta].note=Beta charges 5 EUR."
    )

    assert code == 0
    assert changed_lines(QUESTION, path.read_text()) == (
        ["    note: Beta charges for them."],
        ["    note: Beta charges 5 EUR."],
    )


def test_an_entry_is_picked_by_a_value_with_commas(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"
    path.write_text(
        QUESTION.replace(
            "open_checks: []",
            "open_checks:\n  - text: Ask X, then Y.\n  - text: Ask Z, then Y.",
        ).replace("note: Free transfers.", "note: Free, for ETFs.")
    )

    code, output = sothen_set("q-ccccc", "--remove", "open_checks[text=Ask X, then Y.]")
    assert code == 0, output
    code, output = sothen_set("q-ccccc", "evidence[note=Free, for ETFs.,option=alpha].note=Free.")
    assert code == 0, output

    data = yaml.safe_load(path.read_text())
    assert data["open_checks"] == [{"text": "Ask Z, then Y."}]
    assert data["evidence"][0]["note"] == "Free."


def test_an_entry_is_picked_by_several_options(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"
    path.write_text(QUESTION.replace("option: beta", "option: [alpha, beta]"))

    code, output = sothen_set("q-ccccc", "evidence[option=alpha,beta].note=Both charge.")
    assert code == 0, output

    data = yaml.safe_load(path.read_text())
    assert [e["note"] for e in data["evidence"]] == ["Free transfers.", "Both charge."]


def test_an_entry_picked_ambiguously_or_by_index_writes_nothing(project: Path) -> None:
    before = (project / "questions" / "q-ccccc.yml").read_text()

    code, output = sothen_set("q-ccccc", "evidence[claim=clm-aaaaa].note=x")
    assert code == 1
    assert "2 entries" in output and "option" in output

    code, output = sothen_set("q-ccccc", "evidence[1].note=x")
    assert code == 1
    assert "not by its index" in output

    code, output = sothen_set("q-ccccc", "evidence[claim=clm-zzzzz].note=x")
    assert code == 1
    assert "no entry" in output
    assert (project / "questions" / "q-ccccc.yml").read_text() == before


def test_add_appends_an_entry_in_the_key_order_of_the_others(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"

    code, output = sothen_set(
        "q-ccccc",
        "--add",
        "evidence",
        "note=Also free.",
        "criterion=cost",
        "option=alpha",
        "claim=clm-bbbbb",
        "effect=supports",
    )

    assert code == 0, output
    text = path.read_text()
    assert text.startswith(QUESTION.split("open_checks")[0])
    assert (
        "    note: Beta charges for them.\n"
        "  - claim: clm-bbbbb\n"
        "    effect: supports\n"
        "    option: alpha\n"
        "    criterion: cost\n"
        "    note: Also free.\n"
        "open_checks: []\n"
    ) in text


def test_add_to_an_empty_list_writes_a_block_list(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"

    code, output = sothen_set("q-ccccc", "--add", "open_checks", "text=Ask beta for its fees.")

    assert code == 0, output
    assert "open_checks:\n  - text: Ask beta for its fees.\nchosen: null\n" in path.read_text()


def test_remove_deletes_an_entry_or_a_field(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"

    code, output = sothen_set(
        "q-ccccc", "--remove", "evidence[claim=clm-aaaaa,option=beta]", "--remove", "revisit"
    )

    assert code == 0, output
    data = yaml.safe_load(path.read_text())
    assert [e["option"] for e in data["evidence"]] == ["alpha"]
    assert "revisit" not in data


def test_one_command_settles_a_question(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"

    code, output = sothen_set(
        "q-ccccc",
        "state=decided",
        "chosen=alpha",
        "probability=80%",
        "decided_on=2026-12-20",
        "revisit=2027-06-20",
    )

    assert code == 0, output
    text = path.read_text()
    assert "decided_on: 2026-12-20\n" in text
    assert "probability: 80%\n" in text
    assert runner.invoke(app, ["check"]).exit_code == 0


def test_a_list_of_ids_is_set_whole(project: Path) -> None:
    path = project / "claims" / "clm-aaaaa.yml"

    code, output = sothen_set("clm-aaaaa", "status=superseded", "superseded_by=clm-bbbbb")

    assert code == 0, output
    text = path.read_text()
    assert "status: superseded\nsuperseded_by: [clm-bbbbb]\nrecheck_by:" in text


def test_a_wrong_field_or_value_writes_nothing_and_names_the_fix(project: Path) -> None:
    before = (project / "claims" / "clm-aaaaa.yml").read_text()

    code, output = sothen_set("clm-aaaaa", "statment=x")
    assert code == 1
    assert "unknown field: this file takes title, statement" in output

    code, output = sothen_set("clm-aaaaa", "recheck_by=next year")
    assert code == 1
    assert "YYYY-MM-DD" in output

    code, output = sothen_set("clm-aaaaa", "status=wrong")
    assert code == 1
    assert "refuted" in output
    assert (project / "claims" / "clm-aaaaa.yml").read_text() == before


def test_an_edit_that_adds_a_check_error_writes_nothing(project: Path) -> None:
    before = (project / "questions" / "q-ccccc.yml").read_text()

    code, output = sothen_set("q-ccccc", "evidence[claim=clm-aaaaa,option=beta].criterion=speed")

    assert code == 1
    assert "unknown-criterion" in output
    assert (project / "questions" / "q-ccccc.yml").read_text() == before


def test_an_error_the_item_already_had_does_not_block_an_edit(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"
    path.write_text(
        QUESTION.replace("criterion: cost\n    note: Free", "criterion: speed\n    note: Free")
    )

    code, output = sothen_set("q-ccccc", "title=Broker for ETFs")

    assert code == 0, output


@pytest.mark.usefixtures("project")
def test_removing_a_citation_is_not_blocked_by_its_pin() -> None:
    assert runner.invoke(app, ["clear", "q-ccccc"]).exit_code == 0

    code, output = sothen_set("q-ccccc", "--remove", "evidence[claim=clm-aaaaa,option=beta]")

    assert code == 0, output


def test_the_same_edit_goes_to_several_items_or_to_none(project: Path) -> None:
    # The other claim already cites a missing item, so only the first gains the error.
    other = project / "claims" / "clm-bbbbb.yml"
    other.write_text(
        other.read_text().replace(
            "status: active\n", "status: superseded\nsuperseded_by: [clm-zzzzz]\n"
        )
    )
    first, second = (project / "claims" / "clm-aaaaa.yml").read_text(), other.read_text()

    code, _ = sothen_set("clm-aaaaa", "clm-bbbbb", "status=superseded", "superseded_by=clm-zzzzz")
    assert code == 1
    assert (project / "claims" / "clm-aaaaa.yml").read_text() == first
    assert other.read_text() == second

    other.write_text(second.replace("status: superseded\nsuperseded_by: [clm-zzzzz]\n", ""))
    code, output = sothen_set("clm-aaaaa", "clm-bbbbb", "status=refuted")
    assert code == 0, output
    assert output.count("wrote") == 2


def test_a_new_field_goes_where_the_schema_puts_it(project: Path) -> None:
    path = project / "questions" / "q-ccccc.yml"

    code, output = sothen_set("q-ccccc", "options[id=beta].text=The other broker.")

    assert code == 0, output
    assert "  - id: beta\n    text: The other broker.\ncriteria:" in path.read_text()


@pytest.mark.usefixtures("project")
def test_an_unknown_item_or_a_stray_argument_writes_nothing() -> None:
    code, output = sothen_set("clm-zzzzz", "status=refuted")
    assert code == 1
    assert "no such item: clm-zzzzz" in output

    code, output = sothen_set("status")
    assert code == 1
    assert "not an item ID or FIELD=VALUE: status" in output


def test_basis_entries_are_edited_and_added_by_their_kind(project: Path) -> None:
    path = project / "claims" / "clm-aaaaa.yml"

    code, output = sothen_set("clm-aaaaa", "basis[publisher=Broker X].accessed=2026-12-20")
    assert code == 0, output
    code, output = sothen_set("clm-aaaaa", "--add", "basis", "claim=clm-bbbbb", "note=Same fees.")
    assert code == 0, output

    text = path.read_text()
    assert "    accessed: 2026-12-20\n" in text
    assert "  - claim: clm-bbbbb\n    note: Same fees.\nreasoning:" in text


@pytest.mark.usefixtures("project")
def test_a_template_value_takes_the_layout_of_a_new_one() -> None:
    [path] = runner.invoke(app, ["new", "claim"]).output.split()
    long = " ".join(["Broker X charges nothing for transfers."] * 4)

    code, output = sothen_set(
        Path(path).stem, "--remove", "basis[url=]", "title=Fees", f"statement={long}"
    )

    assert code == 0, output
    text = Path(path).read_text()
    assert "title: Fees\nstatement: >-\n  Broker X" in text


@pytest.mark.usefixtures("project")
def test_a_template_is_filled_one_field_at_a_time() -> None:
    [path] = runner.invoke(app, ["new", "question"]).output.split()
    item_id = Path(path).stem

    for edit in (
        ["title=Broker"],
        ["question=Which broker should hold the ETFs?"],
        ["options[id=].id=alpha"],
        ["--add", "options", "id=beta"],
    ):
        code, output = sothen_set(item_id, *edit)
        assert code == 0, output

    data = yaml.safe_load(Path(path).read_text())
    assert data["title"] == "Broker"
    assert data["options"] == [{"id": "alpha"}, {"id": "beta"}]


@pytest.mark.usefixtures("project")
def test_an_edit_to_a_template_that_breaks_another_field_writes_nothing() -> None:
    [path] = runner.invoke(app, ["new", "question"]).output.split()
    item_id = Path(path).stem
    assert sothen_set(item_id, "title=Broker")[0] == 0
    before = Path(path).read_text()

    code, output = sothen_set(item_id, "question=Which broker?", "mode=bogus")
    assert code == 1
    assert "mode:" in output and "question:" not in output

    code, output = sothen_set(item_id, "title=")
    assert code == 1
    assert "title: must not be empty" in output
    assert Path(path).read_text() == before


def test_a_comment_on_a_field_stays_when_the_field_is_set(project: Path) -> None:
    path = project / "claims" / "clm-aaaaa.yml"

    code, output = sothen_set("clm-aaaaa", "reasoning=The price list says so.")

    assert code == 0, output
    text = path.read_text()
    assert "reasoning: The price list says so." in text
    assert "# kept as written" in text
