"""The door: what was not rehearsed as harmless, or is not approved at this moment, does not reach the application."""
from __future__ import annotations

import http.client
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from solaceo_autonomous.page_guard import (
    CHANGED,
    REFUSED,
    Ask,
    Guard,
    Seen,
    adding,
    harmless,
    load,
    saved,
)
from solaceo_autonomous.permissions import ApprovalBook, Gate

FORM = "application/x-www-form-urlencoded"
HOUR = timedelta(hours=1)


class App:
    """Every address that holds "do" changes something, whatever the method; a form to /add adds a person."""

    def __init__(self) -> None:
        self.done: list[str] = []
        app = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                if "do" in self.path or self.path == "/add" or self.headers.get("X-HTTP-Method-Override"):
                    app.done.append(self.path + body)
                self.send_response(302 if self.path == "/away" else 200)
                if self.path == "/away":
                    self.send_header("Location", "/do/it")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            do_POST = do_DELETE = do_GET

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.target = f"127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.known = 0

    def watch(self) -> list[str]:
        new, self.known = len(self.done) - self.known, len(self.done)
        return [f"people: {new} new"] if new else []


@pytest.fixture
def app():
    out = App()
    yield out
    out.server.shutdown()


def ask(guard: Guard, method: str, path: str, body: str = "", **headers: str) -> tuple[int, dict[str, str]]:
    c = http.client.HTTPConnection("127.0.0.1", guard.server.server_port, timeout=5)
    c.request(method, path, body or None, {**({"Content-Type": FORM} if body else {}), **headers})
    r = c.getresponse()
    r.read()
    return r.status, dict(r.getheaders())


BOB, EVE = {"Name": "Bob 1", "Phone": "01 22"}, {"Name": "Eve", "Phone": "02 22"}


def rehearsed(app: App) -> str:
    guard = Guard(0, app.target, "http://a", watch=app.watch)
    for path in ("/list", "/list?page=1", "/list?page=2", "/show/1?mode=view", "/show/2?mode=view", "/show/7/do", "/mixed/1", "/away"):
        ask(guard, "GET", path)
    ask(guard, "POST", "/add", "name=Bob+1&phone=01+22&number=13&token=0a1b2c3d4e5f6a7b8c9d")
    ask(guard, "POST", "/add", "name=Eve&phone=02+22&number=14&token=1a1b2c3d4e5f6a7b8c9d")
    guard.close()
    rules = [*harmless(guard.seen, "s"), *adding(guard.seen, "s", [BOB, EVE], "people")]
    app.done.clear()
    app.known = 0
    return saved("s", rules)


@pytest.fixture
def door(app: App, tmp_path: Path):
    rules = load(rehearsed(app))
    book = ApprovalBook(tmp_path / "book.jsonl")
    texts = [r.text for group in rules.by_frame.values() for r in group]
    book.approve("pages", user="u", tool="open_page", arguments={"address": ["http://a"], "page": texts}, expires=datetime.now(UTC) + HOUR, approved_by="p")
    book.approve("bob", user="u", tool="add_record", arguments={"address": ["http://a"], "record": [BOB]}, expires=datetime.now(UTC) + HOUR, approved_by="p")
    guard = Guard(0, app.target, "http://a", rules=rules, gate=Gate(tmp_path / "book.jsonl", "u"))
    guard.book = book  # type: ignore[attr-defined]
    yield guard
    guard.close()


def test_what_was_harmless_passes_and_only_seen_kinds_of_numbers_may_differ(app: App, door: Guard) -> None:
    assert [ask(door, "GET", p)[0] for p in ("/list", "/list?page=9", "/show/33?mode=view", "/mixed/1")] == [200] * 4
    for path in ("/mixed/2", "/show/1?mode=edit", "/show/1", "/show/1?mode=view&x=1", "/show/7/do", "/show/8/do", "/other", "/list?page=1&page=2", "/list/../do"):
        status, headers = ask(door, "GET", path)
        assert status == 403 and "rehearsed" in headers[REFUSED], path
    assert ask(door, "DELETE", "/show/1?mode=view")[0] == 403 and ask(door, "POST", "/list")[0] == 403
    assert not app.done and len(door.refused) == 11


def test_a_page_that_sends_the_browser_on_cannot_lead_past_the_door(app: App, door: Guard) -> None:
    status, headers = ask(door, "GET", "/away")
    assert status == 302 and ask(door, "GET", headers["Location"])[0] == 403 and not app.done


