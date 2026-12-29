import json
from importlib.metadata import version
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from sothen.cli import app
from tests.helpers import REVIEWER, choose_question, git_repo, inferred_claim, web_claim

runner = CliRunner()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init"]).exit_code == 0
    return tmp_path / "sothen"


def write(path: Path, content: dict[str, object]) -> None:
    path.write_text(yaml.safe_dump(content), encoding="utf-8")


def test_commands_outside_a_ledger_explain_how_to_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["check"])

    assert result.exit_code == 2
    assert "sothen init" in result.output


@pytest.mark.usefixtures("project")
def test_init_refuses_to_overwrite() -> None:
    assert runner.invoke(app, ["init"]).exit_code == 2


@pytest.mark.usefixtures("project")
def test_new_templates_fail_check_until_filled_in() -> None:
    result = runner.invoke(app, ["new", "claim", "-n", "2"])
    paths = result.output.split()

    assert len(paths) == 2 and all(Path(p).is_file() for p in paths)
    assert runner.invoke(app, ["check"]).exit_code == 1


@pytest.mark.usefixtures("project")
def test_new_explain_question_template_has_a_hypothesis() -> None:
    [path] = runner.invoke(app, ["new", "question", "--mode", "explain"]).output.split()

    assert "prior:" in Path(path).read_text()


def test_new_claim_recheck_date_follows_the_channel_offset(project: Path) -> None:
    (project / "sothen.toml").write_text('[recheck]\nprice_list = "3 months"\n')

    [path] = runner.invoke(app, ["new", "claim", "--channel", "price_list"]).output.split()

    assert "recheck_by: null" not in Path(path).read_text()


@pytest.mark.parametrize("value", ["2026-11-05", "1234567"])
def test_new_claim_writes_a_snapshot_in_place_of_a_recheck_date(project: Path, value: str) -> None:
    (project / "sothen.toml").write_text('[recheck]\ndefault = "6 months"\n')

    [path] = runner.invoke(app, ["new", "claim", "--snapshot", value]).output.split()
    claim = yaml.safe_load(Path(path).read_text())

    assert str(claim["snapshot_of"]) == value and "recheck_by" not in claim


def test_new_claim_refuses_a_snapshot_that_is_no_commit_or_date(project: Path) -> None:
    result = runner.invoke(app, ["new", "claim", "--snapshot", "main"])

    assert result.exit_code != 0 and "commit hash" in result.output
    assert not any((project / "claims").iterdir())


def test_id_prints_distinct_ids_without_creating_files(project: Path) -> None:
    ids = runner.invoke(app, ["id", "claim", "-n", "50"]).output.split()

    assert len(set(ids)) == 50 and all(i.startswith("clm-") for i in ids)
    assert not any((project / "claims").iterdir())


def test_bulk_flow_reaches_a_clean_check(project: Path) -> None:
    [claim_id] = runner.invoke(app, ["id", "claim"]).output.split()
    [question_id] = runner.invoke(app, ["id", "question"]).output.split()
    write(project / "claims" / f"{claim_id}.yml", web_claim())
    evidence = [{"claim": claim_id, "option": "alpha", "criterion": "cost", "effect": "supports"}]
    write(project / "questions" / f"{question_id}.yml", choose_question(evidence))

    first = runner.invoke(app, ["check"])
    assert first.exit_code == 0 and "1 unpinned" in first.output

    assert runner.invoke(app, ["clear", "--unpinned"]).exit_code == 0
    final = runner.invoke(app, ["check", "--format", "json"])
    summary = json.loads(final.output)["summary"]
    assert final.exit_code == 0
    assert summary["unpinned"] == 0 and summary["errors"] == 0


