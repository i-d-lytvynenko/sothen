"""Finding and hashing the part of a file a code entry names (q-f4zy3, q-zcjkm). sothen parses no
language: git's funcname rules find a function, and `git grep -W` gives the text that is hashed."""

import hashlib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from sothen.model import Claim, CodeBasis, CodePart

# Characters that cannot be part of a name, on each side, so `load` does not match
# `load_config`. Alternation would also match a name at the start of a line, but git's regex
# flavour for -L differs between platforms (clm-gqyvk).
_NOT_NAME = "[^A-Za-z0-9_]"
_BLAME_HEADER = re.compile(r"^[0-9a-f]{40,64} \d+ (\d+)")
_GREP_LINE = re.compile(r"^(\d+)([:=-])(.*)$")
_TIMEOUT = 5


@dataclass(frozen=True)
class PartResult:
    hash: str | None
    """Hash of the part's text, or None when the part is not in the file."""
    problem: str | None = None
    """Why the part was not found."""


def named_parts(claim: Claim) -> list[tuple[str, str, CodePart]]:
    """(code entry, path, part) for each code entry of the claim that names a part."""
    found: list[tuple[str, str, CodePart]] = []
    for entry in claim.basis:
        if isinstance(entry, CodeBasis) and (part := entry.part) is not None:
            found.append((entry.code, entry.path, part))
    return found


