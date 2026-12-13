from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from sothen.fingerprint import fingerprint
from sothen.model import Claim, ItemType, LedgerItem
from tests.helpers import LedgerDir, web_claim

FLOW_STYLE = """statement: "Broker X charges nothing for outbound transfers."
title: Renamed
basis: [{source_type: official, publisher: Broker X, url: "https://example.org/prices.pdf",
  quote: Outbound transfer free, accessed: 2026-12-01, fetched_via: curl}]
recheck_by: 2028-01-01
"""


def fp(ledger: LedgerDir, item_id: str) -> str:
    return ledger.snapshot().fingerprints[item_id]


def test_formatting_title_recheck_and_access_date_do_not_change_the_fingerprint(
    ledger: LedgerDir,
) -> None:
    ledger.write("clm-aaaaa", web_claim())
    before = fp(ledger, "clm-aaaaa")

    ledger.write("clm-aaaaa", FLOW_STYLE)

    assert fp(ledger, "clm-aaaaa") == before


def test_marking_a_conclusion_does_not_change_the_fingerprint(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    before = fp(ledger, "clm-aaaaa")

    ledger.write("clm-aaaaa", web_claim(conclusion=True))

    assert fp(ledger, "clm-aaaaa") == before


def test_changing_the_quote_changes_the_fingerprint(ledger: LedgerDir) -> None:
    claim = web_claim()
    ledger.write("clm-aaaaa", claim)
    before = fp(ledger, "clm-aaaaa")

    claim["basis"][0]["quote"] = "Outbound transfer EUR 25"
    ledger.write("clm-aaaaa", claim)

    assert fp(ledger, "clm-aaaaa") != before


def test_status_change_changes_the_fingerprint(ledger: LedgerDir) -> None:
    ledger.write("clm-aaaaa", web_claim())
    before = fp(ledger, "clm-aaaaa")

    ledger.write("clm-aaaaa", web_claim(status="refuted"))

    assert fp(ledger, "clm-aaaaa") != before


def _claim_item(statement: str, reasoning: str) -> LedgerItem:
    claim = Claim(title="t", statement=statement, reasoning=reasoning)
    return LedgerItem("clm-aaaaa", ItemType.CLAIM, Path("claims/clm-aaaaa.yml"), claim)


words = st.lists(st.text(alphabet="abcxyz.,", min_size=1, max_size=6), min_size=1, max_size=8)
gaps = st.lists(st.sampled_from([" ", "  ", "\n", " \n  ", "\t"]), min_size=8, max_size=8)


@given(words, gaps)
def test_whitespace_runs_in_prose_do_not_change_the_fingerprint(
    parts: list[str], spacing: list[str]
) -> None:
    plain = " ".join(parts)
    spaced = "".join(p + g for p, g in zip(parts, spacing))

    assert fingerprint(_claim_item(plain, plain)) == fingerprint(_claim_item(spaced, "\n" + spaced))
