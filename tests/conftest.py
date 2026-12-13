import os
from pathlib import Path

import pytest

from sothen.config import Profile, config_template
from sothen.store import init_ledger
from tests.helpers import LedgerDir

# Typer forces a colour terminal when GITHUB_ACTIONS or FORCE_COLOR is set, and the escape
# codes break the help text tests. It reads this when it first formats help, after this runs.
os.environ["_TYPER_FORCE_DISABLE_TERMINAL"] = "1"


@pytest.fixture
def ledger(tmp_path: Path) -> LedgerDir:
    return LedgerDir(init_ledger(tmp_path / "sothen", config_template(Profile.WEB)))