def test_check_prints_one_line_for_all_unpinned_citations_of_an_item(project: Path) -> None:
    for claim_id in ("clm-aaaaa", "clm-bbbbb", "clm-ccccc"):
        write(project / "claims" / f"{claim_id}.yml", web_claim())
    evidence = [
        {"claim": claim_id, "option": "alpha", "criterion": "cost", "effect": "supports"}
        for claim_id in ("clm-aaaaa", "clm-bbbbb")
    ]
    write(project / "questions" / "q-qqqqq.yml", choose_question(evidence))
    write(project / "claims" / "clm-ddddd.yml", inferred_claim("clm-ccccc"))

    lines = runner.invoke(app, ["check"]).output.splitlines()

    question_lines = [line for line in lines if line.startswith("WARNING q-qqqqq")]
    claim_lines = [line for line in lines if line.startswith("WARNING clm-ddddd unpinned")]
    assert len(question_lines) == 1 and len(claim_lines) == 1
    assert "the citations of clm-aaaaa, clm-bbbbb are not pinned yet" in question_lines[0]
    assert "the citation of clm-ccccc is not pinned yet" in claim_lines[0]
    assert "3 unpinned citations" in lines[-1]


def support(*claim_ids: str) -> dict[str, object]:
    return choose_question(
        [
            {"claim": claim_id, "option": "alpha", "criterion": "cost", "effect": "supports"}
            for claim_id in claim_ids
        ]
    )


@pytest.fixture
def two_questions(project: Path) -> Path:
    """q-aaaaa cites clm-aaaaa, which is pinned; q-bbbbb is titled Bank and cites nothing."""
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    write(project / "questions" / "q-aaaaa.yml", support("clm-aaaaa"))
    write(project / "questions" / "q-bbbbb.yml", choose_question(title="Bank"))
    assert runner.invoke(app, ["clear", "--unpinned"]).exit_code == 0
    return project


def test_check_lists_every_question_once_while_new_claims_are_unpinned(
    two_questions: Path,
) -> None:
    assert "Bank" not in runner.invoke(app, ["check"]).output
    for claim_id in ("clm-bbbbb", "clm-ccccc"):
        write(two_questions / "claims" / f"{claim_id}.yml", web_claim())
    write(
        two_questions / "questions" / "q-aaaaa.yml",
        support("clm-aaaaa", "clm-bbbbb", "clm-ccccc"),
    )

    output = runner.invoke(app, ["check"]).output

    assert "New claims: clm-bbbbb, clm-ccccc." in output
    assert output.count("Bank") == 1

    runner.invoke(app, ["clear", "--unpinned"])
    assert "Bank" not in runner.invoke(app, ["check"]).output


def test_check_does_not_list_questions_when_an_old_claim_is_cited_again(
    two_questions: Path,
) -> None:
    write(two_questions / "questions" / "q-bbbbb.yml", support("clm-aaaaa") | {"title": "Bank"})

    output = runner.invoke(app, ["check"]).output

    assert "1 unpinned citation" in output
    assert "New claim" not in output and "Bank" not in output


def test_check_prints_only_a_reminder_for_an_edited_claim(two_questions: Path) -> None:
    write(two_questions / "claims" / "clm-aaaaa.yml", web_claim(statement="It charges EUR 25."))

    output = runner.invoke(app, ["check"]).output

    assert "Edited claim: clm-aaaaa." in output
    assert "Bank" not in output


def test_github_format_does_not_list_questions(two_questions: Path) -> None:
    write(two_questions / "claims" / "clm-bbbbb.yml", web_claim())
    write(two_questions / "questions" / "q-aaaaa.yml", support("clm-aaaaa", "clm-bbbbb"))

    assert "Bank" not in runner.invoke(app, ["check", "--format", "github"]).output


@pytest.mark.usefixtures("project")
def test_json_output_keeps_its_keys() -> None:
    runner.invoke(app, ["new", "claim"])

    result = runner.invoke(app, ["check", "--format", "json"])
    output = json.loads(result.output)

    assert result.exit_code == 1
    assert set(output) == {"issues", "summary"}
    assert set(output["summary"]) == {
        "errors",
        "warnings",
        "info",
        "unpinned",
        "unreviewed",
        "ignored",
        "items",
    }
    assert output["issues"]
    assert all(
        set(issue) == {"severity", "code", "item", "path", "message", "hint"}
        for issue in output["issues"]
    )


def test_json_issues_name_the_file_they_are_about(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim(statement=""))
    (project / "state" / "clm-bbbbb.yml").write_text("[not, a, mapping]")

    issues = json.loads(runner.invoke(app, ["check", "--format", "json"]).output)["issues"]

    paths = {issue["path"] for issue in issues if issue["severity"] == "error"}
    assert paths == {
        str(Path("sothen", "claims", "clm-aaaaa.yml")),
        str(Path("sothen", "state", "clm-bbbbb.yml")),
    }


