from pathlib import Path

from sothen.github import annotation
from sothen.issues import Code, Issue


def test_annotation_escapes_what_github_would_read_as_syntax(tmp_path: Path) -> None:
    issue = Issue(Code.SCHEMA, None, "50% off,\nnext line", "fix: this")
    file = tmp_path / "a,b:c.yml"

    line = annotation(issue, file, tmp_path)

    assert (
        line == "::error file=a%2Cb%3Ac.yml,title=sothen schema::50%25 off,%0Anext line%0Afix: this"
    )


def test_annotation_without_a_file_names_no_file(tmp_path: Path) -> None:
    line = annotation(Issue(Code.UNREVIEWED, "clm-aaaaa", "never reviewed", None), None, tmp_path)

    assert line == "::notice title=sothen unreviewed::clm-aaaaa: never reviewed"
