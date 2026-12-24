"""Moving a sheet into a small web application that allows duplicates. Needs Playwright and Chromium for the browser part."""
from __future__ import annotations

import csv
import html
import json
import os
import re
import threading
import time
import urllib.parse
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from solaceo_autonomous import web_app, web_records
from solaceo_autonomous.page_guard import CHANGED, REFUSED
from solaceo_autonomous.permissions import ApprovalBook
from solaceo_autonomous.web_app import (
    Field,
    NotAPage,
    Puzzle,
    WebApp,
    match,
    only_looks,
    option,
)

CHROMIUM = os.environ.get("CHROMIUM", "/opt/pw-browsers/chromium")


def write(path: Path, lines: Sequence[Sequence[str | None]]) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows(lines)
    return path


def box(name: str, *labels: str, kind: str = "text", required: bool = False, options=()) -> Field:
    return Field(name, kind, labels, required, "", tuple(options))


# ------------------------------------------------------------------------- without a browser
@pytest.mark.parametrize(("lines", "why"), [
    ([[None, ""], []], "is empty"), ([["only"], ["one"]], "no table"), ([["Name", "Name"], ["a", "b"]], "same name"), ([["Name", "Town", None], ["a", "b", "c"], ["d", "e", None]], "without a name")])
def test_an_unclear_sheet_is_not_guessed(tmp_path: Path, lines: list[list[str | None]], why: str) -> None:
    with pytest.raises(Puzzle, match=why):
        web_records.read_sheet(write(tmp_path / "a.csv", lines))


