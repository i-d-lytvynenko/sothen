"""Issues as GitHub Actions workflow commands, which show as annotations on a pull request."""

from pathlib import Path

from sothen.issues import Issue, Severity

_COMMAND = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.INFO: "notice"}


def _escape_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")


def annotation(issue: Issue, file: Path | None, workspace: Path) -> str:
    """One workflow command. GitHub reads `file` relative to the repository root, which is
    `workspace` on a runner."""
    properties = [f"title={_escape_property(f'sothen {issue.code.value}')}"]
    if file is not None:
        try:
            shown = file.resolve().relative_to(workspace.resolve())
        except ValueError:
            shown = file.resolve()
        properties.insert(0, f"file={_escape_property(shown.as_posix())}")
    message = f"{issue.item}: {issue.message}" if issue.item else issue.message
    if issue.hint:
        message += f"\n{issue.hint}"
    return f"::{_COMMAND[issue.severity]} {','.join(properties)}::{_escape_data(message)}"
