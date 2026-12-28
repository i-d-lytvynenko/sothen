"""Live viewer (q-rkmdr): renders on request from a cached assessment that is rebuilt when any
ledger file changes. Binds 127.0.0.1; `POST /review/<id>` needs the per-server token and a
matching Origin."""

import hashlib
import hmac
import secrets
import shutil
import subprocess
import threading
import webbrowser
from dataclasses import dataclass, field
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import unquote

from jinja2 import Environment, PackageLoader, select_autoescape
from markupsafe import Markup, escape

from sothen import actions
from sothen.analysis import option_support, ruled_out, verify_next
from sothen.config import Config, ConfigError, load_config
from sothen.graph import Snapshot
from sothen.issues import Code, Severity
from sothen.model import (
    ID_IN_TEXT,
    Claim,
    ClaimBasis,
    Effect,
    ItemType,
    Mode,
    Question,
    Source,
    item_type_of,
)
from sothen.rules import Assessment, assess
from sothen.store import load, version

PORT_BASE = 8100
PORT_SPAN = 800
PORT_TRIES = 50

VERIFY_SHOWN = 25
_EFFECT_MARK = {Effect.SUPPORTS: "+", Effect.AGAINST: "−", Effect.RULES_OUT: "✗"}


def derived_port(root: Path) -> int:
    """Stable per ledger path, so bookmarks survive restarts."""
    digest = hashlib.sha256(str(root.resolve()).encode()).hexdigest()
    return PORT_BASE + int(digest[:8], 16) % PORT_SPAN


def _safe_url(url: str) -> str:
    """The URL if it is http(s), else "": autoescaping does not stop `javascript:` links."""
    stripped = url.strip()
    return stripped if stripped.startswith(("https://", "http://")) else ""


