import pytest
import yaml

from sothen.issues import Code
from tests.helpers import LedgerDir, choose_question, web_claim


def schema_messages(ledger: LedgerDir, item_id: str) -> list[tuple[str, str | None]]:
    return [
        (i.message, i.hint)
        for i in ledger.assess().report.issues
        if i.item == item_id and i.code is Code.SCHEMA
    ]


def test_unquoted_number_in_text_field_is_an_error_with_a_quoting_hint(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", "title: Level\nstatement: 1.90\n")

    [(message, hint)] = schema_messages(ledger, "clm-aaaaa")

    assert message.startswith("statement:") and "1.9" in message
    assert hint is not None and "quote" in hint


def test_yaml_boolean_in_text_field_is_an_error(ledger: LedgerDir) -> None:
    claim = web_claim()
    claim["basis"][0]["channel"] = False
    ledger.write("clm-aaaaa", claim)

    [(message, _)] = schema_messages(ledger, "clm-aaaaa")

    assert message.startswith("basis[0].channel:")


def test_quoted_and_unquoted_dates_are_both_accepted(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(recheck_by="2027-01-01"))
    text = (
        ledger.write("clm-bbbbb", web_claim())
        .read_text()
        .replace("recheck_by: '2027-06-01'", "recheck_by: 2027-06-01")
    )
    ledger.write("clm-bbbbb", text)

    assert ledger.snapshot().items.keys() == {"clm-aaaaa", "clm-bbbbb"}


def test_integer_date_is_rejected(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", "title: t\nstatement: s\nrecheck_by: 20270101\n")

    [(message, hint)] = schema_messages(ledger, "clm-aaaaa")

    assert message.startswith("recheck_by:")
    assert hint is not None and "YYYY-MM-DD" in hint


def test_basis_entry_without_a_known_key_names_the_allowed_keys(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", {"title": "t", "statement": "s", "basis": [{"website": "x"}]})

    [(message, _)] = schema_messages(ledger, "clm-aaaaa")

    assert message.startswith("basis[0]:") and "url" in message and "claim" in message


def test_misspelled_field_is_reported_at_its_path(ledger: LedgerDir) -> None:
    claim = web_claim()
    claim["basis"][0]["qoute"] = "x"
    ledger.write("clm-aaaaa", claim)

    [(message, hint)] = schema_messages(ledger, "clm-aaaaa")

    assert message.startswith("basis[0].qoute:")
    assert hint is not None and hint.startswith("unknown field: a url entry takes url, ")
    assert "quote" in hint


def test_unknown_field_hint_lists_the_fields_of_its_entry(ledger: LedgerDir) -> None:
    claim = web_claim(colour="red")
    claim["basis"].append({"said": "I hold a passport", "said_on": "2026-12-01", "by": "me"})
    ledger.write("clm-aaaaa", claim)
    ledger.write(
        "q-qqqqq",
        choose_question([{"claim": "clm-aaaaa", "option": "alpha", "weight": 2}]),
    )

    hints = {
        i.message.split(":")[0]: i.hint
        for i in ledger.assess().report.issues
        if i.code is Code.SCHEMA
    }

    assert hints["colour"] is not None and hints["colour"].startswith(
        "unknown field: this file takes title, statement, "
    )
    assert hints["basis[1].by"] == "unknown field: a said entry takes said, said_on"
    evidence = hints["evidence[0].weight"]
    assert evidence is not None
    assert evidence.startswith("unknown field: each entry in evidence takes claim, ")


def test_conclusion_must_be_a_boolean(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim(conclusion="true"))

    [(message, _)] = schema_messages(ledger, "clm-aaaaa")

    assert message.startswith("conclusion:")


def test_duplicate_yaml_key_is_a_parse_error(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", "title: t\nstatement: first\nstatement: second\n")

    assert Code.PARSE_ERROR in ledger.codes("clm-aaaaa")


def test_file_name_that_is_not_an_id_is_reported(ledger: LedgerDir) -> None:
    (ledger.root / "claims" / "CLM-001.yml").write_text("title: t\nstatement: s\n")
    (ledger.root / "claims" / "notes.txt").write_text("x")

    codes = ledger.codes()

    assert {Code.BAD_ID, Code.STRAY_FILE} <= codes


def test_claim_file_in_the_sources_folder_is_a_bad_id(ledger: LedgerDir) -> None:
    (ledger.root / "sources" / "clm-aaaaa.yml").write_text("title: t\nstatement: s\n")

    assert Code.BAD_ID in ledger.codes()


def test_unquoted_hypothesis_outcome_true_is_accepted(ledger: LedgerDir) -> None:
    ledger.write(
        "q-aaaaa",
        "title: t\nquestion: why?\nmode: explain\noptions:\n  - id: h1\n    text: it\n    outcome: true\n",
    )

    assert "q-aaaaa" in ledger.snapshot().items


def test_citing_a_broken_item_reports_only_the_broken_file(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", "title: [unclosed\n")
    ledger.write("clm-bbbbb", {"title": "t", "statement": "s", "basis": [{"claim": "clm-aaaaa"}]})

    assert Code.UNKNOWN_REF not in ledger.codes()
    assert Code.PARSE_ERROR in ledger.codes("clm-aaaaa")


def published_claim(published: str) -> dict[str, object]:
    claim = web_claim()
    claim["basis"][0]["published"] = published
    return claim


@pytest.mark.parametrize("published", ["2023", "2023-05", "2023-05-17"])
def test_published_accepts_a_year_a_month_or_a_full_date(ledger: LedgerDir, published: str) -> None:
    ledger.write("clm-aaaaa", published_claim(published))

    assert schema_messages(ledger, "clm-aaaaa") == []


@pytest.mark.parametrize("published", ["Spring 2023", "2023-13", "05/2023"])
def test_published_rejects_other_formats(ledger: LedgerDir, published: str) -> None:
    ledger.write("clm-aaaaa", published_claim(published))

    [(message, _)] = schema_messages(ledger, "clm-aaaaa")

    assert message.startswith("basis[0].published:") and "YYYY, YYYY-MM or YYYY-MM-DD" in message


def test_unquoted_published_year_asks_for_quotes(ledger: LedgerDir) -> None:
    text = (
        ledger.write("clm-aaaaa", published_claim("2023"))
        .read_text()
        .replace("published: '2023'", "published: 2023")
    )
    ledger.write("clm-aaaaa", text)

    [(message, _)] = schema_messages(ledger, "clm-aaaaa")

    assert "quote a year: '2023'" in message


def language_claim(language: object) -> dict[str, object]:
    claim = web_claim()
    claim["basis"][0]["language"] = language
    return claim


def test_url_entry_accepts_a_language_code(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", language_claim("nl"))

    assert schema_messages(ledger, "clm-aaaaa") == []


@pytest.mark.parametrize("language", ["Dutch", "NL", "nld"])
def test_language_rejects_anything_but_a_two_letter_code(ledger: LedgerDir, language: str) -> None:
    ledger.write("clm-aaaaa", language_claim(language))

    [(message, _)] = schema_messages(ledger, "clm-aaaaa")

    assert message.startswith("basis[0].language:") and "ISO 639-1" in message


def test_unquoted_norwegian_code_asks_for_quotes(ledger: LedgerDir) -> None:
    ledger.write(
        "clm-aaaaa", yaml.safe_dump(language_claim("no")).replace("language: 'no'", "language: no")
    )

    [(message, _)] = schema_messages(ledger, "clm-aaaaa")

    assert "quote the code: 'no'" in message


def test_source_language_takes_the_same_codes(ledger: LedgerDir) -> None:
    ledger.write(
        "src-aaaaa",
        {
            "title": "t",
            "source_type": "official",
            "publisher": "p",
            "url": "https://x.org",
            "language": "Dutch",
        },
    )

    [(message, _)] = schema_messages(ledger, "src-aaaaa")

    assert message.startswith("language:")
