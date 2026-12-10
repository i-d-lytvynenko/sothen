from pathlib import Path

import pytest

from claim_ledger.config import Profile, config_template
from claim_ledger.store import init_ledger
from tests.helpers import LedgerDir


@pytest.fixture
def ledger(tmp_path: Path) -> LedgerDir:
    return LedgerDir(init_ledger(tmp_path / "ledger", config_template(Profile.WEB)))