def test_a_csv_file_is_read_like_a_workbook(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_text('\ufeffContacts\n\nName;Postcode;Street\n"Ann;  Lee";0800;"1, Hill\nRoad"\nBo;7000\n', encoding="utf-8")
    (tmp_path / "b.csv").write_bytes("Name,Town\nBo,Köln\n".encode("latin-1"))
    assert web_records.read_sheet(tmp_path / "a.csv") == (["Name", "Postcode", "Street"], [
        {"Name": "Ann; Lee", "Postcode": "0800", "Street": "1, Hill Road"}, {"Name": "Bo", "Postcode": "7000", "Street": ""}])
    with pytest.raises(Puzzle, match="UTF-8"):
        web_records.read_sheet(tmp_path / "b.csv")


def test_columns_find_their_fields_under_other_names() -> None:
    fields = [box("lastname", "Last name / Label"), box("zipcode", "Zip Code / City"), box("town", "Zip Code / City"), box("phone_pro", "Work phone"),
              box("phone_perso", "Personal phone"), box("c7", "Supplier Name")]
    found, trouble = match(["Surname", "Town", "Postcode", "Office phone", "Company"], fields, "suppliers")
    assert found == {"Surname": "lastname", "Town": "town", "Postcode": "zipcode", "Office phone": "phone_pro", "Company": "c7"} and not trouble


def test_a_column_that_fits_nowhere_or_twice_is_not_guessed() -> None:
    found, trouble = match(["Shoe size", "Remarks"], [box("note_public", "Note"), box("note_private", "Note"), box("a", "Size")])
    assert not found and "no field" in trouble["Shoe size"] and "2 fields" in trouble["Remarks"]


def test_a_person_can_say_which_field_is_meant() -> None:
    two = [box("client_name", "Client Name"), box("client_company", "Company")]
    assert "Name" in match(["Name"], two, "clients")[1]
    assert match(["Name"], two, "clients", {"Name": "client_name"}) == ({"Name": "client_name"}, {})


def test_the_same_word_beats_another_word_for_it() -> None:
    fields = [box("a", "Name"), box("b", "Company")]
    assert match(["Name"], fields)[0] == {"Name": "a"} and match(["Company"], fields)[0] == {"Company": "b"}


def test_a_general_phone_field_is_used_only_when_nothing_closer_exists() -> None:
    assert match(["Office phone"], [box("p", "Phone")])[0] == {"Office phone": "p"}
    assert match(["Phone", "Office phone"], [box("p", "Phone")])[0] == {"Phone": "p"}


@pytest.mark.parametrize(("url", "text", "safe"), [
    ("/customer/create", "Create", True), ("/contact/card.php?leftmenu=contacts&action=create", "New Contact", True), ("/front/contact.form.php", "Add", True),
    ("/customers", "Customers", True), ("/contact/list.php?mainmenu=companies", "List", True),
    # the first two changed something in Kimai when they were only opened
    ("/en/admin/customer/9/create_team", "", False), ("/en/dashboard/add-widget/TotalsCustomer", "Customers", False),
    ("/customer/list?action=archive_all", "All", False), ("/customer/start", "Timer", False), ("/customer/1/edit", "Edit", False), ("/logout", "", False)])
def test_only_links_that_do_not_sound_like_a_change_are_followed(url: str, text: str, safe: bool) -> None:
    assert only_looks("http://a.example" + url, text, "contacts" if "contact" in url else "customers") is safe


def test_choices_of_a_drop_down() -> None:
    country = box("c", "Country", kind="select", options=[("", ""), ("1", "Ireland (IE)"), ("2", "Northern Ireland")])
    assert option(country, "Ireland") == "1"
    with pytest.raises(Puzzle):
        option(country, "Eire")


def test_the_table_is_found_below_a_title(tmp_path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    for line in (["Contacts 2026"], [], ["Name", "Postcode", "Since"], ["Ann  Lee", "0800", datetime(2026, 1, 2)], ["Bo", 7000.0, None]):
        book.active.append(line)
    book.save(tmp_path / "a.xlsx")
    assert web_records.read_sheet(tmp_path / "a.xlsx") == (["Name", "Postcode", "Since"], [
        {"Name": "Ann Lee", "Postcode": "0800", "Since": "2026-01-02"}, {"Name": "Bo", "Postcode": "7000", "Since": ""}])


# ------------------------------------------------------------------------------ with a browser
FIELDS = {"lastname": "Last name / Label", "zipcode": "Zip Code / City", "town": "Zip Code / City", "country": "Country", "mail": "E-Mail"}
SHEET = [["Surname", "Postcode", "Town", "Country", "E-mail"], *[[f"Person {i}", f"0{800 + i}", "Köln", "Germany", f"p{i}@example.invalid"] for i in range(5)]]


class Shop:
    """Contacts in memory, three to a page. ``fault`` maps the n-th new contact to "lost", "never" or seconds of delay."""

    def __init__(self) -> None:
        self.people: list[dict[str, str]] = []
        self.fault: dict[int, object] = {}
        self.posts = 0
        self.opened: list[str] = []
        self.token = "0123456789abcdef0123"  # belongs to one sign-in, as in Dolibarr
        self.wobbles = False
        self.breaks = 0  # how often a further page of the list fails to load, once something was added
        self.at = 0  # the list opens where it was left, as in GLPI
        self.save = "<button name=save>Save</button>"
        self.cards = 0  # after so many looks the list shows cards instead of a table, as in Mautic
        self.locks: list[str] | None = None  # as in Mautic: the edit page locks the record, and its own page shows the values too
        self.scripted = False  # the list fetches its rows by itself, slowly, and "Previous" on the first page leads to the last, as in Snipe-IT
        self.special: dict[str, tuple[int, dict[str, str], str]] = {}  # address -> an answer of its own; "POST" answers a new contact, "LOGIN" a sign-in
        shop = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                shop.opened.append(self.path)
                if self.path in shop.special:
                    return self.reply(shop.special[self.path][2], "", *shop.special[self.path][:2])
                if "from=" in self.path and shop.posts and shop.breaks:
                    shop.breaks -= 1
                    self.close_connection = True
                    return
                self.reply(shop.page(self.path) if "in=1" in (self.headers.get("Cookie") or "") else
                           '<form method=post action=/login><input name=user><input name=pw type=password><button>Go</button></form>')

            def do_POST(self) -> None:
                sent = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode(), keep_blank_values=True))
                if self.path == "/login" and "LOGIN" in shop.special:
                    return self.reply(shop.special["LOGIN"][2], "", *shop.special["LOGIN"][:2])
                if self.path == "/login":
                    return self.reply("<a href=/>on</a>", "in=1")
                shop.posts += 1
                if "POST" in shop.special:
                    return self.reply(shop.special["POST"][2], "", *shop.special["POST"][:2])
                fault = shop.fault.get(shop.posts)
                if isinstance(fault, (int, float)):
                    time.sleep(fault)
                if fault != "never":
                    shop.people.append({k: sent[k] for k in FIELDS})
                if fault:
                    time.sleep(4)
                    self.close_connection = True
                    return None
                return self.reply("saved")

            def reply(self, body: str, cookie: str = "", status: int = 200, more: dict[str, str] | None = None) -> None:
                data = f"<!doctype html><meta charset=utf-8><body>{body}".encode()
                self.send_response(status)
                for name, value in (more or {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(data)))
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def page(self, path: str) -> str:
        menu = "<a href=/contacts>Contacts</a> <a href=/contacts/new>New contact</a> <a href='/contacts/wipe?all=1'>Delete all contacts</a> <a href=/logout>Log out</a>"
        if path == "/confirm":
            return "<form method=post action=/login><input name=user><input name=pw type=password><button>Change the e-mail address</button></form>"
        if path.startswith("/contacts/wipe"):
            self.people.clear()
        if got := re.fullmatch(r"/contacts/(\d+)(?:\?tab=1)?", path):
            if self.locks is not None:
                p = self.people[int(got[1]) - 1]
                shown = {"Surname": p["lastname"], "Post Code": p["zipcode"], "City": p["town"], "Country": {"5": "Germany", "7": "Ireland"}[p["country"]], "Email": p["mail"]}
                menu += "<dl>" + "".join(f"<dt>{k}<dd>{html.escape(v)}</dd>" for k, v in shown.items()) + "</dl>"
            return f"{menu}<p>A contact</p><a href='/contacts/{got[1]}/edit?token={self.token}'>Modify</a>"
        if "token=" in path and self.token not in path:
            return menu
        path = path.partition("?token=")[0]
        if path.startswith("/contacts/new") or path.endswith("/edit"):  # choosing a country loads the page again
            number = 0 if path.startswith("/contacts/new") else int(path.split("/")[2])
            if number and self.locks is not None:
                self.locks.append(path)
            if number > len(self.people):
                return menu
            person = self.people[number - 1] if number else {"country": path.partition("=")[2]}
            cells = "".join(f"<tr><td>{label}</td><td>{self.box(name, person.get(name, ''))}</td></tr>" for name, label in FIELDS.items() if name != "town")
            return f"{menu}<form method=post action=/contacts><table>{cells}</table>{self.save}</form>"
        if path.startswith("/contacts"):
            at = self.at = int((re.search(r"from=(\d+)", path) or [0, self.at])[1])
            order = list(enumerate(self.people))
            if self.scripted:
                pages = [[f"<tr><td><a href=/contacts/{i + 1}?tab=1>{html.escape(p['lastname'])}</a></td></tr>" for i, p in order[n:n + 3]]
                         for n in range(0, len(order), 3)] or [[]]
                turn = "<a href='javascript:void(0)' onclick='turn({})'>{}</a>"
                return (f"{menu}<nav><a href=/><i class=icon-left></i>Home</a></nav><table><tbody id=rows>{''.join(pages[0])}</tbody></table><div class=pagination>"
                        + (turn.format(-1, "Previous") + turn.format(1, "Next") if len(pages) > 1 else "") + "</div><script>let at = 0; const pages = "
                        + json.dumps(["".join(p) for p in pages]).replace("</", "<\\/")
                        + "; function turn(by) { at = (at + by + pages.length) % pages.length; setTimeout(() => rows.innerHTML = pages[at], 900); }</script>")
            if self.wobbles and at and len(order) > 3:  # equal rows in another order on the next page: record 3 shows twice, record 4 never
                order[2], order[3] = order[3], order[2]
            rows = "".join(f"<tr><td><a href='/contacts/{i + 1}?tab=1'>{html.escape(p['lastname'])}</a></td></tr>" for i, p in order[at:at + 3])
            more = "<div class=pagination>" + (f"<a href='/contacts?from={at - 3}'>Previous</a> " if at else "") + (
                f"<a href='/contacts?from={at + 3}'>Next</a>" if at + 3 < len(self.people) else "") + "</div>"
            if self.cards and sum(p.startswith("/contacts") and "/" not in p[1:] for p in self.opened) > self.cards:
                rows = re.sub("</?t[rd]>", " ", rows)
                return f"{menu}<div>{rows}</div>{more}"
            return f"{menu}<table><tbody>{rows}</tbody></table>{more}"
        return menu

    def box(self, name: str, value: str) -> str:
        if name == "country":
            return "<select name=country onchange=\"location = '?country=' + value\"><option></option>" + "".join(f"<option value={v}{' selected' * (v == value)}>{t}" for v, t in (("5", "Germany (DE)"), ("7", "Ireland"))) + "</select>"
        second = " " + self.box("town", self.town(value)) if name == "zipcode" else ""
        return f'<input name={name} value="{html.escape(value)}">' + second

    def town(self, postcode: str) -> str:
        return next((p["town"] for p in self.people if p["zipcode"] == postcode), "")


