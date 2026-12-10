import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from claim_ledger.cli import app
from tests.helpers import choose_question, web_claim

runner = CliRunner()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init"]).exit_code == 0
    return tmp_path / "ledger"


def write(path: Path, content: dict[str, object]) -> None:
    path.write_text(yaml.safe_dump(content), encoding="utf-8")


def test_commands_outside_a_ledger_explain_how_to_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["check"])

    assert result.exit_code == 2
    assert "ledger init" in result.output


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
    (project / "ledger.toml").write_text('profile = "web"\n[recheck]\nprice_list = "3 months"\n')

    [path] = runner.invoke(app, ["new", "claim", "--channel", "price_list"]).output.split()

    assert "recheck_by: null" not in Path(path).read_text()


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
    final = runner.invoke(app, ["check", "--json"])
    summary = json.loads(final.output)["summary"]
    assert final.exit_code == 0
    assert summary["unpinned"] == 0 and summary["errors"] == 0


def test_show_lists_citers_and_flags(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim(recheck_by="2020-01-01"))
    write(project / "questions" / "q-qqqqq.yml", choose_question([{"claim": "clm-aaaaa", "option": "alpha", "criterion": "cost", "effect": "supports"}]))

    output = runner.invoke(app, ["show", "clm-aaaaa"]).output

    assert "q-qqqqq" in output and "stale" in output


@pytest.mark.usefixtures("project")
def test_review_and_clear_reject_unknown_items() -> None:
    assert runner.invoke(app, ["review", "clm-zzzzz"]).exit_code == 2
    assert runner.invoke(app, ["clear", "clm-zzzzz"]).exit_code == 2
    assert runner.invoke(app, ["clear"]).exit_code == 2


def test_review_then_check_counts_no_unreviewed_items(project: Path) -> None:
    write(project / "claims" / "clm-aaaaa.yml", web_claim())

    assert runner.invoke(app, ["review", "clm-aaaaa"]).exit_code == 0

    summary = json.loads(runner.invoke(app, ["check", "--json"]).output)["summary"]
    assert summary["unreviewed"] == 0


def test_help_carries_the_guide_for_agents() -> None:
    result = runner.invoke(app, ["--help"])

    assert "ledger clear" in result.output
    assert "Agents do not run it" in result.output


def test_init_tells_how_to_point_agents_at_the_guide(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    assert "ledger --help" in runner.invoke(app, ["init"]).output