def test_a_form_passes_only_with_its_rehearsed_content_and_an_approved_record(app: App, door: Guard) -> None:
    good = "name=Bob+1&phone=01+22&number=77&token=9f1b2c3d4e5f6a7b8c9d"
    assert ask(door, "POST", "/add", good)[0] == 200 and len(app.done) == 1
    for bad in (good.replace("22", "23"), good.replace("Bob+1", "Bob+2"), good + "&admin=1", good.replace("9f1b2c3d4e5f6a7b8c9d", "yes")):
        assert ask(door, "POST", "/add", bad)[0] == 403, bad
    status, headers = ask(door, "POST", "/add", "name=Eve&phone=02+22&number=15&token=9f1b2c3d4e5f6a7b8c9d")
    assert status == 403 and "add_record" in headers[REFUSED] and len(app.done) == 1


def test_an_approval_counts_only_as_long_as_it_lasts(app: App, door: Guard) -> None:
    door.book.revoke("bob")  # type: ignore[attr-defined]
    assert ask(door, "POST", "/add", "name=Bob+1&phone=01+22&number=77&token=9f1b2c3d4e5f6a7b8c9d")[0] == 403
    assert ask(door, "GET", "/list")[0] == 200
    door.book.revoke("pages")  # type: ignore[attr-defined]
    status, headers = ask(door, "GET", "/list")
    assert status == 403 and "revoked" in headers[REFUSED] and not app.done
    door.book.path.write_text("nonsense\n")  # type: ignore[attr-defined]
    assert ask(door, "GET", "/list")[0] == 403


def test_a_request_cannot_be_turned_into_another_one(app: App, door: Guard) -> None:
    assert ask(door, "GET", "/list", **{"X-HTTP-Method-Override": "DELETE"})[0] == 200 and not app.done
    assert ask(door, "GET", "/list", "x=1")[0] == 403


def test_a_rehearsal_says_what_changed_and_a_late_change_counts_against_the_request_before(app: App) -> None:
    guard = Guard(0, app.target, "http://a", watch=app.watch)
    assert ask(guard, "GET", "/show/1/do")[1][CHANGED] == "people: 1 new" and CHANGED not in ask(guard, "GET", "/list")[1]
    ask(guard, "GET", "/slow")
    app.done.append("later")
    ask(guard, "GET", "/list?page=1")
    ask(guard, "GET", "/do/style.css")  # compared with the next page, or at the end
    guard.close()
    assert [r.text for r in harmless(guard.seen, "s")] == ['GET / /list []', 'GET / /list ?page [?page: "1"]']


def test_one_bad_sight_is_enough_and_secrets_are_not_kept() -> None:
    a, b = Ask.of("GET", "/x/1"), Ask.of("GET", "/x/2")
    assert harmless([Seen(a), Seen(b, ["t: 1 new"])], "s") == []
    login = Ask.of("POST", "/login", FORM, b"user=ann&password=geheim123")
    text = saved("s", harmless([Seen(login)], "s"))
    assert "geheim123" not in text and "ann" not in text


def test_a_door_needs_either_a_copy_or_approvals(app: App) -> None:
    with pytest.raises(ValueError, match="either"):
        Guard(0, app.target, "http://a")


def test_a_form_with_files_is_taken_apart_and_another_file_is_another_request() -> None:
    def sent(name: str, content: str) -> Ask:
        parts = [f'Content-Disposition: form-data; name="who"\r\n\r\n{name}', f'Content-Disposition: form-data; name="f"; filename="a.txt"\r\n\r\n{content}']
        return Ask.of("POST", "/up", "multipart/form-data; boundary=XX", ("--XX\r\n" + "\r\n--XX\r\n".join(parts) + "\r\n--XX--\r\n").encode())

    assert harmless([Seen(sent("ann", "one"))], "s") and sent("ann", "one") == sent("ann", "one")
    assert len({sent("ann", "one"), sent("ann", "two"), sent("bob", "one")}) == 3
    assert Ask.of("POST", "/up", "application/json", b'{"a":1}') != Ask.of("POST", "/up", "application/json", b'{"a":2}')


def test_an_application_that_does_not_answer_leaves_the_request_without_a_reply(app: App) -> None:
    guard = Guard(0, "127.0.0.1:9", "http://a", watch=app.watch)
    with pytest.raises((http.client.HTTPException, OSError)):
        ask(guard, "GET", "/list")
    guard.close()
