import re
from datetime import date
from pathlib import Path

import pytest

from sothen.config import ConfigError, Duration, config_template, find_root, load_config
from sothen.issues import Code
from tests.helpers import LedgerDir, web_claim


def test_root_is_found_from_a_nested_directory(ledger: LedgerDir) -> None:
    nested = ledger.root.parent / "src" / "deep"
    nested.mkdir(parents=True)

    assert find_root(nested) == ledger.root
    assert find_root(ledger.root / "claims") == ledger.root


def test_no_root_outside_a_ledger_project(tmp_path: Path) -> None:
    assert find_root(tmp_path) is None


@pytest.mark.parametrize(
    "text",
    [
        'profile = "web"\n',
        '[basis]\ncan_rule_out = ["gold"]\n',
        '[[ignore]]\nitem = "x"\ncode = "nope"\n',
        '[recheck]\nlaw = "soon"\n',
        "long_statement = \n",
        "long_statement = 0\n",
    ],
)
def test_invalid_configuration_is_rejected_with_a_message(ledger: LedgerDir, text: str) -> None:
    ledger.configure(text)

    with pytest.raises(ConfigError):
        load_config(ledger.root)


@pytest.mark.parametrize(
    ("text", "start", "expected"),
    [
        ("3 months", date(2026, 11, 30), date(2027, 2, 28)),
        ("1 year", date(2028, 2, 29), date(2029, 2, 28)),
        ("10 days", date(2026, 12, 25), date(2027, 1, 4)),
        ("2 weeks", date(2026, 12, 8), date(2026, 12, 22)),
    ],
)
def test_durations_land_on_valid_dates(text: str, start: date, expected: date) -> None:
    assert Duration.parse(text).after(start) == expected


@pytest.mark.parametrize(("text", "flagged"), [("", True), ("long_statement = 500\n", False)])
def test_long_statement_limit_is_set_in_the_config(
    ledger: LedgerDir, text: str, flagged: bool
) -> None:
    ledger.configure(text)
    ledger.write("clm-aaaaa", web_claim(statement="x" * 400))

    assert (Code.LONG_STATEMENT in ledger.codes("clm-aaaaa")) is flagged


def test_ignore_example_does_not_silence_an_unused_item() -> None:
    # An unused claim or source is deleted, so the example must not teach silencing it.
    [example] = re.findall(r'^# code = "(.+)"$', config_template(), re.MULTILINE)

    assert example not in {Code.CLAIM_UNUSED, Code.SOURCE_UNUSED}
