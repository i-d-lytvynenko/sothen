import re
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel
from typer.testing import CliRunner

from sothen.cli import app
from sothen.issues import Code
from sothen.model import DIRECTORY, MODEL_OF, ItemType
from sothen.reference import documented_models, json_models

runner = CliRunner()
README = Path(__file__).parent.parent / "README.md"


@pytest.mark.parametrize("model", documented_models() + json_models(), ids=lambda m: m.__name__)
def test_every_field_says_what_it_holds(model: type[BaseModel]) -> None:
    undocumented = [
        name for name, info in model.model_fields.items() if not (info.description or "").strip()
    ]

    assert undocumented == []
    assert (model.__doc__ or "").strip()


def test_new_help_lists_every_field() -> None:
    output = "".join(
        runner.invoke(app, ["new", item_type.value, "--help"], terminal_width=200).output
        for item_type in ItemType
    )

    missing = [
        name for model in documented_models() for name in model.model_fields if name not in output
    ]
    assert missing == []


def test_check_help_lists_every_issue_code() -> None:
    output = runner.invoke(app, ["check", "--help"], terminal_width=200).output

    assert [code.value for code in Code if code.value not in output] == []


def test_readme_examples_are_valid_items() -> None:
    blocks = re.findall(
        r"```yaml\n# sothen/(\w+)/[\w-]+\.yml\n(.*?)```", README.read_text(), re.DOTALL
    )
    folder_type = {folder: item_type for item_type, folder in DIRECTORY.items()}

    assert blocks
    for folder, body in blocks:
        MODEL_OF[folder_type[folder]].model_validate(yaml.safe_load(body))


def test_new_help_lists_only_its_own_type() -> None:
    output = runner.invoke(app, ["new", "source", "--help"], terminal_width=200).output

    assert "sha256" in output
    assert "superseded_by" not in output


def test_new_help_lists_required_fields_first() -> None:
    output = runner.invoke(app, ["new", "question", "--help"], terminal_width=200).output
    evidence = output[output.index("each of evidence") : output.index("each of open_checks")]

    assert evidence.index("effect required") < evidence.index("option ")


def test_new_help_points_back_to_a_repeated_field() -> None:
    output = runner.invoke(app, ["new", "claim", "--help"], terminal_width=200).output
    source_entry = output[output.index("source entry") : output.index("said entry")]

    assert re.search(r"quote +As in the url entry\.", source_entry)
