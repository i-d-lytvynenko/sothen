from pathlib import Path

import pytest

from sothen.config import Profile, config_template
from sothen.store import init_ledger
from tests.helpers import LedgerDir


@pytest.fixture
def ledger(tmp_path: Path) -> LedgerDir:
    return LedgerDir(init_ledger(tmp_path / "sothen", config_template(Profile.WEB)))