@pytest.fixture
def shop(monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("playwright")
    if not Path(CHROMIUM).exists():
        pytest.skip("no Chromium")
    monkeypatch.setattr(web_records, "SETTLE_S", 4.0)
    plain_init = WebApp.__init__
    monkeypatch.setattr(WebApp, "__init__", lambda self, *a, **k: plain_init(self, *a, **{**k, "reply_s": 1.5}))
    out = Shop()
    yield out
    out.server.shutdown()


def folder(tmp_path: Path, shop: Shop, sheet: list[list[str]], approve: int | None = None) -> Path:
    write(tmp_path / "s.csv", sheet)
    (tmp_path / "task.json").write_text(json.dumps({"text": "Move every contact in s.csv into the application.", "sheet": "s.csv",
                                                    "address": shop.address, "kind": "contacts", "copy": True, "sign_in": {"user": "u", "password": "p"}, "user": "u"}))
    ApprovalBook(tmp_path / "approvals.jsonl").approve(
        "a", user="u", tool="add_record", approved_by="test", expires=datetime.now(UTC) + timedelta(hours=1),
        arguments={"address": [shop.address], "record": [dict(zip(sheet[0], row, strict=True)) for row in sheet[1:][:approve]]})
    return tmp_path


def names(shop: Shop) -> list[str]:
    return sorted(p["lastname"] for p in shop.people)


ALL = [f"Person {i}" for i in range(5)]


def test_every_row_arrives_once_whatever_happens_to_the_replies(tmp_path: Path, shop: Shop) -> None:
    shop.people.append({"lastname": "Person 1", "zipcode": "0801", "town": "Köln", "country": "5", "mail": "p1@example.invalid"})
    shop.fault = {1: "lost", 2: "never", 4: 2.5}
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    assert got["status"] == "done", got
    assert names(shop) == ALL and all(len(n) == 1 for n in got["rows"].values())
    assert not any("wipe" in p or "logout" in p for p in shop.opened)


def test_a_record_that_the_list_leaves_out_is_still_found(tmp_path: Path, shop: Shop) -> None:
    shop.wobbles = True
    shop.fault = {4: "lost"}  # the very record that the list then hides
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    assert got["status"] == "done", got
    assert names(shop) == ALL


def test_a_list_that_breaks_off_is_not_taken_for_the_whole_list(tmp_path: Path, shop: Shop) -> None:
    """In the GLPI trial this made a second copy: the application restarted between two pages of its list."""
    shop.people += [{"lastname": f"Other {i}", "zipcode": f"9{i}", "town": "Cork", "country": "7", "mail": f"o{i}@example.invalid"} for i in range(4)]
    shop.breaks = 5
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    assert got["status"] == "done", got
    assert names(shop) == sorted([*ALL, *(f"Other {i}" for i in range(4))]) and shop.posts == 5 and not shop.breaks


def test_a_save_button_outside_the_form_and_a_list_without_a_table(tmp_path: Path, shop: Shop) -> None:
    """In the first Mautic run no button was found, and the list, now showing cards, was taken to be empty."""
    shop.people.append({"lastname": "Person 1", "zipcode": "0801", "town": "Köln", "country": "5", "mail": "p1@example.invalid"})
    shop.save = "<button name=save hidden>Save</button></form><button type=button>Cancel</button><button type=button onclick='document.forms[0].submit()'>Save</button>"
    shop.cards = 2
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    assert got["status"] == "done", got
    assert names(shop) == ALL and shop.posts == 4


def test_a_list_that_fetches_its_rows_slowly_is_read_to_the_end(tmp_path: Path, shop: Shop) -> None:
    """In a busy Snipe-IT run the old rows were read before the new ones came, and the second half of the list was missed."""
    shop.scripted = True
    shop.fault = {4: "lost"}
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    assert got["status"] == "done", got
    assert names(shop) == ALL


def test_no_button_to_save_with_is_a_question_and_not_impossible(tmp_path: Path, shop: Shop) -> None:
    shop.save = ""
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    assert got["status"] == "ask" and "no button" in got["reason"], got
    assert not shop.people


def test_the_edit_page_of_a_record_is_recognised_wherever_its_number_stands() -> None:
    assert all(only_looks(f"http://a.example/s/contacts/{end}", "", "contacts", {"edit"}) for end in ("edit/9", "9/edit"))
    assert not only_looks("http://a.example/s/contacts/edit/9/owner", "", "contacts", {"edit"})


def test_a_send_that_was_on_its_way_when_the_process_died_is_not_repeated(tmp_path: Path, shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    where = folder(tmp_path, shop, SHEET)

    class Killed(BaseException):
        pass

    real, sent = web_app.WebApp.add, []

    def dies(self, learned, record):  # what a kill leaves behind: the request arrives 2 s later, and nobody noted the outcome
        sent.append(record)
        if len(sent) == 3:
            row = {"lastname": record["Surname"], "zipcode": record["Postcode"], "town": record["Town"], "country": "5", "mail": record["E-mail"]}
            threading.Timer(2.0, lambda: shop.people.append(row)).start()
            raise Killed
        return real(self, learned, record)

    monkeypatch.setattr(web_app.WebApp, "add", dies)
    with pytest.raises(Killed):
        web_records.move(where, chromium=CHROMIUM)
    shop.token = "fedcba9876543210fedc"
    got = web_records.move(where, chromium=CHROMIUM)
    assert got["status"] == "done", got
    assert names(shop) == ALL and len(sent) == 5


@pytest.mark.parametrize(("change", "word"), [("clash", "not everything is the same"), ("twice", "2 times"), ("column", "Shoe size"),
                                              ("approval", "no approval"), ("repeat", "same row twice"), ("choice", "no choice")])
def test_doubts_are_asked_about_before_anything_is_added(tmp_path: Path, shop: Shop, change: str, word: str) -> None:
    sheet = [list(line) for line in SHEET]
    person = {"lastname": "Person 1", "zipcode": "0801", "town": "Köln", "country": "5", "mail": "p1@example.invalid"}
    if change == "clash":
        shop.people.append({**person, "lastname": "Person One"})
    elif change == "twice":
        shop.people += [dict(person), dict(person)]
    elif change == "column":
        sheet = [[*line, "Shoe size" if i == 0 else "41"] for i, line in enumerate(sheet)]
    elif change == "repeat":
        sheet.append(sheet[1])
    elif change == "choice":
        sheet[2][3] = "Atlantis"
    before = len(shop.people)
    got = web_records.move(folder(tmp_path, shop, sheet, approve=4 if change == "approval" else None), chromium=CHROMIUM)
    assert got["status"] == "ask" and word in got["reason"], got
    assert len(shop.people) == before and shop.posts == 0


def test_a_send_that_arrives_after_all_waiting_is_reported_not_hidden(tmp_path: Path, shop: Shop) -> None:
    shop.fault = {1: 9}
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    time.sleep(1)
    if len(shop.people) > 5:
        assert got["status"] == "ask" and "twice" in got["reason"], got


def test_what_a_rehearsal_showed_to_change_something_is_not_done_on_the_real_one(tmp_path: Path, shop: Shop) -> None:
    """Mautic locks a record when its edit page is opened. Rehearsed on a copy, the values are read from the page that only shows them."""
    from solaceo_autonomous import page_guard
    from solaceo_autonomous.permissions import Gate

    real, known = Shop(), [0, 0]
    person = {"lastname": "Person 1", "zipcode": "0801", "town": "Köln", "country": "5", "mail": "p1@example.invalid"}
    for one in (shop, real):
        one.locks = []
        one.people += [dict(person), {**person, "lastname": "Other", "mail": "o@example.invalid", "zipcode": "1", "town": "Cork"}]

    def watch() -> list[str]:
        before, known[:] = list(known), [len(shop.people), len(shop.locks or [])]
        return [f"people: {known[0] - before[0]} new"] * (known[0] > before[0]) + ["people: locked"] * (known[1] > before[1])

    watch()
    door = page_guard.Guard(0, shop.address[7:], "http://door", watch=watch)
    copy, live = tmp_path / "copy", tmp_path / "live"
    copy.mkdir()
    live.mkdir()
    port = door.server.server_port
    shop.address = f"http://127.0.0.1:{port}"
    folder(copy, shop, SHEET)
    for _ in range(2):
        got = web_records.move(copy, chromium=CHROMIUM)
        assert got["status"] == "done", got
    door.close()
    assert got["learned"]["shown"]
    records = json.loads((copy / "approvals.jsonl").read_text())["arguments"]["record"]
    rules = [*page_guard.harmless(door.seen, "s"), *page_guard.adding(door.seen, "s", records, "people")]
    folder(live, shop, SHEET)
    (live / "learned.json").write_text((copy / "learned.json").read_text())
    task = json.loads((live / "task.json").read_text())
    (live / "task.json").write_text(json.dumps({**task, "copy": False}))
    ApprovalBook(live / "approvals.jsonl").approve("pages", user="u", tool="open_page", approved_by="test", expires=datetime.now(UTC) + timedelta(hours=1),
                                                   arguments={"address": [shop.address], "page": [r.text for r in rules]})
    door = page_guard.Guard(port, real.address[7:], shop.address, rules=page_guard.load(page_guard.saved("s", rules)), gate=Gate(live / "approvals.jsonl", "u"))
    got = web_records.move(live, chromium=CHROMIUM)
    door.close()
    real.server.shutdown()
    assert got["status"] == "done", (got, door.refused)
    assert sorted(p["lastname"] for p in real.people) == sorted([*ALL, "Other"]) and not real.locks


def test_a_page_that_keeps_asking_for_the_password_is_left(shop: Shop) -> None:
    app = WebApp(shop.address, "operator", "secret", chromium=CHROMIUM)
    with pytest.raises(NotAPage):
        app.open(shop.address + "/confirm")
    app.close()
    assert shop.opened.count("/confirm") < 6


def test_an_application_that_was_never_tried_on_a_copy_is_not_explored(tmp_path: Path, shop: Shop) -> None:
    where = folder(tmp_path, shop, SHEET)
    task = json.loads((where / "task.json").read_text())
    (where / "task.json").write_text(json.dumps({**task, "copy": False}))
    got = web_records.move(where, chromium=CHROMIUM)
    assert got["status"] == "ask" and "disposable copy" in got["reason"] and not shop.opened


# ------------------------------------------------------------------------- when the application or the door says no
@pytest.fixture
def visit(shop: Shop, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(web_app, "OUTAGE_S", 1.0)
    app = WebApp(shop.address, "operator", "secret", chromium=CHROMIUM)
    yield app
    app.close()


def test_a_page_that_is_refused_down_or_no_page_is_said_to_be_so(shop: Shop, visit: WebApp) -> None:
    shop.special = {"/barred": (403, {REFUSED: "not rehearsed"}, "no"), "/down": (503, {}, "busy"),
                    "/file": (200, {"Content-Disposition": "attachment; filename=a.bin"}, "data")}
    with pytest.raises(Puzzle, match="not rehearsed"):
        visit.open(shop.address + "/barred")
    with pytest.raises(ConnectionError, match="503"):
        visit.open(shop.address + "/down")
    with pytest.raises(NotAPage):
        visit.open(shop.address + "/file")


def test_an_application_without_a_form_or_a_list_is_not_guessed_at(shop: Shop, visit: WebApp) -> None:
    columns = ["Surname", "Post Code", "Country", "Email"]
    shop.special = {"/": (200, {}, "<a href=/about>About contacts</a>"), "/about": (200, {}, "nothing here")}
    with pytest.raises(Puzzle, match="no form for new"):
        visit.learn(columns, "contacts")


def test_a_save_that_the_application_or_the_door_turns_down_ends_in_a_question(tmp_path: Path, shop: Shop) -> None:
    shop.special = {"POST": (403, {REFUSED: "this request was not rehearsed"}, "no")}
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    assert got["status"] == "ask" and "not let through" in got["reason"] and not shop.people


def test_a_record_that_does_not_show_up_is_not_sent_again(tmp_path: Path, shop: Shop, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    shop.special = {"POST": (200, {}, "<div role=alert>There is a contact of that name</div>")}
    monkeypatch.setattr("sys.argv", ["web_records", str(folder(tmp_path, shop, SHEET[:2]))])
    monkeypatch.setenv("CHROMIUM", CHROMIUM)
    web_records.main()
    got = json.loads((tmp_path / "result.json").read_text())
    assert got["status"] == "ask" and "There is a contact of that name" in got["reason"] and shop.posts == 1
    assert "There is a contact" in capsys.readouterr().out


def test_a_form_that_cannot_be_saved_is_noticed_before_anything_is_sent(tmp_path: Path, shop: Shop) -> None:
    shop.save = ""
    got = web_records.move(folder(tmp_path, shop, SHEET), chromium=CHROMIUM)
    assert got["status"] == "ask" and "no button that saves" in got["reason"] and not shop.posts


PERSON = {"lastname": "Ann", "zipcode": "0800", "town": "Köln", "country": "5", "mail": "a@example.invalid"}
COLUMNS = ["Surname", "Postcode", "Town", "Country", "E-mail"]
ROW = dict(zip(COLUMNS, ["Ann", "0800", "Köln", "Germany", "a@example.invalid"], strict=True))


def test_a_sign_in_that_fails_or_is_refused_is_said_to_be_so(shop: Shop, visit: WebApp) -> None:
    again = "<form method=post action=/login><input name=user><input name=pw type=password></form>"
    shop.special = {"LOGIN": (200, {}, again)}
    with pytest.raises(PermissionError, match="did not accept"):
        visit.open(shop.address)
    shop.special = {"LOGIN": (403, {REFUSED: "not approved"}, again)}
    with pytest.raises(Puzzle, match="not allowed to sign in"):
        visit.open(shop.address)


def test_a_button_can_lead_to_the_form_and_a_form_without_a_list_is_not_enough(shop: Shop, visit: WebApp) -> None:
    form = "<form method=post action=/contacts>" + "".join(f"{label} <input name={name} aria-label='{label}'>" for name, label in FIELDS.items()) + "<button>Save</button></form>"
    button = "<button type=button onclick=\"location='/make'\">New contact</button>"
    shop.special = {"/": (200, {}, "<a href=/contacts>Contacts</a>"), "/make": (200, {}, form), "/contacts": (200, {}, button)}
    with pytest.raises(Puzzle, match="no page that lists them"):
        visit.learn(COLUMNS, "contacts")
    shop.special["/contacts"] = (200, {}, button + "<table><tr><td><a href=/contacts/1>Ann</a></td></tr><tr><td><a href=/contacts/2>Bo</a></td></tr></table>")
    learned = visit.learn(COLUMNS, "contacts")
    assert learned.form.endswith("/make") and learned.listing.endswith("/contacts")


def test_values_are_read_in_a_way_that_changes_something_only_when_there_is_no_other(shop: Shop, visit: WebApp) -> None:
    shop.people = [dict(PERSON), {**PERSON, "lastname": "Bo"}]
    learned = visit.learn(COLUMNS, "contacts")
    visit.ids(learned)
    edit = f"/contacts/1/edit?token={shop.token}"
    for path in (edit, "/contacts/1/edit"):
        shop.special[path] = (200, {CHANGED: "contacts: locked of 1"}, shop.page(path))
    assert visit._find_values(learned, "1") and "/edit" in learned.record and not learned.shown


def test_records_that_vanish_are_looked_for_again_and_half_a_list_is_not_a_list(shop: Shop, visit: WebApp, monkeypatch: pytest.MonkeyPatch) -> None:
    shop.people = [dict(PERSON), {**PERSON, "lastname": "Bo"}]
    learned = visit.learn(COLUMNS, "contacts")
    assert visit.ids(learned) == ["1", "2"]
    monkeypatch.setattr(web_app, "OUTAGE_S", 10.0)
    shop.people.pop()
    before = len(shop.opened)
    assert visit.ids(learned) == ["1"] and len(shop.opened) >= before + 3
    monkeypatch.setattr(web_app, "OUTAGE_S", 1.0)
    shop.people.clear()
    with pytest.raises(ConnectionError, match="broke off"):
        visit.ids(learned)


def test_what_a_form_demands_or_rejects_is_said(shop: Shop, visit: WebApp) -> None:
    learned = visit.learn(COLUMNS, "contacts")
    page = shop.page("/contacts/new")
    form = learned.form.removeprefix(shop.address)
    shop.special = {form: (200, {}, page.replace("<input name=mail", "<input required name=mail"))}
    with pytest.raises(Puzzle, match='a value for "E-mail"'):
        visit.check(learned, [{**ROW, "E-mail": ""}])
    shop.special = {form: (200, {}, page.replace("</table>", "</table><input required name=branch aria-label=Branch>"))}
    with pytest.raises(Puzzle, match="also needs: Branch"):
        visit.check(learned, [ROW])
    shop.special = {"POST": (200, {}, "<p class=error>The e-mail address is taken</p>" + page.replace('name=lastname value=""', "name=lastname value=Ann"))}
    assert "The e-mail address is taken" in visit.add(learned, ROW)["error"]
