from sothen import actions
from sothen.issues import Code
from tests.helpers import TODAY, LedgerDir, choose_question, inferred_claim, web_claim


def cite(
    claim_id: str, option: str = "alpha", criterion: str = "cost", effect: str = "supports"
) -> dict[str, str]:
    return {"claim": claim_id, "option": option, "criterion": criterion, "effect": effect}


def clear(ledger: LedgerDir, *item_ids: str) -> None:
    actions.clear(ledger.snapshot(), ledger.root, list(item_ids))


def test_new_citation_is_unpinned_until_cleared(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    assert Code.UNPINNED in ledger.codes("q-qqqqq")

    clear(ledger, "q-qqqqq")

    assert Code.UNPINNED not in ledger.codes("q-qqqqq")
    assert ledger.assess().report.ok


def test_changed_claim_flags_its_citers_until_they_are_cleared(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    clear(ledger, "q-qqqqq")

    ledger.write("clm-aaaaa", web_claim(statement="Broker X charges EUR 25 per outbound transfer."))
    assert Code.CITES_CHANGED in ledger.codes("q-qqqqq")
    assert not ledger.assess().report.ok

    clear(ledger, "q-qqqqq")
    assert Code.CITES_CHANGED not in ledger.codes("q-qqqqq")


def test_renaming_a_claim_does_not_flag_its_citers(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    clear(ledger, "q-qqqqq")

    ledger.write("clm-aaaaa", web_claim(title="Better title", recheck_by="2027-09-01"))

    assert ledger.assess().report.ok


def test_only_direct_citers_are_flagged_and_deeper_items_are_possibly_affected(
    ledger: LedgerDir,
) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("clm-bbbbb", inferred_claim("clm-aaaaa"))
    ledger.write("q-qqqqq", choose_question([cite("clm-bbbbb")]))
    clear(ledger, "clm-bbbbb", "q-qqqqq")

    ledger.write("clm-aaaaa", web_claim(statement="Changed meaning."))
    assessment = ledger.assess()

    assert Code.CITES_CHANGED in ledger.codes("clm-bbbbb")
    assert Code.CITES_CHANGED not in ledger.codes("q-qqqqq")
    assert assessment.affected == {"q-qqqqq": {"clm-bbbbb"}}


def test_citing_a_refuted_claim_is_invalid(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(status="refuted"))
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    clear(ledger, "q-qqqqq")

    [issue] = [i for i in ledger.assess().report.issues if i.code is Code.CITES_INVALID]
    assert issue.item == "q-qqqqq"
    assert issue.hint is not None and "remove the citation of clm-aaaaa" in issue.hint


def test_citing_a_superseded_claim_names_its_replacement(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(status="superseded", superseded_by=["clm-bbbbb"]))
    ledger.write("clm-bbbbb", web_claim())
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    clear(ledger, "q-qqqqq")

    [issue] = [i for i in ledger.assess().report.issues if i.code is Code.CITES_INVALID]
    assert issue.hint == "cite clm-bbbbb instead"


def test_superseded_claim_needs_a_known_successor(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(status="superseded"))
    ledger.write("clm-bbbbb", web_claim(status="superseded", superseded_by=["clm-zzzzz"]))

    assert Code.SUPERSEDED_WITHOUT_SUCCESSOR in ledger.codes("clm-aaaaa")
    assert Code.UNKNOWN_REF in ledger.codes("clm-bbbbb")


def test_missing_item_hints_cover_a_typo_and_a_deleted_item(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", inferred_claim("clm-zzzzz", reasoning="See clm-yyyyy."))

    hints = {i.code: i.hint for i in ledger.assess().report.issues}

    for code in (Code.UNKNOWN_REF, Code.UNKNOWN_ID_IN_TEXT):
        hint = hints[code]
        assert hint is not None and "typo" in hint and "deleted" in hint


def test_expired_claim_is_stale_and_its_citers_are_warned(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(recheck_by="2026-12-01"))
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    clear(ledger, "q-qqqqq")

    assert Code.STALE in ledger.codes("clm-aaaaa")
    assert Code.CITES_STALE in ledger.codes("q-qqqqq")
    assert ledger.assess().report.ok
    assert ledger.assess().affected == {}
    assert Code.STALE not in ledger.codes("clm-aaaaa", today=TODAY.replace(month=11))


def test_clear_unpinned_keeps_a_changed_citation_flagged(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("clm-bbbbb", web_claim())
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    clear(ledger, "q-qqqqq")
    ledger.write("clm-aaaaa", web_claim(statement="Changed meaning."))
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa"), cite("clm-bbbbb")]))

    actions.clear_unpinned(ledger.snapshot(), ledger.root)

    codes = ledger.codes("q-qqqqq")
    assert Code.UNPINNED not in codes
    assert Code.CITES_CHANGED in codes


def test_removing_a_citation_leaves_a_stale_pin_until_cleared(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    clear(ledger, "q-qqqqq")

    ledger.write("q-qqqqq", choose_question())
    assert Code.STALE_ACCEPT in ledger.codes("q-qqqqq")

    clear(ledger, "q-qqqqq")
    assert Code.STALE_ACCEPT not in ledger.codes("q-qqqqq")


def test_state_without_an_item_is_an_orphan(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    actions.review(ledger.snapshot(), ledger.root, ["clm-aaaaa"], TODAY)

    (ledger.root / "claims" / "clm-aaaaa.yml").unlink()

    assert Code.ORPHAN_STATE in ledger.codes("clm-aaaaa")


def test_check_writes_nothing_and_clear_and_review_touch_only_state(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    ledger.write("q-qqqqq", choose_question([cite("clm-aaaaa")]))
    before = ledger.files()

    ledger.assess()
    assert ledger.files() == before

    clear(ledger, "q-qqqqq")
    actions.review(ledger.snapshot(), ledger.root, ["clm-aaaaa", "q-qqqqq"], TODAY)
    after = ledger.files()
    changed = {name for name in after if after[name] != before.get(name)}
    assert changed == {"state/q-qqqqq.yml", "state/clm-aaaaa.yml"}


def test_review_mark_holds_until_the_item_changes(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    actions.review(ledger.snapshot(), ledger.root, ["clm-aaaaa"], TODAY)
    assert ledger.assess().is_reviewed("clm-aaaaa")

    ledger.write("clm-aaaaa", web_claim(title="Renamed"))
    assert ledger.assess().is_reviewed("clm-aaaaa")

    ledger.write("clm-aaaaa", web_claim(statement="Different."))
    assert not ledger.assess().is_reviewed("clm-aaaaa")


def test_claims_citing_each_other_in_a_loop_are_reported(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", inferred_claim("clm-bbbbb"))
    ledger.write("clm-bbbbb", inferred_claim("clm-aaaaa"))
    ledger.write("clm-ccccc", inferred_claim("clm-ccccc"))

    issues = [i for i in ledger.assess().report.issues if i.code is Code.CYCLE]

    assert {i.item for i in issues} == {"clm-aaaaa", "clm-ccccc"}


def test_unknown_id_in_text_warns_and_cites_nothing(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(reasoning="Same as clm-zzzzz."))
    ledger.write(
        "q-qqqqq",
        choose_question(
            [cite("clm-aaaaa")],
            scope="See clm-aaaaa and q-yyyyy.",
            open_checks=[{"text": "Ask about q-yyyyy."}],
        ),
    )

    messages = sorted(
        i.message for i in ledger.assess().report.issues if i.code is Code.UNKNOWN_ID_IN_TEXT
    )

    assert messages == [
        "open_checks[0]: no item q-yyyyy",
        "reasoning: no item clm-zzzzz",
        "scope: no item q-yyyyy",
    ]
    assert Code.UNKNOWN_REF not in ledger.codes()
