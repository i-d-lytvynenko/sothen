import subprocess
from typing import Any

import pytest

from sothen.issues import Code
from tests.helpers import LedgerDir, choose_question, git_repo, inferred_claim, web_claim


def support(
    claim_id: str, option: str | list[Any] | None = "alpha", criterion: str | None = "cost"
) -> dict[str, Any]:
    return {"claim": claim_id, "option": option, "criterion": criterion, "effect": "supports"}


def decided(evidence: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "state": "decided",
        "chosen": "alpha",
        "decided_on": "2026-12-01",
        "probability": "75%",
        "revisit": "2027-06-01",
    }
    fields.update(extra)
    return choose_question(evidence, **fields)


def test_evidence_must_name_known_options_and_criteria(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write(
        "q-qqqqq",
        choose_question(
            [support("clm-aaaaa", option="gamma"), support("clm-aaaaa", criterion=None)]
        ),
    )

    assert {Code.UNKNOWN_OPTION, Code.UNKNOWN_CRITERION} <= ledger.codes("q-qqqqq")


def test_choose_evidence_without_criterion_points_to_holds_if(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([support("clm-aaaaa", criterion=None)]))

    [issue] = [i for i in ledger.assess().report.issues if i.code is Code.UNKNOWN_CRITERION]

    assert "needs a criterion" in issue.message and "None" not in issue.message
    assert issue.hint is not None and "holds_if" in issue.hint


def test_decided_question_with_an_open_check_says_to_do_or_remove_it(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write(
        "q-qqqqq", decided([support("clm-aaaaa")], open_checks=[{"text": "Ask the broker."}])
    )

    [issue] = [i for i in ledger.assess().report.issues if i.code is Code.DECIDED_OPEN_CHECKS]

    assert issue.message == "decided with 1 open check left"
    assert issue.hint is not None and "remove" in issue.hint


def test_evidence_must_cite_a_claim(ledger: LedgerDir) -> None:
    ledger.write(
        "src-sssss", {"title": "t", "source_type": "official", "url": "https://x", "publisher": "p"}
    )
    ledger.write("q-qqqqq", choose_question([support("src-sssss"), support("clm-zzzzz")]))

    messages = [i.message for i in ledger.assess().report.issues if i.code is Code.UNKNOWN_REF]

    assert len(messages) == 2


def test_choose_question_rejects_hypothesis_fields_and_needs_criteria(ledger: LedgerDir) -> None:
    ledger.write("q-qqqqq", choose_question(criteria=[], options=[{"id": "alpha", "prior": "50%"}]))

    assert {Code.NO_CRITERIA, Code.MODE_FIELD} <= ledger.codes("q-qqqqq")


def test_duplicate_options_are_errors(ledger: LedgerDir) -> None:
    ledger.write("q-qqqqq", choose_question(options=[{"id": "alpha"}, {"id": "alpha"}]))

    assert Code.DUPLICATE_OPTION in ledger.codes("q-qqqqq")


def test_open_question_must_not_carry_a_choice(ledger: LedgerDir) -> None:
    ledger.write("q-qqqqq", choose_question(chosen="alpha"))

    assert Code.UNDECIDED_HAS_CHOICE in ledger.codes("q-qqqqq")


def test_complete_well_supported_decision_has_no_decision_issues(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write(
        "q-qqqqq", decided([support("clm-aaaaa"), support("clm-aaaaa", criterion="eligible")])
    )

    decision_codes = {
        Code.DECISION_INCOMPLETE,
        Code.DECISION_WITHOUT_FORECAST,
        Code.CHOSEN_WEAK_SUPPORT,
        Code.CHOSEN_MUST_UNSUPPORTED,
        Code.CHOSEN_RULED_OUT,
        Code.REVISIT_DUE,
    }
    assert not decision_codes & ledger.codes("q-qqqqq")


def test_decision_without_date_or_forecast(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", decided([support("clm-aaaaa")], decided_on=None, probability=None))

    assert {Code.DECISION_INCOMPLETE, Code.DECISION_WITHOUT_FORECAST} <= ledger.codes("q-qqqqq")


def test_choosing_a_ruled_out_option_is_an_error(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ruling = {
        "claim": "clm-aaaaa",
        "option": "alpha",
        "criterion": "eligible",
        "effect": "rules_out",
    }
    ledger.write("q-qqqqq", decided([ruling, support("clm-aaaaa")]))

    assert Code.CHOSEN_RULED_OUT in ledger.codes("q-qqqqq")


def test_choice_resting_only_on_weak_claims_is_warned(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(source_type="secondary"))
    ledger.write("q-qqqqq", decided([support("clm-aaaaa")]))

    assert Code.CHOSEN_WEAK_SUPPORT in ledger.codes("q-qqqqq")


def test_criterion_level_evidence_does_not_support_the_chosen_option(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write(
        "q-qqqqq",
        decided(
            [{"claim": "clm-aaaaa", "option": None, "criterion": "cost", "effect": "supports"}]
        ),
    )

    assert Code.CHOSEN_WEAK_SUPPORT in ledger.codes("q-qqqqq")


def test_chosen_option_needs_support_on_each_must_criterion(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    against = {
        "claim": "clm-aaaaa",
        "option": "alpha",
        "criterion": "eligible",
        "effect": "against",
    }
    other = support("clm-aaaaa", option="beta", criterion="eligible")
    general = support("clm-aaaaa", option=None, criterion="eligible")
    ledger.write("q-qqqqq", decided([support("clm-aaaaa"), against, other, general]))
    ledger.write(
        "q-rrrrr",
        decided([support("clm-aaaaa", option=["beta", "alpha"], criterion="eligible")]),
    )

    issues = ledger.assess().report.issues
    [issue] = [i for i in issues if i.item == "q-qqqqq" and i.code is Code.CHOSEN_MUST_UNSUPPORTED]
    assert "eligible" in issue.message
    assert Code.CHOSEN_MUST_UNSUPPORTED not in ledger.codes("q-rrrrr")


def test_passed_revisit_date_is_warned(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", decided([support("clm-aaaaa")], revisit="2026-12-01"))

    assert Code.REVISIT_DUE in ledger.codes("q-qqqqq")


def test_decided_explain_question_needs_an_outcome(ledger: LedgerDir) -> None:
    ledger.write(
        "q-qqqqq",
        {
            "title": "t",
            "question": "Why?",
            "mode": "explain",
            "state": "decided",
            "options": [{"id": "h1", "text": "x"}],
        },
    )

    assert Code.EXPLAIN_UNRESOLVED in ledger.codes("q-qqqqq")


def test_hypothesis_needs_text(ledger: LedgerDir) -> None:
    ledger.write(
        "q-qqqqq", {"title": "t", "question": "Why?", "mode": "explain", "options": [{"id": "h1"}]}
    )

    assert Code.MODE_FIELD in ledger.codes("q-qqqqq")


def test_ignore_entries_drop_matching_issues(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    assert Code.CLAIM_UNUSED in ledger.codes("clm-aaaaa")

    ledger.configure('[[ignore]]\nitem = "clm-aaaaa"\ncode = "claim-unused"\n')
    report = ledger.assess().report

    assert Code.CLAIM_UNUSED not in {i.code for i in report.issues}
    assert report.ignored == 1


def test_ignore_entry_for_a_missing_item_is_reported_and_cannot_silence_itself(
    ledger: LedgerDir,
) -> None:
    ledger.configure(
        '[[ignore]]\nitem = "clm-zzzzz"\ncode = "claim-unused"\n'
        '[[ignore]]\nitem = "clm-zzzzz"\ncode = "unknown-ignore"\n'
    )

    [issue] = ledger.assess().report.issues

    assert issue.code is Code.UNKNOWN_IGNORE and issue.item == "clm-zzzzz"
    assert issue.hint == "remove the entry"
    assert issue.file(ledger.root) == ledger.root / "sothen.toml"


@pytest.mark.parametrize(
    ("item_id", "fields", "code"),
    [
        ("clm-aaaaa", web_claim(), Code.CLAIM_UNUSED),
        (
            "src-sssss",
            {"title": "t", "source_type": "official", "url": "https://x"},
            Code.SOURCE_UNUSED,
        ),
    ],
)
def test_unused_item_hint_offers_to_delete_it(
    ledger: LedgerDir, item_id: str, fields: dict[str, Any], code: Code
) -> None:
    ledger.write(item_id, fields)

    [issue] = [i for i in ledger.assess().report.issues if i.code is code]

    assert issue.hint is not None and "delete it if nothing does" in issue.hint


def test_conclusion_is_not_warned_as_unused(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("clm-bbbbb", inferred_claim("clm-aaaaa", conclusion=True))

    assert Code.CLAIM_UNUSED not in ledger.codes("clm-bbbbb")


def test_channel_outside_the_vocabulary_is_warned(ledger: LedgerDir) -> None:
    ledger.configure('[vocab]\nchannel = ["terms"]\n')
    claim = web_claim()
    claim["basis"][0]["channel"] = "price_list"
    ledger.write("clm-aaaaa", claim)

    assert Code.UNKNOWN_CHANNEL in ledger.codes("clm-aaaaa")


def test_web_claim_without_recheck_date_is_warned(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(recheck_by=None))

    assert Code.NO_RECHECK in ledger.codes("clm-aaaaa")


def personal_claim(recheck_by: str | None = None) -> dict[str, Any]:
    claim: dict[str, Any] = {
        "title": "Personal fact",
        "statement": "I hold a valid passport.",
        "basis": [
            {"said": "stated in chat", "said_on": "2026-03-01"},
            {"test": "checked it", "done_on": "2026-05-31"},
        ],
    }
    if recheck_by is not None:
        claim["recheck_by"] = recheck_by
    return claim


def test_personal_claim_without_recheck_date_gets_the_configured_default_as_hint(
    ledger: LedgerDir,
) -> None:
    ledger.write("clm-aaaaa", personal_claim())

    [issue] = [i for i in ledger.assess().report.issues if i.code is Code.NO_RECHECK]
    assert issue.hint is not None and "2027-05-31" in issue.hint


def test_personal_claim_with_recheck_date_is_not_warned(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", personal_claim(recheck_by="2027-03-01"))

    assert Code.NO_RECHECK not in ledger.codes("clm-aaaaa")


def test_personal_claim_needs_no_recheck_date_without_a_personal_default(ledger: LedgerDir) -> None:
    ledger.configure('[recheck]\ndefault = "6 months"\n')
    ledger.write("clm-aaaaa", personal_claim())

    assert Code.NO_RECHECK not in ledger.codes("clm-aaaaa")


@pytest.mark.parametrize(
    "claim",
    [
        personal_claim() | {"snapshot_of": "2026-03-01"},
        web_claim(recheck_by=None, snapshot_of="2026-11-01"),
    ],
)
def test_a_snapshot_needs_no_recheck_date(ledger: LedgerDir, claim: dict[str, Any]) -> None:
    ledger.write("clm-aaaaa", claim)

    assert Code.NO_RECHECK not in ledger.codes("clm-aaaaa")


def test_a_snapshot_with_a_recheck_date_is_warned(ledger: LedgerDir) -> None:
    ledger.write(
        "clm-aaaaa", personal_claim(recheck_by="2027-03-01") | {"snapshot_of": "2026-03-01"}
    )
    ledger.write("clm-bbbbb", personal_claim(recheck_by="2027-03-01"))

    assert Code.SNAPSHOT_RECHECK in ledger.codes("clm-aaaaa")
    assert Code.SNAPSHOT_RECHECK not in ledger.codes("clm-bbbbb")


def test_required_section_requires_fields(ledger: LedgerDir) -> None:
    ledger.configure('[required]\nclaim = ["reproduce"]\n')
    ledger.write("clm-aaaaa", {"title": "t", "statement": "s", "basis": [{"run": "r1"}]})
    ledger.write(
        "clm-bbbbb",
        {"title": "t", "statement": "s", "basis": [{"run": "r1"}], "reproduce": "check.py"},
    )

    assert Code.REQUIRED_FIELD in ledger.codes("clm-aaaaa")
    assert Code.REQUIRED_FIELD not in ledger.codes("clm-bbbbb")


def test_url_inline_in_many_claims_suggests_a_source_item(ledger: LedgerDir) -> None:
    for item_id in ("clm-aaaaa", "clm-bbbbb", "clm-ccccc"):
        ledger.write(item_id, web_claim())

    assert Code.REPEATED_URL in ledger.codes()


def test_evidence_naming_several_options_counts_for_each(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", decided([support("clm-aaaaa", option=["beta", "alpha"])]))

    assert Code.CHOSEN_WEAK_SUPPORT not in ledger.codes("q-qqqqq")


def test_unknown_option_in_a_list_is_named(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([support("clm-aaaaa", option=["alpha", "gamma"])]))

    [issue] = [i for i in ledger.assess().report.issues if i.code is Code.UNKNOWN_OPTION]

    assert issue.message.endswith("unknown option gamma")


@pytest.mark.parametrize("options", [[], ["alpha", "alpha"], ["alpha", 5]])
def test_bad_option_list_is_one_schema_error_at_its_path(
    ledger: LedgerDir, options: list[Any]
) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([support("clm-aaaaa", option=options)]))

    [message] = [i.message for i in ledger.assess().report.issues if i.code is Code.SCHEMA]

    assert message.startswith("evidence[0].option: ")


def explain_question(*priors: str | None) -> dict[str, Any]:
    options = [{"id": f"h{n}", "text": "An explanation"} for n in range(1, len(priors) + 1)]
    for option, prior in zip(options, priors):
        if prior is not None:
            option["prior"] = prior
    return {
        "title": "t",
        "question": "Why did the total change?",
        "mode": "explain",
        "options": options,
    }


@pytest.mark.parametrize(
    "priors",
    [("30%", "70%"), ("0.25", "0.75"), ("33%", "33%", "33%"), ("12.5 %", "87.5%"), ("1", "0")],
)
def test_priors_as_percentages_or_decimals_summing_to_100_pass(
    ledger: LedgerDir, priors: tuple[str, ...]
) -> None:
    ledger.write("q-qqqqq", explain_question(*priors))

    assert not {Code.BAD_PRIOR, Code.PRIORS_SUM} & ledger.codes("q-qqqqq")


@pytest.mark.parametrize("prior", ["likely", "30", "150%", "1.5", "-0.2"])
def test_prior_that_is_not_a_probability_is_warned(ledger: LedgerDir, prior: str) -> None:
    ledger.write("q-qqqqq", explain_question(prior, "50%"))

    [issue] = [i for i in ledger.assess().report.issues if i.code is Code.BAD_PRIOR]

    assert issue.message.startswith("hypothesis h1:")


def test_priors_not_summing_to_100_are_warned(ledger: LedgerDir) -> None:
    ledger.write("q-qqqqq", explain_question("30%", "0.5"))

    [issue] = [i for i in ledger.assess().report.issues if i.code is Code.PRIORS_SUM]

    assert issue.message == "priors sum to 80%"


@pytest.mark.parametrize("missing", [None, ""])
def test_sum_is_not_checked_while_a_prior_is_missing(
    ledger: LedgerDir, missing: str | None
) -> None:
    ledger.write("q-qqqqq", explain_question("30%", missing))

    assert not {Code.BAD_PRIOR, Code.PRIORS_SUM} & ledger.codes("q-qqqqq")


def run_claim(**extra: Any) -> dict[str, Any]:
    return {"title": "t", "statement": "s", "conclusion": True, "basis": [{"run": "r1"}], **extra}


@pytest.mark.parametrize(
    ("claim", "flagged"),
    [
        (run_claim(), True),
        (run_claim(basis=[{"dataset": "tweets.csv"}]), True),
        (run_claim(reproduce="train.sh"), False),
        (run_claim(basis=[{"run": "r1"}, {"script": "train.sh"}]), False),
        (run_claim(status="refuted"), False),
        (web_claim(conclusion=True), False),
    ],
)
def test_runs_and_datasets_need_a_way_to_reproduce_them(
    ledger: LedgerDir, claim: dict[str, Any], flagged: bool
) -> None:
    (ledger.root.parent / "train.sh").write_text("")
    ledger.write("clm-aaaaa", claim)

    assert (Code.NO_REPRODUCTION in ledger.codes("clm-aaaaa")) is flagged


@pytest.mark.parametrize(
    "claim",
    [
        run_claim(reproduce="gone.sh"),
        run_claim(basis=[{"script": "gone.sh"}]),
        run_claim(basis=[{"code": "gone.sh", "note": "main()"}]),
    ],
)
def test_paths_must_exist_under_the_project_root(ledger: LedgerDir, claim: dict[str, Any]) -> None:
    ledger.write("clm-aaaaa", claim)
    assert Code.MISSING_PATH in ledger.codes("clm-aaaaa")

    (ledger.root.parent / "gone.sh").write_text("")
    assert Code.MISSING_PATH not in ledger.codes("clm-aaaaa")


def missing_path_messages(ledger: LedgerDir) -> list[str]:
    return [i.message for i in ledger.assess().report.issues if i.code is Code.MISSING_PATH]


@pytest.mark.parametrize(
    ("claim", "message"),
    [
        (run_claim(reproduce="/etc/hostname"), "reproduce path '/etc/hostname' is outside"),
        (run_claim(basis=[{"script": "../x.sh"}]), "script path '../x.sh' is outside"),
        (run_claim(basis=[{"code": "src/../../x"}]), "code path 'src/../../x' is outside"),
    ],
)
def test_paths_outside_the_project_root_fail(
    ledger: LedgerDir, claim: dict[str, Any], message: str
) -> None:
    ledger.write("clm-aaaaa", claim)

    [found] = missing_path_messages(ledger)
    assert found.startswith(message)


def test_reproduce_and_script_must_be_files_but_code_may_be_a_folder(ledger: LedgerDir) -> None:
    (ledger.root.parent / "src").mkdir()
    basis = [{"run": "r1"}, {"script": "src"}, {"code": "src"}]
    ledger.write("clm-aaaaa", run_claim(reproduce="src", basis=basis))

    assert missing_path_messages(ledger) == [
        "reproduce path 'src' is not a file",
        "script path 'src' is not a file",
    ]


def untracked_path_messages(ledger: LedgerDir) -> list[str]:
    return [i.message for i in ledger.assess().report.issues if i.code is Code.UNTRACKED_PATH]


def test_paths_git_does_not_track_warn_until_added(ledger: LedgerDir) -> None:
    project = ledger.root.parent
    git_repo(project)
    (project / "src").mkdir()
    (project / "src" / "model.py").write_text("")
    (project / "train.sh").write_text("")
    basis = [{"run": "r1"}, {"script": "train.sh"}, {"code": "src"}]
    ledger.write("clm-aaaaa", run_claim(basis=basis))

    assert untracked_path_messages(ledger) == [
        "code path 'src' is not tracked by git",
        "script path 'train.sh' is not tracked by git",
    ]

    subprocess.run(["git", "-C", str(project), "add", "train.sh", "src"], check=True)
    assert untracked_path_messages(ledger) == []


def test_untracked_paths_are_not_checked_outside_a_git_repo(ledger: LedgerDir) -> None:
    (ledger.root.parent / "train.sh").write_text("")
    ledger.write("clm-aaaaa", run_claim(basis=[{"run": "r1"}, {"script": "train.sh"}]))

    assert untracked_path_messages(ledger) == []


def test_untracked_paths_of_dead_claims_are_not_checked(ledger: LedgerDir) -> None:
    project = ledger.root.parent
    git_repo(project)
    (project / "train.sh").write_text("")
    basis = [{"run": "r1"}, {"script": "train.sh"}]
    ledger.write("clm-aaaaa", run_claim(status="refuted", basis=basis))

    assert untracked_path_messages(ledger) == []


def test_blank_reproduce_is_a_schema_error(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", run_claim(reproduce=" "))

    assert Code.SCHEMA in ledger.codes("clm-aaaaa")
