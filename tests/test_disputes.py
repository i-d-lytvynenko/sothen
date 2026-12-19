from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from sothen.cli import app
from sothen.issues import Code
from tests.helpers import LedgerDir, choose_question, inferred_claim, web_claim

runner = CliRunner()


def conflict(*claims: str, **extra: Any) -> dict[str, Any]:
    question: dict[str, Any] = {
        "title": "Conflict",
        "question": "Which holds?",
        "mode": "explain",
        "disputes": list(claims),
        "options": [
            {"id": "first-wrong", "text": "The first is wrong.", "outcome": "open"},
            {"id": "second-wrong", "text": "The second is wrong.", "outcome": "open"},
        ],
        "evidence": [
            {"claim": claims[0], "option": "second-wrong", "effect": "supports"},
            {"claim": claims[1], "option": "first-wrong", "effect": "supports"},
        ],
    }
    question.update(extra)
    return question


@pytest.fixture
def disputed(ledger: LedgerDir) -> LedgerDir:
    """Two claims in an open conflict, and a finding that rests on the first."""
    ledger.write("clm-aaaaa", web_claim("Broker X charges nothing for transfers."))
    ledger.write("clm-bbbbb", web_claim("Broker X charges 5 EUR per transfer."))
    ledger.write("clm-fffff", inferred_claim("clm-aaaaa", statement="Broker X is cheap."))
    ledger.write("q-ddddd", conflict("clm-aaaaa", "clm-bbbbb"))
    return ledger


def test_an_item_that_cites_one_side_is_warned(disputed: LedgerDir) -> None:
    [issue] = [i for i in disputed.assess().report.issues if i.code is Code.CITES_DISPUTED]

    assert issue.item == "clm-fffff"
    assert "q-ddddd" in issue.message and "clm-bbbbb" in issue.message


def test_an_item_that_cites_every_side_is_not_warned(disputed: LedgerDir) -> None:
    disputed.write(
        "clm-fffff", inferred_claim("clm-aaaaa", "clm-bbbbb", statement="Broker X is cheap.")
    )

    assert Code.CITES_DISPUTED not in disputed.codes()


@pytest.mark.parametrize(
    ("change", "settled"),
    [
        ({"state": "withdrawn"}, True),
        (
            {"state": "decided", "options": [{"id": "h", "text": "t", "outcome": "unresolved"}]},
            False,
        ),
    ],
)
def test_the_warning_lasts_until_the_conflict_is_settled_or_withdrawn(
    disputed: LedgerDir, change: dict[str, Any], settled: bool
) -> None:
    disputed.write("q-ddddd", conflict("clm-aaaaa", "clm-bbbbb", **change))

    assert (Code.CITES_DISPUTED not in disputed.codes()) is settled


def test_refuting_one_side_settles_the_conflict_without_failing_its_question(
    disputed: LedgerDir,
) -> None:
    disputed.write("clm-aaaaa", web_claim("Broker X charges nothing.", status="refuted"))
    disputed.write(
        "q-ddddd",
        conflict(
            "clm-aaaaa",
            "clm-bbbbb",
            state="decided",
            options=[{"id": "first-wrong", "text": "The first is wrong.", "outcome": "true"}],
        ),
    )

    assert disputed.codes("q-ddddd").isdisjoint(
        {Code.CITES_INVALID, Code.DISPUTE_UNSETTLED, Code.DISPUTED_INACTIVE}
    )
    assert Code.CITES_DISPUTED not in disputed.codes()
    assert Code.CITES_INVALID in disputed.codes("clm-fffff")


def test_a_decided_conflict_with_both_sides_active_warns(disputed: LedgerDir) -> None:
    disputed.write(
        "q-ddddd",
        conflict(
            "clm-aaaaa",
            "clm-bbbbb",
            state="decided",
            options=[{"id": "first-wrong", "text": "The first is wrong.", "outcome": "true"}],
        ),
    )

    assert Code.DISPUTE_UNSETTLED in disputed.codes("q-ddddd")


def test_a_side_superseded_while_open_points_to_its_replacement(disputed: LedgerDir) -> None:
    disputed.write("clm-ccccc", web_claim("Broker X charges 5 EUR per transfer abroad."))
    disputed.write("clm-bbbbb", web_claim(status="superseded", superseded_by=["clm-ccccc"]))

    [issue] = [i for i in disputed.assess().report.issues if i.code is Code.DISPUTED_INACTIVE]
    assert issue.item == "q-ddddd" and issue.hint is not None and "clm-ccccc" in issue.hint


def test_disputes_needs_two_known_claims_in_explain_mode(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-ddddd", conflict("clm-aaaaa", "clm-zzzzz"))
    ledger.write("q-eeeee", conflict("clm-aaaaa", "clm-aaaaa", disputes=["clm-aaaaa"]))
    ledger.write("q-fffff", choose_question(disputes=["clm-aaaaa", "clm-zzzzz"]))

    assert Code.UNKNOWN_REF in ledger.codes("q-ddddd")
    assert Code.SCHEMA in ledger.codes("q-eeeee")
    assert Code.MODE_FIELD in ledger.codes("q-fffff")


@pytest.fixture
def project(disputed: LedgerDir, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(disputed.root.parent)
    return disputed.root


def test_dispute_writes_a_question_that_cites_each_side(project: Path) -> None:
    (project / "questions" / "q-ddddd.yml").unlink()

    result = runner.invoke(app, ["dispute", "clm-aaaaa", "clm-bbbbb"])

    assert result.exit_code == 0
    question = yaml.safe_load(Path(result.output.strip()).read_text())
    assert question["disputes"] == ["clm-aaaaa", "clm-bbbbb"]
    assert len(question["options"]) == 3
    assert {e["claim"] for e in question["evidence"]} == {"clm-aaaaa", "clm-bbbbb"}
    assert runner.invoke(app, ["clear", "--unpinned"]).exit_code == 0
    check = runner.invoke(app, ["check"])
    assert check.exit_code == 0 and "cites-disputed" in check.output


@pytest.mark.parametrize(
    "args", [["clm-aaaaa"], ["clm-aaaaa", "clm-aaaaa"], ["clm-aaaaa", "clm-zzzzz"]]
)
@pytest.mark.usefixtures("project")
def test_dispute_needs_two_known_claims(args: list[str]) -> None:
    assert runner.invoke(app, ["dispute", *args]).exit_code == 2


def test_dispute_refuses_a_claim_that_is_not_active(project: Path) -> None:
    (project / "claims" / "clm-bbbbb.yml").write_text(yaml.safe_dump(web_claim(status="refuted")))

    result = runner.invoke(app, ["dispute", "clm-aaaaa", "clm-bbbbb"])

    assert result.exit_code == 2 and "refuted" in result.output


@pytest.mark.usefixtures("project")
def test_show_marks_a_disputed_claim() -> None:
    assert "disputed in q-ddddd by clm-bbbbb" in runner.invoke(app, ["show", "clm-aaaaa"]).output