def test_github_format_annotates_files_relative_to_the_workspace(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_WORKSPACE", str(project.parent.parent))
    write(project / "claims" / "clm-aaaaa.yml", web_claim(statement=""))

    result = runner.invoke(app, ["check", "--format", "github"])

    workspace_relative = f"{project.parent.name}/sothen/claims/clm-aaaaa.yml"
    assert result.exit_code == 1
    assert f"::error file={workspace_relative},title=sothen schema::clm-aaaaa: " in result.output
    assert "ERROR   clm-aaaaa schema:" in result.output


def test_show_lists_citers_and_flags(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim(recheck_by="2020-01-01"))
    write(
        project / "questions" / "q-qqqqq.yml",
        choose_question(
            [{"claim": "clm-aaaaa", "option": "alpha", "criterion": "cost", "effect": "supports"}]
        ),
    )

    output = runner.invoke(app, ["show", "clm-aaaaa"]).output

    assert "q-qqqqq" in output and "stale" in output


def test_show_without_an_id_lists_each_question_on_one_whole_line(project: Path) -> None:
    long_title = "Which broker should hold the ETFs " * 6 + "for 30 years"
    write(
        project / "questions" / "q-aaaaa.yml",
        choose_question(title="Old", state="decided", chosen="beta", decided_on="2025-01-01"),
    )
    write(
        project / "questions" / "q-bbbbb.yml",
        choose_question(title="New", state="decided", chosen="alpha", decided_on="2026-01-01"),
    )
    (project / "questions" / "q-ccccc.yml").write_text(
        yaml.safe_dump(choose_question()).replace("title: Broker", f"title: |-\n  {long_title}")
    )
    write(project / "questions" / "q-ddddd.yml", choose_question(title="Gone", state="withdrawn"))

    lines = runner.invoke(app, ["show"]).output.splitlines()[1:]

    assert [line.split()[0] for line in lines] == ["q-ccccc", "q-bbbbb", "q-aaaaa", "q-ddddd"]
    assert lines[0].endswith(long_title)
    assert lines[1].split()[1] == "decided" and lines[1].split()[-2:] == ["alpha", "New"]


def test_show_without_an_id_names_the_worst_flag_and_counts_the_rest(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim(status="refuted"))
    evidence = [
        {"claim": "clm-aaaaa", "option": "alpha", "criterion": "cost", "effect": "supports"}
    ]
    question = choose_question(
        evidence,
        state="decided",
        chosen="alpha",
        decided_on="2019-01-01",
        probability="80%",
        revisit="2020-01-01",
    )
    write(project / "questions" / "q-qqqqq.yml", question)
    runner.invoke(app, ["clear", "q-qqqqq"])

    [line] = runner.invoke(app, ["show"]).output.splitlines()[1:]

    flag, _, others = line.split()[2].partition("+")
    assert flag == "cites-invalid" and int(others) >= 1


def test_show_without_an_id_gives_the_hypotheses_found_true(project: Path) -> None:
    question = choose_question(
        mode="explain",
        criteria=[],
        state="decided",
        options=[
            {"id": "leak", "text": "A leak.", "prior": "60%", "outcome": "true"},
            {"id": "drift", "text": "Drift.", "prior": "40%", "outcome": "false"},
        ],
    )
    write(project / "questions" / "q-qqqqq.yml", question)

    [line] = runner.invoke(app, ["show"]).output.splitlines()[1:]

    assert "leak" in line and "drift" not in line


def test_show_without_an_id_lists_a_question_that_failed_to_load(project: Path) -> None:
    (project / "questions" / "q-qqqqq.yml").write_text("title: [unclosed\n")

    [line] = runner.invoke(app, ["show"]).output.splitlines()[1:]

    assert line.split()[:2] == ["q-qqqqq", "unreadable"]


@pytest.mark.usefixtures("project")
def test_show_without_an_id_in_an_empty_ledger_and_with_filters() -> None:
    assert "no questions" in runner.invoke(app, ["show"]).output
    assert runner.invoke(app, ["show", "--evidence"]).exit_code == 2


def _question_with_evidence(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim(statement="Alpha charges no fee."))
    write(project / "claims" / "clm-bbbbb.yml", web_claim(statement="Beta charges 2 EUR a trade."))
    write(project / "claims" / "clm-ccccc.yml", web_claim(statement="Fees add up over 30 years."))
    evidence = [
        {
            "claim": "clm-aaaaa",
            "option": "alpha",
            "criterion": "cost",
            "effect": "supports",
            "note": "Cheapest.",
        },
        {"claim": "clm-bbbbb", "option": "beta", "criterion": "cost", "effect": "against"},
        {"claim": "clm-ccccc", "option": None, "criterion": "cost", "effect": "supports"},
    ]
    checks = [{"text": "Does beta charge for custody?", "option": "beta", "criterion": "cost"}]
    write(project / "questions" / "q-qqqqq.yml", choose_question(evidence, open_checks=checks))


def test_show_question_prints_a_matrix_with_open_check_counts(project: Path) -> None:
    _question_with_evidence(project)

    lines = runner.invoke(app, ["show", "q-qqqqq"]).output.splitlines()

    [cost_row] = [line for line in lines if line.strip().startswith("cost (consider)")]
    assert cost_row.split()[2:] == ["+1", "-1", "?1", "+1"]
    assert any("option alpha: in play; 1 supporting" in line for line in lines)
    assert "Alpha charges no fee." not in "\n".join(lines)


def test_show_question_prints_option_and_criterion_text(project: Path) -> None:
    question = choose_question(
        options=[{"id": "alpha", "text": "Alpha Bank, the  online broker."}, {"id": "beta"}],
        criteria=[{"id": "cost", "kind": "consider", "text": "Low yearly fees."}],
    )
    write(project / "questions" / "q-qqqqq.yml", question)

    lines = runner.invoke(app, ["show", "q-qqqqq"]).output.splitlines()

    alpha = next(i for i, line in enumerate(lines) if "option alpha:" in line)
    assert lines[alpha + 1].strip() == "Alpha Bank, the online broker."
    assert "option beta:" in lines[alpha + 2]
    assert any(line.strip() == "cost (consider): Low yearly fees." for line in lines)


def test_show_evidence_lists_each_claim_once_with_what_it_bears_on(project: Path) -> None:
    _question_with_evidence(project)
    question = choose_question(
        [
            {"claim": "clm-aaaaa", "option": "alpha", "criterion": "cost", "effect": "supports"},
            {"claim": "clm-aaaaa", "option": "beta", "criterion": "cost", "effect": "supports"},
            {"claim": "clm-bbbbb", "option": "beta", "criterion": "cost", "effect": "against"},
        ],
        holds_if=["clm-ccccc"],
        open_checks=[
            {"text": "Does beta charge for custody?", "option": "beta", "criterion": "cost"}
        ],
    )
    write(project / "questions" / "q-qqqqq.yml", question)

    output = runner.invoke(app, ["show", "q-qqqqq", "--evidence"]).output
    lines = output[output.index("  evidence") :].splitlines()

    assert output.count("Alpha charges no fee.") == 1
    alpha = next(i for i, line in enumerate(lines) if "Alpha charges no fee." in line)
    assert lines[alpha + 1].strip() == "+ cost (consider): alpha, beta"
    fees = next(i for i, line in enumerate(lines) if "Fees add up over 30 years." in line)
    assert lines[fees + 1].strip() == "holds_if"
    assert "? beta / cost: Does beta charge for custody?" in output


def test_show_evidence_prints_notes_and_criterion_facts(project: Path) -> None:
    _question_with_evidence(project)

    output = runner.invoke(app, ["show", "q-qqqqq", "--evidence"]).output

    assert output.index("Alpha charges no fee.") < output.index("note: Cheapest.")
    assert "+ cost (consider): (no option)" in output


def test_show_evidence_keeps_the_options_asked_for_and_criterion_facts(project: Path) -> None:
    _question_with_evidence(project)

    output = runner.invoke(app, ["show", "q-qqqqq", "--evidence", "--option", "beta"]).output

    assert "Beta charges 2 EUR a trade." in output and "Fees add up over 30 years." in output
    assert "Alpha charges no fee." not in output
    assert "option alpha" not in output


def test_show_matrix_prints_only_the_title_and_the_matrix(project: Path) -> None:
    _question_with_evidence(project)

    lines = runner.invoke(app, ["show", "q-qqqqq", "--matrix"]).output.splitlines()

    assert lines[0].startswith("q-qqqqq  [question]")
    assert lines[1].startswith("  matrix")
    assert lines[2].split() == ["criterion", "alpha", "beta", "(no", "option)"]
    assert lines[3].split() == ["eligible", "(must)", ".", ".", "."]
    assert lines[4].split()[2:] == ["+1", "-1", "?1", "+1"]
    assert len(lines) == 5


def test_show_evidence_prints_no_matrix_unless_asked(project: Path) -> None:
    _question_with_evidence(project)

    evidence = runner.invoke(app, ["show", "q-qqqqq", "--evidence"]).output
    both = runner.invoke(app, ["show", "q-qqqqq", "--evidence", "--matrix"]).output

    assert "matrix" not in evidence and "option alpha" not in evidence
    assert "Alpha charges no fee." in evidence
    assert both.index("  matrix") < both.index("  evidence") < both.index("  open checks")


def test_show_matrix_of_a_question_with_no_criteria(project: Path) -> None:
    write(project / "questions" / "q-qqqqq.yml", choose_question(criteria=[]))

    output = runner.invoke(app, ["show", "q-qqqqq", "--matrix"]).output

    assert output.splitlines()[1] == "  matrix: none"


def test_show_rejects_filters_it_cannot_apply(project: Path) -> None:
    _question_with_evidence(project)

    assert runner.invoke(app, ["show", "q-qqqqq", "--option", "gamma"]).exit_code == 2
    assert runner.invoke(app, ["show", "q-qqqqq", "--matrix", "--option", "gamma"]).exit_code == 2
    assert runner.invoke(app, ["show", "clm-aaaaa", "--evidence"]).exit_code == 2
    assert runner.invoke(app, ["show", "clm-aaaaa", "--matrix"]).exit_code == 2
    assert runner.invoke(app, ["show", "--matrix"]).exit_code == 2


def test_show_counts_unchanged_dependencies_and_lists_the_rest(project: Path) -> None:
    _question_with_evidence(project)
    assert runner.invoke(app, ["clear", "q-qqqqq"]).exit_code == 0
    write(project / "claims" / "clm-bbbbb.yml", web_claim(statement="Beta charges 3 EUR a trade."))

    output = runner.invoke(app, ["show", "q-qqqqq"]).output

    assert "2 more unchanged" in output and "clm-bbbbb changed" in output
    assert "clm-aaaaa unchanged" not in output


@pytest.mark.usefixtures("project")
def test_review_and_clear_reject_unknown_items() -> None:
    assert runner.invoke(app, ["review", "clm-zzzzz"]).exit_code == 2
    assert runner.invoke(app, ["clear", "clm-zzzzz"]).exit_code == 2
    assert runner.invoke(app, ["clear"]).exit_code == 2


def test_clear_lists_a_few_cleared_items_and_counts_many(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    citers = [f"clm-b{c * 4}" for c in "bcdefg"]
    for citer in citers:
        write(project / "claims" / f"{citer}.yml", inferred_claim("clm-aaaaa"))

    one = runner.invoke(app, ["clear", citers[0]]).output
    many = runner.invoke(app, ["clear", "--unpinned"]).output

    assert one.strip() == f"cleared 1 item: {citers[0]}"
    assert many.strip() == "cleared 5 items: " + ", ".join(citers[1:])
    write(project / "claims" / "clm-aaaaa.yml", web_claim(statement="Changed."))
    assert runner.invoke(app, ["clear", *citers]).output.strip() == "cleared 6 items"


def test_review_then_check_counts_no_unreviewed_items(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())

    assert runner.invoke(app, ["review", "clm-aaaaa"]).exit_code == 0

    summary = json.loads(runner.invoke(app, ["check", "--format", "json"]).output)["summary"]
    assert summary["unreviewed"] == 0


def test_help_carries_the_guide_for_agents() -> None:
    result = runner.invoke(app, ["--help"])

    assert "sothen clear" in result.output
    assert "Agents do not run it" in result.output


def test_version_prints_the_installed_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.output == f"sothen {version('sothen')}\n"


def test_init_tells_how_to_point_agents_at_the_guide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    assert "read sothen/AGENTS.md" in runner.invoke(app, ["init"]).output


def test_init_gives_agents_a_file_for_the_projects_rules(project: Path) -> None:
    rules = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert "sothen show" in rules and "sothen --help" in rules
    # clm-z743i rests on this: agents read the file before every task.
    assert len(rules) < 500
    assert (project / "CLAUDE.md").read_text(encoding="utf-8") == "@AGENTS.md\n"
    assert runner.invoke(app, ["check"]).exit_code == 0


def test_show_names_the_reproduction(project: Path) -> None:
    claim = {"title": "F1", "statement": "F1 is 0.6.", "basis": [{"run": "r1"}]}
    write(project / "claims" / "clm-aaaaa.yml", {**claim, "reproduce": "run.sh"})

    output = runner.invoke(app, ["show", "clm-aaaaa"]).output

    assert "reproduce: run.sh" in output


def test_show_lists_everything_that_rests_on_a_claim_once(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    write(project / "claims" / "clm-bbbbb.yml", inferred_claim("clm-aaaaa"))
    write(project / "claims" / "clm-ccccc.yml", inferred_claim("clm-aaaaa", "clm-bbbbb"))
    write(
        project / "questions" / "q-qqqqq.yml",
        choose_question([{"claim": "clm-ccccc", "criterion": "cost", "effect": "supports"}]),
    )

    output = runner.invoke(app, ["show", "clm-aaaaa"]).output
    tree = output.split("cited by")[1].splitlines()[1:5]

    assert [line[: line.index("-") + 6] for line in tree] == [
        "    clm-bbbbb",
        "      clm-ccccc",
        "        q-qqqqq",
        "    clm-ccccc",
    ]
    assert tree[3].endswith("(shown above)")


def test_review_records_the_git_user_and_show_prints_it(project: Path) -> None:
    git_repo(project.parent)
    write(project / "claims" / "clm-aaaaa.yml", web_claim())

    runner.invoke(app, ["review", "clm-aaaaa"])

    assert f"by {REVIEWER}" in runner.invoke(app, ["show", "clm-aaaaa"]).output


def test_check_counts_items_that_fail_to_load(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    write(project / "claims" / "clm-bbbbb.yml", {"title": ""})
    (project / "claims" / "clm-ccccc.yml").write_text("[not a mapping", encoding="utf-8")
    write(project / "claims" / "not-an-id.yml", web_claim())

    summary = json.loads(runner.invoke(app, ["check", "--format", "json"]).output)["summary"]

    assert summary["items"] == 3


@pytest.mark.usefixtures("project")
def test_check_summary_counts_in_singular_and_plural() -> None:
    runner.invoke(app, ["new", "claim"])

    summary = runner.invoke(app, ["check"]).output.splitlines()[-1]

    assert summary.startswith("1 item: 5 errors, 0 warnings,")


def _check_codes() -> set[str]:
    output = json.loads(runner.invoke(app, ["check", "--format", "json"]).output)
    return {issue["code"] for issue in output["issues"]}


def test_delete_removes_the_item_its_state_and_its_ignore_entries(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    write(project / "claims" / "clm-bbbbb.yml", web_claim())
    config = project / "sothen.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + '\n[[ignore]]\nitem = "clm-aaaaa"\ncode = "claim-unused"\n'
        + '\n# kept\n[[ignore]]\nitem = "clm-bbbbb"\ncode = "claim-unused"\n',
        encoding="utf-8",
    )
    git_repo(project.parent)
    runner.invoke(app, ["review", "clm-aaaaa"])

    result = runner.invoke(app, ["delete", "clm-aaaaa"])

    assert result.exit_code == 0, result.output
    assert "removed 1 [[ignore]] entry" in result.output
    assert f"clm-aaaaa had been reviewed by {REVIEWER} on" in result.output
    assert sorted(p.name for p in project.rglob("*.yml")) == ["clm-bbbbb.yml"]
    assert '# kept\n[[ignore]]\nitem = "clm-bbbbb"' in config.read_text(encoding="utf-8")
    assert "# [[ignore]]" in config.read_text(encoding="utf-8")
    assert runner.invoke(app, ["check"]).exit_code == 0


def test_delete_refuses_while_another_item_names_the_item(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    write(project / "claims" / "clm-bbbbb.yml", inferred_claim("clm-aaaaa"))
    write(project / "claims" / "clm-ccccc.yml", web_claim(reasoning="See clm-aaaaa."))
    write(
        project / "claims" / "clm-ddddd.yml",
        web_claim(status="superseded", superseded_by=["clm-aaaaa"]),
    )
    before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}

    result = runner.invoke(app, ["delete", "clm-aaaaa"])

    assert result.exit_code == 1
    assert "nothing deleted" in result.output
    for named in ("clm-bbbbb (basis[0])", "clm-ccccc (reasoning)", "clm-ddddd (superseded_by)"):
        assert named in result.output
    assert {p: p.read_bytes() for p in project.rglob("*") if p.is_file()} == before


def test_delete_takes_items_that_name_each_other_in_one_call(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    write(project / "claims" / "clm-bbbbb.yml", inferred_claim("clm-aaaaa"))

    assert runner.invoke(app, ["delete", "clm-aaaaa", "clm-bbbbb"]).exit_code == 0

    assert list(project.rglob("*.yml")) == []


def test_delete_keeps_the_record_and_questions(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim(status="refuted"))
    write(project / "questions" / "q-bbbbb.yml", choose_question())

    result = runner.invoke(app, ["delete", "clm-aaaaa", "q-bbbbb"])

    assert result.exit_code == 1
    assert "clm-aaaaa is refuted" in result.output
    assert "q-bbbbb is a question" in result.output
    assert len(list(project.rglob("*.yml"))) == 2


def test_after_a_citation_is_removed_delete_leaves_the_citer_clean_but_still_flagged_on_changes(
    project: Path,
) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    write(project / "claims" / "clm-bbbbb.yml", web_claim())
    write(project / "claims" / "clm-ccccc.yml", inferred_claim("clm-aaaaa", "clm-bbbbb"))
    runner.invoke(app, ["clear", "clm-ccccc"])
    write(project / "claims" / "clm-ccccc.yml", inferred_claim("clm-bbbbb"))
    write(project / "claims" / "clm-bbbbb.yml", web_claim(statement="Changed."))

    assert runner.invoke(app, ["delete", "clm-aaaaa"]).exit_code == 0

    codes = _check_codes()
    assert "stale-accept" not in codes
    assert "cites-changed" in codes


def test_delete_takes_unfilled_templates_of_every_type_made_on_any_day(project: Path) -> None:
    made = [
        runner.invoke(app, ["new", *args]).output.strip()
        for args in (
            ["claim", "--channel", "linkedin"],
            ["claim", "--snapshot", "2026-11-05"],
            ["claim", "--snapshot", "abcdef1"],
            ["source"],
            ["question"],
            ["question", "--mode", "explain"],
        )
    ]
    claim = project.parent / made[0]
    claim.write_text(
        claim.read_text(encoding="utf-8").replace("accessed: 2", "accessed: 1"), encoding="utf-8"
    )
    item_ids = [Path(path).stem for path in made]

    result = runner.invoke(app, ["delete", *item_ids])

    assert result.exit_code == 0, result.output
    assert list(project.rglob("*.yml")) == []


def test_delete_refuses_a_template_with_a_field_filled_in(project: Path) -> None:
    path = project.parent / runner.invoke(app, ["new", "claim"]).output.strip()
    path.write_text(
        path.read_text(encoding="utf-8").replace('statement: ""', "statement: Half done."),
        encoding="utf-8",
    )

    result = runner.invoke(app, ["delete", path.stem])

    assert result.exit_code == 1
    assert f"{path.stem} failed to load" in result.output
    assert path.exists()


def test_delete_leaves_an_ignore_entry_it_cannot_cut_and_deletes_nothing(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())
    config = project / "sothen.toml"
    config.write_text(
        'ignore = [{item = "clm-aaaaa", code = "claim-unused"}]\n'
        + config.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    result = runner.invoke(app, ["delete", "clm-aaaaa"])

    assert result.exit_code == 2
    assert "remove them by hand" in result.output
    assert (project / "claims" / "clm-aaaaa.yml").exists()
