import http.client
import re
import threading
from collections.abc import Iterator

import pytest

from sothen import view
from sothen.view import make_server
from tests.helpers import REVIEWER, LedgerDir, choose_question, git_repo, inferred_claim, web_claim


@pytest.fixture
def server(ledger: LedgerDir) -> Iterator[tuple[int, str, LedgerDir]]:
    claim = web_claim(statement="Fee is <script>alert(1)</script> zero.")
    claim["basis"].append(
        {
            "url": "javascript:alert(1)",
            "publisher": "p",
            "source_type": "secondary",
            "quote": "q",
            "accessed": "2026-12-01",
        }
    )
    ledger.write("clm-aaaaa", claim)
    ledger.write(
        "q-qqqqq",
        choose_question(
            [{"claim": "clm-aaaaa", "option": "alpha", "criterion": "cost", "effect": "supports"}]
        ),
    )
    httpd = make_server(ledger.root, 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.site.port, httpd.site.token, ledger
    httpd.shutdown()
    httpd.server_close()


def request(
    port: int, method: str, path: str, headers: dict[str, str] | None = None
) -> tuple[int, str]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request(method, path, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
    response = connection.getresponse()
    return response.status, response.read().decode()


def test_pages_render_and_escape_ledger_text(server: tuple[int, str, LedgerDir]) -> None:
    port, _, _ = server

    index = request(port, "GET", "/")
    question = request(port, "GET", "/item/q-qqqqq")
    status, claim = request(port, "GET", "/item/clm-aaaaa")

    assert index[0] == 200 and "Which broker should hold the ETFs?" in index[1]
    assert question[0] == 200 and "clm-aaaaa" in question[1]
    assert status == 200
    assert "<script>alert(1)</script>" not in claim and "&lt;script&gt;" in claim
    assert 'href="javascript:' not in claim


def test_pages_declare_their_own_dark_theme_and_tag_effects(
    server: tuple[int, str, LedgerDir],
) -> None:
    port, _, _ = server

    _, question = request(port, "GET", "/item/q-qqqqq")

    assert '<meta name="color-scheme" content="light dark">' in question
    assert '<meta name="darkreader-lock">' in question
    assert '<span class="mark supports" title="supports">+</span>' in question


def test_unknown_page_is_404(server: tuple[int, str, LedgerDir]) -> None:
    port, _, _ = server

    assert request(port, "GET", "/item/clm-zzzzz")[0] == 404


def test_version_changes_when_a_file_changes(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    _, before = request(port, "GET", "/__version")

    ledger.write("clm-bbbbb", web_claim())

    assert request(port, "GET", "/__version")[1] != before
    assert "clm-bbbbb" in request(port, "GET", "/")[1]


def test_review_needs_token_and_same_origin(server: tuple[int, str, LedgerDir]) -> None:
    port, token, ledger = server
    origin = f"http://127.0.0.1:{port}"
    state = ledger.root / "state" / "clm-aaaaa.yml"

    assert request(port, "POST", "/review/clm-aaaaa", {"Origin": origin})[0] == 403
    assert (
        request(
            port,
            "POST",
            "/review/clm-aaaaa",
            {"Origin": "http://evil.example", "X-Ledger-Token": token},
        )[0]
        == 403
    )
    assert request(port, "POST", "/review/clm-aaaaa", {"X-Ledger-Token": token})[0] == 403
    assert not state.exists()

    assert (
        request(port, "POST", "/review/clm-aaaaa", {"Origin": origin, "X-Ledger-Token": token})[0]
        == 204
    )
    assert ledger.assess().is_reviewed("clm-aaaaa")
    assert "reviewed" in request(port, "GET", "/item/clm-aaaaa")[1]


def test_review_button_records_the_git_user(server: tuple[int, str, LedgerDir]) -> None:
    port, token, ledger = server
    git_repo(ledger.root.parent)
    headers = {"Origin": f"http://127.0.0.1:{port}", "X-Ledger-Token": token}

    request(port, "POST", "/review/clm-aaaaa", headers)

    assert f"by {REVIEWER}" in request(port, "GET", "/item/clm-aaaaa")[1]


def section(page: str, heading: str) -> str:
    return page.split(heading)[1].split("<h2>")[0]


def test_index_lists_unreviewed_items_with_their_text(server: tuple[int, str, LedgerDir]) -> None:
    port, token, _ = server
    headers = {"Origin": f"http://127.0.0.1:{port}", "X-Ledger-Token": token}
    request(port, "POST", "/review/q-qqqqq", headers)

    _, index = request(port, "GET", "/")

    unreviewed = section(index, "<h2>Not reviewed (1)</h2>")
    assert "/item/clm-aaaaa" in unreviewed and "Fee is &lt;script&gt;" in unreviewed
    assert "/item/q-qqqqq" not in unreviewed


def test_item_page_links_the_next_unreviewed_item(server: tuple[int, str, LedgerDir]) -> None:
    port, token, ledger = server
    ledger.write("clm-bbbbb", inferred_claim("clm-aaaaa", conclusion=True))
    headers = {"Origin": f"http://127.0.0.1:{port}", "X-Ledger-Token": token}

    _, first = request(port, "GET", "/item/q-qqqqq")
    request(port, "POST", "/review/clm-aaaaa", headers)
    _, after_review = request(port, "GET", "/item/clm-aaaaa")
    request(port, "POST", "/review/clm-bbbbb", headers)
    request(port, "POST", "/review/q-qqqqq", headers)
    _, done = request(port, "GET", "/item/q-qqqqq")

    assert re.search(
        r"next not reviewed \(2 left\):</span> <a class=\"id\" href=\"/item/clm-aaaaa\"", first
    )
    assert re.search(
        r"next not reviewed \(2 left\):</span> <a class=\"id\" href=\"/item/clm-bbbbb\"",
        after_review,
    )
    assert "next not reviewed" not in done


def test_foreign_host_header_is_refused(server: tuple[int, str, LedgerDir]) -> None:
    port, _, _ = server

    status, _ = request(port, "GET", "/", {"Host": "attacker.example"})

    assert status == 403


def test_broken_config_keeps_serving_the_last_good_state(
    server: tuple[int, str, LedgerDir],
) -> None:
    port, _, ledger = server
    request(port, "GET", "/")

    ledger.configure("long_statement = \n")
    status, body = request(port, "GET", "/")

    assert status == 200 and "Reload failed" in body


def test_verify_next_says_when_it_is_cut_short(
    server: tuple[int, str, LedgerDir], monkeypatch: pytest.MonkeyPatch
) -> None:
    port, _, ledger = server
    monkeypatch.setattr(view, "VERIFY_SHOWN", 1)
    ledger.write("clm-bbbbb", web_claim(source_type="secondary"))
    ledger.write("clm-ccccc", web_claim(source_type="secondary"))

    _, index = request(port, "GET", "/")

    assert "showing 1 of 2, most depended-on first" in index


def test_claim_page_shows_personal_basis_entries(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    ledger.write(
        "clm-bbbbb",
        {
            "title": "Passport",
            "statement": "I hold a valid passport.",
            "basis": [
                {"said": "stated in chat", "said_on": "2026-12-01"},
                {"test": "opened the passport and read the expiry date", "done_on": "2026-12-02"},
            ],
        },
    )

    status, page = request(port, "GET", "/item/clm-bbbbb")

    assert status == 200
    assert "stated in chat" in page and "opened the passport and read the expiry date" in page


def test_ids_in_text_link_to_existing_items(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    ledger.write(
        "q-bbbbb",
        choose_question(
            scope="Fees from clm-aaaaa; clm-zzzzz is gone; <b>clm-aaaaa</b>",
            open_checks=[{"text": "Recheck clm-aaaaa."}],
        ),
    )

    _, page = request(port, "GET", "/item/q-bbbbb")

    assert page.count('<a class="id" href="/item/clm-aaaaa">clm-aaaaa</a>') == 3
    assert "clm-zzzzz is gone" in page and 'href="/item/clm-zzzzz"' not in page
    assert "&lt;b&gt;" in page


def test_evidence_naming_several_options_shows_in_each_column(
    server: tuple[int, str, LedgerDir],
) -> None:
    port, _, ledger = server
    evidence = {
        "claim": "clm-aaaaa",
        "option": ["alpha", "beta"],
        "criterion": "cost",
        "effect": "supports",
        "note": "Same for both",
    }
    ledger.write("q-bbbbb", choose_question([evidence]))

    _, page = request(port, "GET", "/item/q-bbbbb")

    assert page.count("Same for both") == 2


def test_choose_page_shows_what_each_option_means(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    options = [{"id": "alpha", "text": "Alpha <b>Bank</b>, see clm-aaaaa"}, {"id": "beta"}]
    ledger.write("q-bbbbb", choose_question(options=options, state="decided", chosen="alpha"))

    _, page = request(port, "GET", "/item/q-bbbbb")

    assert "Alpha &lt;b&gt;Bank&lt;/b&gt;" in page
    assert '<a class="id" href="/item/clm-aaaaa">' in page


def test_index_lists_conclusions(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    ledger.write("clm-bbbbb", inferred_claim("clm-aaaaa", conclusion=True))

    _, index = request(port, "GET", "/")

    assert (
        "<h2>Conclusions</h2>" in index
        and "/item/clm-bbbbb" in index.split("<h2>Conclusions</h2>")[1].split("<h2>")[0]
    )


def test_claim_page_shows_reproduce_and_code_entries(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    ledger.write(
        "clm-bbbbb",
        {
            "title": "F1",
            "statement": "F1 is 0.6.",
            "basis": [{"run": "r1"}, {"code": "src/train.py", "note": "the facet loop"}],
            "reproduce": "run.sh",
        },
    )

    _, page = request(port, "GET", "/item/clm-bbbbb")

    assert "run.sh" in page and "src/train.py" in page and "the facet loop" in page


def test_claim_page_nests_what_rests_on_its_citers(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    ledger.write("clm-bbbbb", inferred_claim("clm-aaaaa"))
    ledger.write("clm-ccccc", inferred_claim("clm-bbbbb", conclusion=True))

    _, page = request(port, "GET", "/item/clm-aaaaa")
    cited_by = page.split("<h2>Cited by</h2>")[1]

    assert re.search(r"clm-bbbbb.*?<ul><li>.*?clm-ccccc", cited_by, re.DOTALL)


def test_decided_explain_page_has_no_chosen_line(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    hypotheses = [
        {"id": "leak", "text": "The split leaks.", "prior": "60%", "outcome": "true"},
        {"id": "drift", "text": "The data drifted.", "prior": "40%", "outcome": "false"},
    ]
    ledger.write(
        "q-bbbbb",
        choose_question(
            mode="explain",
            options=hypotheses,
            criteria=[],
            state="decided",
            decided_on="2026-12-01",
        ),
    )

    _, page = request(port, "GET", "/item/q-bbbbb")

    assert "Chosen" not in page
    assert "<p>decided 2026-12-01</p>" in page


def test_decided_choose_page_shows_the_choice_with_its_details(
    server: tuple[int, str, LedgerDir],
) -> None:
    port, _, ledger = server
    ledger.write(
        "q-bbbbb",
        choose_question(
            state="decided", chosen="alpha", probability="<80%", decided_on="2026-12-01"
        ),
    )

    _, page = request(port, "GET", "/item/q-bbbbb")

    assert (
        "<p>Chosen: <strong>alpha</strong> · probability &lt;80% · decided 2026-12-01</p>" in page
    )


def test_counts_of_one_use_singular_nouns(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    ledger.write("clm-aaaaa", web_claim(status="refuted"))

    _, index = request(port, "GET", "/")

    assert ">1 error</span>" in index
    assert "1 question, 1 claim, 0 sources" in index


def test_question_page_shows_issues_before_the_options(
    server: tuple[int, str, LedgerDir],
) -> None:
    port, _, ledger = server
    ledger.write("clm-aaaaa", web_claim(status="refuted"))

    _, page = request(port, "GET", "/item/q-qqqqq")

    before_options = page.split("<h2>Options</h2>")[0]
    assert "clm-aaaaa is refuted" in before_options
    assert page.count("<h2>Issues</h2>") == 1


def test_explain_page_marks_each_outcome_beside_its_hypothesis(
    server: tuple[int, str, LedgerDir],
) -> None:
    port, _, ledger = server
    outcomes = {"leak": "true", "drift": "false", "bug": "unresolved", "noise": "open"}
    hypotheses = [
        {"id": name, "text": f"Cause {name}.", "prior": "25%", "outcome": outcome}
        for name, outcome in outcomes.items()
    ]
    ledger.write("q-bbbbb", choose_question(mode="explain", options=hypotheses, criteria=[]))

    _, page = request(port, "GET", "/item/q-bbbbb")
    rows = {
        name: next(r for r in page.split("<tr") if f"<strong>{name}</strong>" in r)
        for name in outcomes
    }

    assert [name for name, row in rows.items() if "★" in row] == ["leak"]
    assert [name for name, row in rows.items() if 'class="struck"' in row] == ["drift"]
    assert [name for name, row in rows.items() if "unresolved" in row] == ["bug"]


def test_a_disputed_claim_is_marked_on_the_pages_that_list_it(
    server: tuple[int, str, LedgerDir],
) -> None:
    port, _, ledger = server
    ledger.write("clm-bbbbb", web_claim("Broker X charges 5 EUR per transfer."))
    ledger.write(
        "q-ddddd",
        {
            "title": "Conflict",
            "question": "Which holds?",
            "mode": "explain",
            "disputes": ["clm-aaaaa", "clm-bbbbb"],
            "options": [{"id": "h", "text": "One is wrong."}],
        },
    )

    _, claim = request(port, "GET", "/item/clm-aaaaa")
    _, question = request(port, "GET", "/item/q-qqqqq")

    assert "Disputed in" in claim and "q-ddddd" in claim
    assert ">disputed</span>" in question


def test_item_pages_offer_their_id_to_copy(server: tuple[int, str, LedgerDir]) -> None:
    port, _, _ = server

    pages = [request(port, "GET", f"/item/{i}")[1] for i in ("q-qqqqq", "clm-aaaaa")]

    assert 'data-copy="q-qqqqq"' in pages[0]
    assert 'data-copy="clm-aaaaa"' in pages[1]


def test_a_snapshot_is_marked_on_its_page_and_where_it_is_linked(
    server: tuple[int, str, LedgerDir],
) -> None:
    port, _, ledger = server
    ledger.write("clm-bbbbb", {"title": "Old size", "statement": "s", "snapshot_of": "abcdef1234"})
    ledger.write("clm-ccccc", inferred_claim("clm-bbbbb"))

    _, page = request(port, "GET", "/item/clm-bbbbb")
    _, citer = request(port, "GET", "/item/clm-ccccc")

    assert "snapshot of commit" in page and "abcdef1234" in page
    assert "at abcdef1" in citer


def test_a_snapshot_of_a_date_is_marked_with_its_date(server: tuple[int, str, LedgerDir]) -> None:
    port, _, ledger = server
    ledger.write("clm-bbbbb", {"title": "Old poll", "statement": "s", "snapshot_of": "2026-11-05"})
    ledger.write("clm-ccccc", inferred_claim("clm-bbbbb"))

    _, page = request(port, "GET", "/item/clm-bbbbb")
    _, citer = request(port, "GET", "/item/clm-ccccc")

    assert "snapshot of 2026-11-05" in page and "snapshot of commit" not in page
    assert "at 2026-11-05" in citer