def _git(project: Path, args: list[str]) -> subprocess.CompletedProcess[str] | None:
    git = shutil.which("git")
    if git is None:
        return None
    try:
        return subprocess.run(
            [git, "--literal-pathspecs", "-C", str(project), *args],
            capture_output=True,
            text=True,
            timeout=_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


class CommitState(StrEnum):
    FOUND = "found"
    MISSING = "missing"
    """git has no such commit, or the short hash names several."""
    UNKNOWN = "unknown"
    """git cannot tell: no git, no repo, or a shallow clone that may lack the commit."""


@dataclass(frozen=True)
class CommitResult:
    state: CommitState
    problem: str | None = None


def find_commit(project: Path, commit: str) -> CommitResult:
    result = _git(project, ["rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"])
    if result is None:
        return CommitResult(CommitState.UNKNOWN)
    if result.returncode == 0:
        return CommitResult(CommitState.FOUND)
    # A shallow clone, as in CI with the default checkout, cannot tell a bad commit from one it
    # did not fetch (q-32vsf), and outside a repo there is nothing to look in.
    shallow = _git(project, ["rev-parse", "--is-shallow-repository"])
    if shallow is None or shallow.returncode != 0 or shallow.stdout.strip() != "false":
        return CommitResult(CommitState.UNKNOWN)
    named = _git(project, ["rev-parse", "--disambiguate=" + commit]) if len(commit) < 40 else None
    if named is not None and len(named.stdout.split()) > 1:
        return CommitResult(CommitState.MISSING, f"the hash {commit} names several objects")
    return CommitResult(CommitState.MISSING, f"git has no commit {commit}")


def _tree_path(path: str) -> str:
    relative = os.path.normpath(path).replace(os.sep, "/")
    return "" if relative == "." else relative


def path_at_commit(project: Path, commit: str, path: str, must_be_file: bool) -> str | None:
    """Why the path is wrong at a commit git has, or None when it is fine or git cannot tell."""
    relative = os.path.normpath(path)
    if os.path.isabs(relative) or relative.split(os.sep)[0] == "..":
        return f"is outside {project}"
    result = _git(project, ["cat-file", "-t", f"{commit}:{_tree_path(path)}"])
    if result is None:
        return None
    if result.returncode != 0:
        return f"does not exist at commit {commit}"
    if must_be_file and result.stdout.strip() != "blob":
        return f"is not a file at commit {commit}"
    return None


def find_part(
    project: Path, path: str, part: CodePart, commit: str | None = None
) -> PartResult | None:
    """None when git cannot tell: no git, no repo, no commit yet, or a file git does not track.
    Without a commit it reads the working tree, so an uncommitted rename is seen (clm-8cc48).
    With one, the caller has confirmed git has it."""
    relative = os.path.normpath(path)
    if os.path.isabs(relative) or relative.split(os.sep)[0] == "..":
        return None
    if commit is not None:
        if path_at_commit(project, commit, path, must_be_file=True) is not None:
            return None
    elif not (project / path).is_file():
        return None
    if part.text is not None:
        return _find_text(project, path, part.text, commit)
    return _find_function(project, path, part.names, commit)


def _find_text(project: Path, path: str, text: str, commit: str | None) -> PartResult | None:
    hunks = _grep_hunks(project, path, text, commit)
    if hunks is None:
        return None
    matches = [n for hunk in hunks for n, is_match, _ in hunk if is_match]
    if len(matches) != 1:
        where = "on no line" if not matches else f"on {len(matches)} lines"
        return PartResult(None, f"git grep finds the text {text!r} {where}")
    return _hash_hunk(hunks, matches[0])


def _find_function(
    project: Path, path: str, names: tuple[str, ...], commit: str | None
) -> PartResult | None:
    """Each name is searched from the end of the range of the name before it, so a method is
    found after its class (clm-sgigp)."""
    # Each keeps blame from reading history (clm-8cc48). `C..C` would read the working tree.
    revision = f"{commit}^!" if commit is not None else "HEAD.."
    previous: tuple[int, int] | None = None
    lines: dict[int, str] = {}
    for index, name in enumerate(names):
        ranges = ["-L", f"{previous[0]},{previous[1]}"] if previous is not None else []
        # HEAD.. keeps blame from reading history; the result is the same (clm-8cc48).
        result = _git(
            project,
            [
                "blame",
                "--porcelain",
                *ranges,
                "-L",
                f":{_NOT_NAME}{name}{_NOT_NAME}",
                revision,
                "--",
                path,
            ],
        )
        if result is None:
            return None
        if result.returncode != 0:
            if "no match" not in result.stderr:
                return None
            after = f" after {'.'.join(names[:index])}" if previous else ""
            return PartResult(None, f"git finds no function named {name}{after}")
        lines = _blame_lines(result.stdout)
        found = [n for n in lines if previous is None or n > previous[1]]
        if not found:
            return PartResult(None, f"git finds no function named {name}")
        previous = (min(found), max(found))
    assert previous is not None
    start = previous[0]
    hunks = _grep_hunks(project, path, lines[start], commit)
    if hunks is None:
        return None
    return _hash_hunk(hunks, start)


def _blame_lines(porcelain: str) -> dict[int, str]:
    """Line number in the working tree to its text."""
    lines: dict[int, str] = {}
    current: int | None = None
    for line in porcelain.splitlines():
        if line.startswith("\t"):
            if current is not None:
                lines[current] = line[1:]
            current = None
        elif header := _BLAME_HEADER.match(line):
            current = int(header.group(1))
    return lines


Hunk = list[tuple[int, bool, str]]


def _grep_hunks(project: Path, path: str, text: str, commit: str | None) -> list[Hunk] | None:
    """The hunks `git grep -W` prints for a fixed text: (line number, is a match, text)."""
    at = [commit] if commit is not None else []
    result = _git(
        project,
        ["grep", "-h", "-n", "-W", "--no-column", "--no-color", "-F", "-e", text, *at, "--", path],
    )
    if result is None or result.returncode not in (0, 1):
        return None
    hunks: list[Hunk] = [[]]
    for line in result.stdout.splitlines():
        if line == "--":
            hunks.append([])
        elif found := _GREP_LINE.match(line):
            hunks[-1].append((int(found.group(1)), found.group(2) == ":", found.group(3)))
    return [hunk for hunk in hunks if hunk]


def _hash_hunk(hunks: list[Hunk], line: int) -> PartResult | None:
    """Hashes the hunk that holds the line, which takes in the lines just above it, such as a
    skip marker (clm-87ne9)."""
    for hunk in hunks:
        if any(n == line for n, _, _ in hunk):
            text = "\n".join(content for _, _, content in hunk)
            return PartResult(hashlib.sha256(text.encode()).hexdigest()[:16])
    return None


def pinned_parts(claim: Claim) -> list[tuple[str, str, CodePart]]:
    """The named parts `clear` pins. A snapshot's parts are read at a fixed commit, so their text
    cannot change and needs no pin."""
    return named_parts(claim) if claim.snapshot_of is None else []


PartKey = tuple[str, str | None]
"""A code entry and the commit it is read at, or None for the working tree."""


def part_results(
    project: Path, claims: list[Claim], commits: dict[str, CommitResult] | None = None
) -> dict[PartKey, PartResult | None]:
    """The result for each named part of the claims. A snapshot's parts are looked for only at a
    commit git has, which `commits` says, or which is looked up when it is not given."""
    results: dict[PartKey, PartResult | None] = {}
    known = dict(commits or {})
    for claim in claims:
        commit = claim.snapshot_commit
        if claim.snapshot_of is not None and commit is None:
            continue
        if commit is not None:
            if commit not in known:
                known[commit] = find_commit(project, commit)
            if known[commit].state is not CommitState.FOUND:
                continue
        for code, path, part in named_parts(claim):
            if (code, commit) not in results:
                results[(code, commit)] = find_part(project, path, part, commit)
    return results
