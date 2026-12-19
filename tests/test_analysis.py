from sothen.analysis import option_support, ruled_out, verify_next
from sothen.issues import Code
from sothen.model import Basis, Question
from tests.helpers import LedgerDir, choose_question, inferred_claim, web_claim


def bases(ledger: LedgerDir) -> dict[str, tuple[Basis, Basis]]:
    return {i: (b.kind, b.effective) for i, b in ledger.assess().bases.items()}


def eliminated(ledger: LedgerDir, question_id: str = "q-qqqqq") -> dict[str, list[str]]:
    assessment = ledger.assess()
    question = assessment.snapshot.items[question_id].data
    assert isinstance(question, Question)
    return ruled_out(assessment.snapshot, assessment.config, assessment.bases, question)


def rules_out(
    claim_id: str, option: str | list[str] = "beta", criterion: str = "eligible"
) -> dict[str, str | list[str]]:
    return {"claim": claim_id, "option": option, "criterion": criterion, "effect": "rules_out"}


def test_basis_is_derived_from_the_entries(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("clm-bbbbb", web_claim(source_type="secondary"))
    ledger.write(
        "clm-ccccc",
        {
            "title": "t",
            "statement": "s",
            "basis": [{"said": "I hold a valid passport", "said_on": "2026-12-01"}],
        },
    )
    ledger.write("clm-ddddd", {"title": "t", "statement": "s", "reasoning": "Just thinking."})
    ledger.write("clm-eeeee", {"title": "t", "statement": "s", "basis": [{"run": "mlflow:abc123"}]})
    ledger.write("clm-fffff", {"title": "t", "statement": "s", "basis": [{"code": "src/"}]})

    assert bases(ledger) == {
        "clm-aaaaa": (Basis.OFFICIAL, Basis.OFFICIAL),
        "clm-bbbbb": (Basis.SECONDARY, Basis.SECONDARY),
        "clm-ccccc": (Basis.PERSONAL, Basis.PERSONAL),
        "clm-ddddd": (Basis.ASSERTED, Basis.ASSERTED),
        "clm-eeeee": (Basis.OBSERVED, Basis.OBSERVED),
        "clm-fffff": (Basis.OBSERVED, Basis.OBSERVED),
    }


def test_inferred_claim_is_as_weak_as_its_weakest_input(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("clm-bbbbb", web_claim(source_type="secondary"))
    ledger.write("clm-ccccc", inferred_claim("clm-aaaaa", "clm-bbbbb"))
    ledger.write("clm-ddddd", inferred_claim("clm-ccccc"))

    derived = bases(ledger)

    assert derived["clm-ccccc"] == (Basis.INFERRED, Basis.SECONDARY)
    assert derived["clm-ddddd"] == (Basis.INFERRED, Basis.SECONDARY)


def test_claim_citing_a_source_item_takes_the_source_type(ledger: LedgerDir) -> None:
    ledger.write(
        "src-sssss",
        {
            "title": "CBS table",
            "source_type": "official",
            "url": "https://cbs.nl/x",
            "publisher": "CBS",
        },
    )
    ledger.write(
        "clm-aaaaa",
        {"title": "t", "statement": "s", "basis": [{"source": "src-sssss", "quote": "q"}]},
    )

    assert bases(ledger)["clm-aaaaa"] == (Basis.OFFICIAL, Basis.OFFICIAL)
    assert Code.SOURCE_UNUSED not in ledger.codes("src-sssss")


def test_claim_loop_does_not_hang_and_counts_as_unsupported(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", inferred_claim("clm-bbbbb"))
    ledger.write("clm-bbbbb", inferred_claim("clm-aaaaa"))

    assert {e for _, e in bases(ledger).values()} == {Basis.ASSERTED}


def test_only_strong_evidence_on_a_must_criterion_rules_an_option_out(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("clm-bbbbb", web_claim(source_type="secondary"))
    ledger.write(
        "q-qqqqq",
        choose_question([rules_out("clm-aaaaa", "beta"), rules_out("clm-bbbbb", "alpha")]),
    )

    assert eliminated(ledger) == {"beta": ["clm-aaaaa"]}
    assert Code.WEAK_RULES_OUT in ledger.codes("q-qqqqq")


def test_rules_out_on_a_consider_criterion_is_an_error(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([rules_out("clm-aaaaa", criterion="cost")]))

    assert eliminated(ledger) == {}
    assert Code.RULES_OUT_NEEDS_MUST in ledger.codes("q-qqqqq")


def test_gating_follows_the_ledger_configuration(ledger: LedgerDir) -> None:
    ledger.configure('[basis]\ncan_rule_out = ["official", "secondary"]\n')
    ledger.write("clm-bbbbb", web_claim(source_type="secondary"))
    ledger.write("q-qqqqq", choose_question([rules_out("clm-bbbbb")]))

    assert eliminated(ledger) == {"beta": ["clm-bbbbb"]}


def test_rules_out_on_several_options_eliminates_each(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([rules_out("clm-aaaaa", option=["alpha", "beta"])]))

    assert eliminated(ledger) == {"alpha": ["clm-aaaaa"], "beta": ["clm-aaaaa"]}


def test_inactive_claim_does_not_rule_out(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(status="refuted"))
    ledger.write("q-qqqqq", choose_question([rules_out("clm-aaaaa")]))

    assert eliminated(ledger) == {}


def test_explain_mode_rules_out_a_hypothesis_without_a_criterion(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write(
        "q-qqqqq",
        {
            "title": "t",
            "question": "Why did the total change?",
            "mode": "explain",
            "options": [
                {"id": "h1", "text": "Denominator moved", "prior": "60%"},
                {"id": "h2", "text": "Data revision"},
            ],
            "evidence": [{"claim": "clm-aaaaa", "option": "h2", "effect": "rules_out"}],
        },
    )

    assert eliminated(ledger) == {"h2": ["clm-aaaaa"]}
    assert not {Code.UNKNOWN_CRITERION, Code.NO_CRITERIA} & ledger.codes("q-qqqqq")


def test_support_summary_counts_only_evidence_naming_the_option(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("clm-bbbbb", web_claim(source_type="secondary"))
    ledger.write("clm-ccccc", web_claim())
    ledger.write(
        "q-qqqqq",
        choose_question(
            [
                {
                    "claim": "clm-aaaaa",
                    "option": "alpha",
                    "criterion": "cost",
                    "effect": "supports",
                },
                {
                    "claim": "clm-bbbbb",
                    "option": "alpha",
                    "criterion": "cost",
                    "effect": "supports",
                },
                {"claim": "clm-ccccc", "option": None, "criterion": "cost", "effect": "supports"},
            ]
        ),
    )
    assessment = ledger.assess()
    question = assessment.snapshot.items["q-qqqqq"].data
    assert isinstance(question, Question)

    support = {
        s.option: s
        for s in option_support(assessment.snapshot, assessment.config, assessment.bases, question)
    }

    assert (support["alpha"].by_basis, support["alpha"].supports) == (
        {Basis.OFFICIAL: 1, Basis.SECONDARY: 1},
        2,
    )
    assert support["alpha"].weak_support == ["clm-bbbbb"]
    assert (support["beta"].by_basis, support["beta"].supports) == ({}, 0)


def test_support_summary_leaves_out_refuted_and_superseded_claims(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(status="refuted"))
    ledger.write("clm-bbbbb", web_claim(status="superseded", superseded_by=["clm-ccccc"]))
    ledger.write("clm-ccccc", web_claim())
    ledger.write(
        "q-qqqqq",
        choose_question(
            [
                {"claim": c, "option": "alpha", "criterion": "cost", "effect": "supports"}
                for c in ("clm-aaaaa", "clm-bbbbb", "clm-ccccc")
            ]
        ),
    )
    assessment = ledger.assess()
    question = assessment.snapshot.items["q-qqqqq"].data
    assert isinstance(question, Question)

    support = {
        s.option: s
        for s in option_support(assessment.snapshot, assessment.config, assessment.bases, question)
    }

    assert (support["alpha"].by_basis, support["alpha"].supports) == ({Basis.OFFICIAL: 1}, 1)


def test_verify_next_ranks_weak_or_stale_claims_by_dependents(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(source_type="secondary"))
    ledger.write("clm-bbbbb", web_claim(recheck_by="2026-01-01"))
    ledger.write("clm-ccccc", web_claim())
    ledger.write("clm-ddddd", inferred_claim("clm-bbbbb"))
    ledger.write(
        "q-qqqqq",
        choose_question(
            [{"claim": "clm-ddddd", "option": "alpha", "criterion": "cost", "effect": "supports"}]
        ),
    )
    assessment = ledger.assess()

    ranked = verify_next(
        assessment.snapshot, assessment.config, assessment.bases, assessment.deps, assessment.today
    )

    assert [c.claim for c in ranked][:2] == ["clm-bbbbb", "clm-ddddd"]
    assert "clm-ccccc" not in [c.claim for c in ranked]
    assert "clm-aaaaa" in [c.claim for c in ranked]