def _git_committers(root: Path) -> dict[str, str]:
    """Item ID -> author of the last commit touching its state file."""
    git = shutil.which("git")
    if git is None:
        return {}
    try:
        result = subprocess.run(
            [
                git,
                "-C",
                str(root),
                "log",
                "--format=%x00%an",
                "--name-only",
                "--relative",
                "--",
                "state/",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if result.returncode != 0:
        return {}
    committers: dict[str, str] = {}
    author = ""
    for line in result.stdout.splitlines():
        if line.startswith("\0"):
            author = line[1:]
        elif line.strip():
            committers.setdefault(Path(line.strip()).stem, author)
    return committers


_REVIEW_ORDER = (ItemType.QUESTION, ItemType.CLAIM, ItemType.SOURCE)


@dataclass
class Page:
    """What templates call to describe any item."""

    assessment: Assessment
    committers: dict[str, str]

    @property
    def snapshot(self) -> Snapshot:
        return self.assessment.snapshot

    def title(self, item_id: str) -> str:
        item = self.snapshot.items.get(item_id)
        return item.title if item is not None else "(missing)"

    def exists(self, item_id: str) -> bool:
        return item_id in self.snapshot.items

    def basis(self, item_id: str) -> str:
        derived = self.assessment.bases.get(item_id)
        if derived is None:
            return ""
        if derived.kind is not derived.effective:
            return f"{derived.kind.value}→{derived.effective.value}"
        return derived.kind.value

    def is_weak(self, item_id: str) -> bool:
        derived = self.assessment.bases.get(item_id)
        return derived is not None and derived.effective in self.assessment.config.weak

    def status(self, item_id: str) -> str:
        claim = self.snapshot.claim(item_id)
        return claim.status.value if claim is not None else ""

    def snapshot_label(self, item_id: str) -> str:
        claim = self.snapshot.claim(item_id)
        return claim.snapshot_label if claim is not None else ""

    def snapshot_title(self, item_id: str) -> str:
        claim = self.snapshot.claim(item_id)
        if claim is None or claim.snapshot_of is None:
            return ""
        if claim.snapshot_commit is not None:
            return f"read at commit {claim.snapshot_commit}"
        return f"a snapshot of {claim.snapshot_label}"

    def disputed_in(self, item_id: str) -> list[str]:
        return self.assessment.disputed_in(item_id)

    def flags(self, item_id: str) -> list[str]:
        """Dependency statuses that need attention, deduplicated."""
        found = [
            r.status.value for r in self.assessment.deps.get(item_id, []) if r.status.value != "ok"
        ]
        return list(dict.fromkeys(found))

    def affected_by(self, item_id: str) -> list[str]:
        return sorted(self.assessment.affected.get(item_id, ()))

    def reviewed(self, item_id: str) -> str | None:
        if not self.assessment.is_reviewed(item_id):
            return None
        state = self.snapshot.states[item_id]
        assert state.reviewed is not None
        # Stamps written before `by` existed fall back to the last committer of the state file.
        who = state.reviewed.by or self.committers.get(item_id)
        return f"reviewed {state.reviewed.date}" + (f" by {who}" if who else "")

    def review_queue(self) -> list[str]:
        """Items no one has reviewed as they are now, in the index's order: questions, claims,
        sources."""
        return [
            item_id
            for item_type in _REVIEW_ORDER
            for item_id, item in sorted(self.snapshot.items.items())
            if item.type is item_type and not self.assessment.is_reviewed(item_id)
        ]

    def next_to_review(self, item_id: str) -> str | None:
        """The first unreviewed item after this one in the queue's order, wrapping around, so
        that marking an item reviewed and following the link walks the whole queue."""
        queue = [i for i in self.review_queue() if i != item_id]
        if not queue:
            return None

        def key(i: str) -> tuple[int, str]:
            return _REVIEW_ORDER.index(self.snapshot.items[i].type), i

        return next((i for i in queue if key(i) > key(item_id)), queue[0])

    def text(self, item_id: str) -> str:
        """The sentence a reader judges the item by: a claim's statement or a question."""
        match self.snapshot.items[item_id].data:
            case Claim() as claim:
                return claim.statement
            case Question() as question:
                return question.question
            case Source():
                return ""

    def issues(self, item_id: str) -> list[tuple[str, str, str]]:
        return [
            (i.severity.value, i.code.value, i.message)
            for i in self.assessment.report.for_item(item_id)
            if i.severity is not Severity.INFO
        ]

    def mark(self, effect: Effect) -> str:
        return _EFFECT_MARK[effect]

    def prose(self, text: str | None) -> Markup:
        """Escaped text with the IDs of existing items turned into links."""
        return Markup(
            ID_IN_TEXT.sub(
                lambda m: (
                    f'<a class="id" href="/item/{m[0]}">{m[0]}</a>' if self.exists(m[0]) else m[0]
                ),
                str(escape(text or "")),
            )
        )

    def basis_children(self, item_id: str) -> list[str]:
        claim = self.snapshot.claim(item_id)
        if claim is None:
            return []
        return [e.claim for e in claim.basis if isinstance(e, ClaimBasis)]


def _environment() -> Environment:
    environment = Environment(
        loader=PackageLoader("sothen", "templates"),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.filters["safe_url"] = _safe_url
    return environment


@dataclass
class Site:
    root: Path
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    port: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _key: tuple[str, date] | None = None
    _assessment: Assessment | None = None
    _committers: dict[str, str] | None = None
    _error: str | None = None
    _environment: Environment = field(default_factory=_environment)

    def current(self) -> tuple[Assessment | None, str, str | None]:
        """The assessment for the files as they are now, the version, and a config error if
        the last reload failed (the last good assessment is kept)."""
        key = (version(self.root), date.today())
        with self._lock:
            if key != self._key:
                try:
                    config = load_config(self.root)
                    self._assessment = assess(Snapshot.from_loaded(load(self.root)), config, key[1])
                    self._error = None
                except ConfigError as error:
                    self._error = str(error)
                self._key = key
                self._committers = None
            return self._assessment, key[0], self._error

    def committers(self) -> dict[str, str]:
        with self._lock:
            if self._committers is None:
                self._committers = _git_committers(self.root)
            return self._committers

    def _render(
        self,
        template: str,
        assessment: Assessment | None,
        current: str,
        error: str | None,
        **context: object,
    ) -> str:
        page = Page(assessment, self.committers()) if assessment is not None else None
        counts = (
            {s.value: assessment.report.count(s) for s in Severity}
            if assessment is not None
            else {}
        )
        return self._environment.get_template(template).render(
            page=page,
            version=current,
            token=self.token,
            error=error,
            counts=counts,
            ledger=self.root.resolve().parent.name,
            **context,
        )

    def get(self, path: str) -> tuple[HTTPStatus, str, str]:
        assessment, current, error = self.current()
        if path == "/__version":
            return HTTPStatus.OK, "text/plain; charset=utf-8", current
        if assessment is None:
            return (
                HTTPStatus.SERVICE_UNAVAILABLE,
                "text/html; charset=utf-8",
                self._render(
                    "error.html", None, current, error, message="the ledger could not be loaded"
                ),
            )
        if path == "/":
            return (
                HTTPStatus.OK,
                "text/html; charset=utf-8",
                self._index(assessment, current, error),
            )
        if path.startswith("/item/"):
            item_id = unquote(path.removeprefix("/item/"))
            if item_id in assessment.snapshot.items:
                return (
                    HTTPStatus.OK,
                    "text/html; charset=utf-8",
                    self._item(assessment, current, error, item_id),
                )
        return (
            HTTPStatus.NOT_FOUND,
            "text/html; charset=utf-8",
            self._render("error.html", assessment, current, error, message=f"not found: {path}"),
        )

    def _index(self, assessment: Assessment, current: str, error: str | None) -> str:
        snapshot = assessment.snapshot
        questions = [
            (item_id, item.data)
            for item_id, item in sorted(snapshot.items.items())
            if isinstance(item.data, Question)
        ]
        by_type = {
            t: sorted(i for i, item in snapshot.items.items() if item.type is t) for t in ItemType
        }
        conclusions = [
            i
            for i in by_type[ItemType.CLAIM]
            if isinstance(c := snapshot.items[i].data, Claim) and c.conclusion
        ]
        unused = [
            i.item for i in assessment.report.issues if i.code is Code.CLAIM_UNUSED and i.item
        ]
        candidates = verify_next(
            snapshot, assessment.config, assessment.bases, assessment.deps, assessment.today
        )
        problems = [i for i in assessment.report.issues if i.severity is not Severity.INFO]
        return self._render(
            "index.html",
            assessment,
            current,
            error,
            questions=questions,
            claims=by_type[ItemType.CLAIM],
            sources=by_type[ItemType.SOURCE],
            conclusions=conclusions,
            unused=unused,
            verify=candidates[:VERIFY_SHOWN],
            verify_total=len(candidates),
            problems=problems,
        )

    def _item(self, assessment: Assessment, current: str, error: str | None, item_id: str) -> str:
        snapshot = assessment.snapshot
        item = snapshot.items[item_id]
        common = {"item_id": item_id, "item": item, "cited_by": snapshot.downstream_tree(item_id)}
        match item.data:
            case Question() as question:
                support = {
                    s.option: s
                    for s in option_support(snapshot, assessment.config, assessment.bases, question)
                }
                eliminated = ruled_out(snapshot, assessment.config, assessment.bases, question)
                template = "choose.html" if question.mode is Mode.CHOOSE else "explain.html"
                return self._render(
                    template,
                    assessment,
                    current,
                    error,
                    q=question,
                    support=support,
                    eliminated=eliminated,
                    has_general=any(not e.option_ids for e in question.evidence),
                    **common,
                )
            case Claim() as claim:
                return self._render(
                    "claim.html",
                    assessment,
                    current,
                    error,
                    claim=claim,
                    deps=assessment.deps.get(item_id, []),
                    **common,
                )
            case Source() as source:
                return self._render(
                    "source.html", assessment, current, error, source=source, **common
                )

    def allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def review(self, item_id: str, token: str | None, origin: str | None) -> HTTPStatus:
        if token is None or not hmac.compare_digest(token, self.token):
            return HTTPStatus.FORBIDDEN
        if origin is None or origin.removeprefix("http://") not in self.allowed_hosts():
            return HTTPStatus.FORBIDDEN
        if item_type_of(item_id) is None:
            return HTTPStatus.NOT_FOUND
        assessment, _, _ = self.current()
        if assessment is None:
            return HTTPStatus.SERVICE_UNAVAILABLE
        try:
            actions.review(
                assessment.snapshot,
                self.root,
                [item_id],
                date.today(),
                actions.reviewer(self.root),
            )
        except actions.UnknownItemError:
            return HTTPStatus.NOT_FOUND
        return HTTPStatus.NO_CONTENT


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root: Path, port: int) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.site = Site(root, port=self.server_address[1])


class _Handler(BaseHTTPRequestHandler):
    def _site(self) -> Site:
        return cast(_Server, self.server).site

    def _host_ok(self) -> bool:
        # Blocks DNS-rebinding pages from reading the ledger.
        return self.headers.get("Host", "") in self._site().allowed_hosts()

    def _send(self, status: HTTPStatus, content_type: str, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if not self._host_ok():
            self._send(HTTPStatus.FORBIDDEN, "text/plain", "forbidden host")
            return
        self._send(*self._site().get(self.path.split("?", 1)[0]))

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if not self._host_ok() or not path.startswith("/review/"):
            self._send(HTTPStatus.FORBIDDEN, "text/plain", "forbidden")
            return
        status = self._site().review(
            unquote(path.removeprefix("/review/")),
            self.headers.get("X-Ledger-Token"),
            self.headers.get("Origin"),
        )
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass


def make_server(root: Path, port: int) -> _Server:
    return _Server(root, port)


def _bind(root: Path, port: int | None) -> _Server:
    if port is not None:
        return make_server(root, port)
    start = derived_port(root)
    for candidate in range(start, start + PORT_TRIES):
        try:
            return make_server(root, candidate)
        except OSError:
            continue
    raise OSError(f"no free port in {start}-{start + PORT_TRIES - 1}")


def serve(config: Config, port: int | None, open_browser: bool) -> None:
    server = _bind(config.root, port)
    url = f"http://127.0.0.1:{server.site.port}/"
    print(f"serving {config.root} at {url}  (Ctrl-C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
