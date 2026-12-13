import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from sothen.config import load_config
from sothen.graph import Snapshot
from sothen.issues import Code
from sothen.model import DIRECTORY, item_type_of
from sothen.rules import Assessment, assess
from sothen.store import load

TODAY = date(2026, 12, 8)
REVIEWER = "Test Reviewer"


def git_repo(path: Path) -> None:
    """Make `path` a git repo whose own config names REVIEWER."""
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", REVIEWER], check=True)


def web_claim(
    statement: str = "Broker X charges nothing for outbound transfers.",
    source_type: str = "official",
    recheck_by: str | None = "2027-06-01",
    **extra: Any,
) -> dict[str, Any]:
    claim: dict[str, Any] = {
        "title": "A claim",
        "statement": statement,
        "status": "active",
        "basis": [
            {
                "url": "https://example.org/prices.pdf",
                "publisher": "Broker X",
                "source_type": source_type,
                "quote": "Outbound transfer free",
                "accessed": "2026-11-29",
            }
        ],
    }
    if recheck_by is not None:
        claim["recheck_by"] = recheck_by
    claim.update(extra)
    return claim


def inferred_claim(
    *inputs: str, statement: str = "A conclusion from other claims.", **extra: Any
) -> dict[str, Any]:
    return {
        "title": "A finding",
        "statement": statement,
        "basis": [{"claim": i} for i in inputs],
        **extra,
    }


def choose_question(evidence: list[dict[str, Any]] | None = None, **extra: Any) -> dict[str, Any]:
    question: dict[str, Any] = {
        "title": "Broker",
        "question": "Which broker should hold the ETFs?",
        "mode": "choose",
        "options": [{"id": "alpha"}, {"id": "beta"}],
        "criteria": [{"id": "eligible", "kind": "must"}, {"id": "cost", "kind": "consider"}],
        "evidence": evidence or [],
    }
    question.update(extra)
    return question


@dataclass
class LedgerDir:
    root: Path

    def write(self, item_id: str, content: dict[str, Any] | str) -> Path:
        item_type = item_type_of(item_id)
        assert item_type is not None, item_id
        path = self.root / DIRECTORY[item_type] / f"{item_id}.yml"
        text = content if isinstance(content, str) else yaml.safe_dump(content, sort_keys=False)
        path.write_text(text, encoding="utf-8")
        return path

    def configure(self, text: str) -> None:
        (self.root / "sothen.toml").write_text(text, encoding="utf-8")

    def snapshot(self) -> Snapshot:
        return Snapshot.from_loaded(load(self.root))

    def assess(self, today: date = TODAY) -> Assessment:
        return assess(self.snapshot(), load_config(self.root), today)

    def codes(self, item_id: str | None = None, today: date = TODAY) -> set[Code]:
        issues = self.assess(today).report.issues
        return {i.code for i in issues if item_id is None or i.item == item_id}

    def files(self) -> dict[str, bytes]:
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file()
        }
