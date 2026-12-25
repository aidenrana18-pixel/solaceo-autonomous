"""Find out how an unfamiliar web application keeps one kind of record, and use its own pages to read and add them.

Nothing here knows a particular application. ``WebApp.learn`` follows the links that a signed-in person sees until it has found

* the form for a new record, by comparing its labels with the columns that have to go in;
* the page that lists the records, and how a record's own page or form with its values is reached from there.

Some applications change something when a link is only opened, so looking around is only for a disposable copy. There ``page_guard`` says after every
request what it changed, and a way of reading records that changes nothing is preferred. ``only_looks`` avoids links that sound like a change, to keep
the copy usable; nothing rests on it. Sending the form is a separate step, ``add``.
A column without a field, or with several that fit equally well, is a ``Puzzle``: a question for a person, not a guess.

Needs Playwright and Chromium, which are not dependencies of the package. No model.
"""
from __future__ import annotations

import dataclasses
import re
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urldefrag, urlsplit

from .page_guard import CHANGED, REFUSED

MAX_PAGES = 60  # pages opened while looking around
OUTAGE_S = 90.0  # how long an application that does not answer is given to come back, for reading only
CHANGES = re.compile(r"\breport|delet|remov|destroy|log.?out|sign.?out|disabl|enabl|clone|copy|duplicat|merge|reset|export|import|download|print|"
                     r"pdf|csv|switch|impersonat|cancel|archiv|restor|approv|validat|clos|lock|send|mailto:|javascript:|\bhelp\b|docs?\b", re.IGNORECASE)
EDIT = {"edit", "modify", "update", "change"}
NEW = {"new", "create", "add"}
# Some applications change things when a link is only opened. These words are never followed ...
DOES = set("""accept apply assign book bookmark check clear complete convert favorite favourite finish generate grant hide install invite join leave
    link mark move pay pin post publish reject release rename reopen reorder resend revoke run save set share star start stop subscribe sync toggle transfer
    trigger unlink unsubscribe upgrade upload vote""".split())  # noqa: SIM905
LOOKS = {"list", "view", "show", "display", "search", "browse", "index", "main", *NEW}  # ... and an "action=" has to be one of these
# Words for the same thing. The first of each line names it. This list is written by hand and is all the tool knows of the world.
SAME = [line.split("|") for line in (
    "surname|last name|lastname|family name", "given name|first name|firstname|forename|christian name",
    "company|name|company name|organisation|organization|business name|full name",
    "role|job|job title|position|job position|post|function|occupation", "street|address|street address|address line 1|address 1",
    "postcode|zip|zip code|zipcode|postal code|post code", "town|city|locality|town city", "country|country code", "state|province|region|county",
    "phone|telephone|tel|phone number|telephone number", "office phone|business phone|work phone|professional phone|phone pro|office telephone",
    "home phone|personal phone|private phone|phone perso", "mobile|mobile phone|cell|cell phone|mobile number|phone mobile", "fax|fax number",
    "email|e mail|email address|e mail address|mail", "contact|contact person|contact name", "website|url|web|web site|homepage",
    "notes|note|remarks|remark|comment|comments")]
WIDER = {"office phone": "phone", "phone": "office phone"}  # good enough if the exact one is missing and this one is free


class Puzzle(Exception):
    """Something only a person can settle. Nothing was changed."""


class NotAPage(Exception):
    """The address gives a file, not a page."""


class BrokenOff(Exception):
    """A list could not be read to its end."""


@dataclass(frozen=True)
class Field:
    name: str
    kind: str  # text, select, textarea, ...
    labels: tuple[str, ...]
    required: bool
    value: str
    options: tuple[tuple[str, str], ...] = ()  # (value, text)


@dataclass
class Learned:
    form: str  # address of the empty form
    fields: dict[str, str]  # column -> field name
    listing: str
    record: str = ""  # address of a record's form with its values, "{id}" in place of its number; empty until one was seen
    link: str = ""  # how the list links to a record, digits as "#"
    shown: dict[str, str] = dataclasses.field(default_factory=dict)  # column -> label, if ``record`` is a page that only shows the values


def plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("_", " ")
    return " ".join(re.sub(r"[^\w]+", " ", re.sub(r"([a-z])([A-Z])", r"\1 \2", text)).lower().split())


def meaning(text: str, kind: str = "") -> str:
    """The common name for a label, or the label itself. "Supplier Name" on a form for suppliers is "name"."""
    words = plain(text)
    one = plain(kind).removesuffix("s")
    short = " ".join(w for w in words.split() if w.removesuffix("s") != one) if one else words
    for w in (words, short):
        for group in SAME:
            if w in group:
                return group[0]
    return short or words


def match(columns: Sequence[str], fields: Sequence[Field], kind: str = "", answers: Mapping[str, str] | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """Column -> field name, and column -> what stands in the way. ``answers``: what a person said where this was in doubt."""
    said = {f.name: {meaning(part, kind) for label in f.labels for part in (label, *re.split(r"[/(),]", label)) if plain(part)} for f in fields}
    called = {f.name: meaning((re.findall(r"\[(\w+)\]", f.name) or [f.name])[-1], kind) for f in fields}
    words = {f.name: {plain(label) for label in f.labels} for f in fields}
    found = {c: f.name for c, a in (answers or {}).items() if c in columns for f in fields if a in (f.name, *f.labels)}
    trouble: dict[str, str] = {}

    def look(column: str, wanted: str) -> list[str]:
        fits = [n for n in said if wanted in said[n]] or [n for n in called if called[n] == wanted]
        if len(fits) > 1:  # one label over two fields: "Zip / City"
            fits = [n for n in fits if called[n] == wanted] or fits
        if len(fits) > 1:  # "Name" and "Company" can mean the same; the very word of the sheet decides
            fits = [n for n in fits if plain(column) in words[n]] or fits
        return [n for n in fits if n not in found.values()]

    for wide in (False, True):
        for column in columns:
            wanted = meaning(column, kind)
            if column in found or (wide and wanted not in WIDER):
                continue
            fits = look(column, WIDER[wanted] if wide else wanted)
            if len(fits) == 1:
                found[column] = fits[0]
                trouble.pop(column, None)
            elif not wide or fits:
                trouble[column] = f"the form has {len(fits)} fields that fit it ({', '.join(fits)})" if fits else "the form has no field for it"
    return found, trouble


def option(field: Field, value: str) -> str:
    """The choice in a drop-down that says ``value``."""
    want = plain(value)
    tests: list[Callable[[str, str], bool]] = [
        lambda v, t: plain(t) == want, lambda v, t: plain(re.sub(r"\(.*?\)", " ", t)) == want, lambda v, t: plain(v) == want]
    for test in tests:
        if len(fits := {v for v, t in field.options if v and test(v, t)}) == 1:
            return fits.pop()
    raise Puzzle(f'"{field.labels[0] if field.labels else field.name}" has no choice "{value}"')


def only_looks(url: str, text: str, kind: str, verbs: set[str] = NEW) -> bool:
    """Is it safe to open this link while looking around? As far as its words tell: "customer/create" opens a form, but
    "customer/9/create-team" and "add-widget/customers" may do what they say."""
    parts = urlsplit(url)
    if CHANGES.search(parts.path + "?" + parts.query + " " + text) or DOES & set(plain(text).split()[:1]):
        return False
    one = plain(kind).removesuffix("s")
    path = [re.sub(r"\.\w+$", "", p) for p in parts.path.split("/") if p]
    while path and path[-1].isdigit():  # "contacts/edit/9" is the edit page of a contact as much as "contacts/9/edit"
        path.pop()
    asked = [(k, v) for k, _, v in (q.partition("=") for q in parts.query.split("&")) if k.lower() in ("action", "do", "op", "cmd", "act", "mode")]
    if any(plain(v).split()[:1] and plain(v).split()[0] not in LOOKS | verbs for _, v in asked):
        return False
    for i, part in enumerate([*path, *(v for _, v in asked)]):
        words = {w.removesuffix("s") for w in plain(part.replace(".", " ")).split()}
        if words & DOES or (words & (NEW | EDIT) and (not words & verbs or i < len(path) - 1 or words - verbs - {one, "form", "page"})):
            return False
    return True


def _of_a_record(url: str) -> bool:
    parts = urlsplit(url)
    return any(p.isdigit() for p in parts.path.split("/")) or bool(re.search(r"(?:^|&)\w*id(?:%5B%5D|\[\])?=\d", parts.query))


def _numbers(url: str) -> list[str]:
    return re.findall(r"\d+", url[url.index(urlsplit(url).netloc) + len(urlsplit(url).netloc):])


def _own_number(url: str) -> int:
    """Which of the numbers in the only link of its kind is the record's: "id=7" if it says so, else the first."""
    rest = url[url.index(urlsplit(url).netloc) + len(urlsplit(url).netloc):]
    named = re.search(r"[?&]\w*id=\d", rest)
    return len(re.findall(r"\d+", rest[:named.end() - 1])) if named else 0


def _chosen(field: Field, value: str) -> str:
    try:
        return option(field, value)
    except Puzzle:
        return ""


_FORMS = """() => [...document.forms].map((form, index) => ({index, method: form.method, fields: [...form.elements].filter(e =>
  e.name && !['hidden','submit','button','image','reset','file','password'].includes(e.type) && !e.disabled &&
  (e.tagName === 'SELECT' || e.getClientRects().length || e.closest('[class*=collapse],[class*=accordion],[role=tabpanel]'))).map(e => {
    const text = n => n ? n.innerText || n.textContent || '' : '';
    const own = [...(e.labels || [])].map(text);
    const cell = e.closest('td'), row = e.closest('tr');
    if (cell && row && !own.join('').trim()) { let c = cell.previousElementSibling; if (c) own.push(text(c)); }
    if (e.getAttribute('aria-label')) own.push(e.getAttribute('aria-label'));
    if (!own.join('').trim()) own.push(e.placeholder || e.title || '');
    return {name: e.name, kind: e.tagName === 'SELECT' ? 'select' : e.type, labels: own.map(s => s.trim()).filter(Boolean),
      required: e.required || e.getAttribute('aria-required') === 'true', value: e.type === 'checkbox' || e.type === 'radio' ? (e.checked ? e.value : '') : e.value,
      options: e.tagName === 'SELECT' ? [...e.options].map(o => [o.value, o.text.trim()]) : []}; })}))"""
_SHOWN = """() => { const say = n => (n.innerText || '').trim(), real = n => !n.closest('[class*=modal],[role=dialog],dialog'), out = [];
  for (const row of document.querySelectorAll('tr')) if (row.cells.length === 2 && real(row) && !row.querySelector('input,select,table')) out.push([say(row.cells[0]), say(row.cells[1])]);
  for (const name of document.querySelectorAll('dt')) if (real(name) && name.nextElementSibling && name.nextElementSibling.tagName === 'DD') out.push([say(name), say(name.nextElementSibling)]);
  // A label that stands there twice with different values says nothing.
  return out.filter(([name, value]) => name && name.length < 60 && out.every(([n, v]) => n !== name || v === value)); }"""
_LINKS = """() => [...document.querySelectorAll('a[href]')].map(a => ({url: a.href, inTable: !!a.closest('tbody, table'),
  text: [a.innerText, a.title, a.getAttribute('aria-label'), a.dataset.tooltip].filter(Boolean).join(' ').trim(),
  row: a.closest('tr') ? [...document.querySelectorAll('tr')].indexOf(a.closest('tr')) : -1}))"""
_TURN = r"""back => { const word = back ? 'prev(ious)?' : 'next', sign = back ? /^(previous|prev|‹|<|←)$/i : /^(next|›|»|>|→)$/i;
  document.querySelectorAll('[data-go-on]').forEach(e => e.removeAttribute('data-go-on'));
  const base = location.pathname.replace(/(\/page)?\/\d+\/?$/, '').replace(/\/$/, '');  // another page of this list, not of the menu
  const here = e => { const h = e.getAttribute('href'); if (!h || /^(#|javascript:)/i.test(h)) return !!e.closest('[class*=pag]');
    return e.origin === location.origin && e.pathname.startsWith(base); };
  const ok = e => { const t = (e.innerText || '').trim(), s = [e.rel, e.title, e.getAttribute('aria-label'), e.className].join(' ');
    return here(e) && (sign.test(t) || new RegExp(word, 'i').test(s) ||
        e.closest('[class*=pag]') && e.querySelector(back ? '[class*=left],[class*=prev]' : '[class*=right],[class*=next]')) &&
      e.getClientRects().length && !e.closest('.disabled') && !e.disabled && e.getAttribute('aria-disabled') !== 'true'; };
  const all = [...document.querySelectorAll('[class*=pagination] a, [class*=pagination] button, [class*=pager] a, nav a, a[rel=next], a[rel=prev]')].filter(ok);
  if (!all.length) return false; all[0].setAttribute('data-go-on', '1'); return true; }"""
_NEW_BUTTONS = """one => { const plain = new Set(['new', 'create', 'add', 'a', 'an', 'record', 'entry', 'item', one, one + 's']);
  const all = [...document.querySelectorAll('button[type=button]')].filter(e => { const words = [e.innerText, e.title, e.getAttribute('aria-label'),
      e.dataset.originalTitle].join(' ').toLowerCase().split(/[^a-z]+/).filter(Boolean);
    return e.getClientRects().length && !e.disabled && words.some(w => ['new', 'create', 'add'].includes(w)) && words.every(w => plain.has(w)); }).slice(0, 3);
  all.forEach((e, i) => e.setAttribute('data-new', i)); return all.length; }"""
_FILL = """([index, name, value]) => { const e = document.forms[index].elements[name]; e.value = value;
  for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, {bubbles: true}));
  if (window.jQuery) window.jQuery(e).trigger('change'); return e.value; }"""
_SAVE = r"""index => { const all = [...document.forms[index].elements].concat([...document.querySelectorAll('button[form]')]).filter(e =>
    ['submit', 'image'].includes(e.type) && e.getClientRects().length);
  const say = e => [e.innerText, e.value, e.name, e.title].join(' ');
  const good = all.filter(e => !/cancel|delete|search|filter|reset|back|upload/i.test(say(e)));
  // Some applications hide the form's own button and show one above the page instead.
  // One that also closes comes first: a record left open may stay locked for others.
  const closes = e => /\b(close|exit|leave)\b/i.test(e.innerText || e.value);
  const above = () => [...document.querySelectorAll('button')].filter(e => e.type === 'button' && !e.form && e.getClientRects().length
    && !e.disabled && /^\s*(save|create|submit)\b/i.test(e.innerText) && !/new|copy|draft|template/i.test(e.innerText)).sort((a, b) => closes(b) - closes(a))[0];
  const best = good.find(e => /save|create|add|submit|ok/i.test(say(e))) || good[0] || above(); if (!best) return false;
  best.setAttribute('data-save', '1'); return true; }"""
_ERRORS = """() => [...document.querySelectorAll('[class*=error],[class*=danger],[class*=invalid],[role=alert]')].filter(e => e.getClientRects().length)
  .map(e => e.innerText.trim()).filter(Boolean).slice(0, 3).join(' | ').slice(0, 300)"""


class WebApp:
    def __init__(self, address: str, user: str, password: str, *, chromium: str | None = None, reply_s: float = 10.0) -> None:
        self.address, self.user, self.password, self.reply_s = address, user, password, reply_s
        self.chromium = chromium
        self.words: dict[str, set[str]] = {}  # column -> the values the sheet uses in it
        self.kind = ""
        self._known: set[str] = set()  # numbers of all records seen so far
        self._doubted = 0
        self._links: dict[str, str] = {}
        self.page: Any = None
        self.barred = ""  # why the last page was refused
        self.changed: list[str] = []  # what the requests since the last ``open`` changed, as far as a rehearsal tells

    def start(self) -> None:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

        self._play = sync_playwright().start()
        self._browser = self._play.chromium.launch(executable_path=self.chromium)
        context = self._browser.new_context(service_workers="block")
        here = urlsplit(self.address).netloc  # nothing is loaded from, or sent to, anywhere else
        context.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).netloc in (here, "") else route.abort())
        self._new_page()

    def _new_page(self) -> None:
        self.page = self._browser.contexts[0].new_page()
        self.page.on("dialog", lambda dialog: dialog.dismiss())
        self.page.on("response", self._note)

    def _note(self, answer: Any) -> None:
        if what := answer.headers.get(CHANGED.lower()):
            self.changed.append(what)
        if (why := answer.headers.get(REFUSED.lower())) and answer.request.is_navigation_request():
            self.barred = f"{urlsplit(answer.url).path}: {why}"

    def close(self) -> None:
        if self.page:
            self._browser.close()
            self._play.stop()
            self.page = None

    # -- looking
    def open(self, url: str) -> None:
        """Go to a page, signing in when asked to. Opening is only reading, so it is repeated until the application answers."""
        from playwright.sync_api import Error

        if self.page is None:
            self.start()
        until, signed = time.monotonic() + OUTAGE_S, 0
        while True:
            self.changed.clear()
            self.barred = ""
            try:
                answer = self.page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                if answer is not None and (why := answer.headers.get(REFUSED.lower())):
                    raise Puzzle(f"I am not allowed to open {answer.url}: {why}")
                if answer is None or answer.status < 500:
                    self._quiet()
                    if not self._asks_who():
                        return
                    if (signed := signed + 1) > 2:  # a page for something else that has a password box; it must not get the password again and again
                        raise NotAPage(url)
                    signed_in = self._sign_in()
                    if self.barred:
                        raise Puzzle(f"I am not allowed to sign in: {self.barred}")
                    if signed_in:
                        continue
                    raise PermissionError("the application did not accept the sign-in")
                trouble = f"it answers with status {answer.status}"
            except Error as exc:
                trouble = str(exc).splitlines()[0]
                if "Download is starting" in trouble:
                    raise NotAPage(url) from None
            if time.monotonic() > until:
                raise ConnectionError(f"the application cannot be reached: {trouble}")
            time.sleep(1.0)

    def _quiet(self) -> None:
        from playwright.sync_api import Error

        try:
            self.page.wait_for_load_state("networkidle", timeout=5_000)
        except Error:
            pass  # a page that keeps talking is still readable

    def _asks_who(self) -> bool:
        """A form with one password and at most two other boxes. A form for new users has more."""
        return (self.page.locator("input[type=password]:visible").count() == 1
                and self.page.locator("form:has(input[type=password]) input:is([type=text],[type=email],[type=password],:not([type])):visible").count() <= 3)

    def _sign_in(self) -> bool:
        secret = self.page.query_selector("input[type=password]:visible")
        name = self.page.query_selector("form:has(input[type=password]) input:is([type=text],[type=email],:not([type])):visible")
        if not secret or not name:
            return False
        name.fill(self.user)
        secret.fill(self.password)
        secret.press("Enter")
        time.sleep(0.3)
        self.page.wait_for_load_state("domcontentloaded")
        self._quiet()
        return not self._asks_who()

    def forms(self) -> list[tuple[int, str, list[Field]]]:
        return [(f["index"], f["method"], [Field(x["name"], x["kind"], tuple(x["labels"]), x["required"], x["value"],
                                                 tuple((v, t) for v, t in x["options"])) for x in f["fields"]])
                for f in self.page.evaluate(_FORMS)]

    def links(self) -> list[dict[str, Any]]:
        here = urlsplit(self.address).netloc
        return [{**a, "url": urldefrag(a["url"])[0]} for a in self.page.evaluate(_LINKS)
                if urlsplit(a["url"]).netloc == here and urlsplit(a["url"]).scheme.startswith("http")]

    # -- finding the way
    def learn(self, columns: Sequence[str], kind: str, answers: Mapping[str, str] | None = None) -> Learned:
        self.kind, one = kind, plain(kind).removesuffix("s")

        def new(link: Mapping[str, Any]) -> bool:
            return bool(NEW & set(plain(link["text"] + " " + urlsplit(link["url"]).path + " " + urlsplit(link["url"]).query).split()))

        def about(link: Mapping[str, Any]) -> int:
            return (one in plain(link["text"])) + (one in plain(urlsplit(link["url"]).path + " " + urlsplit(link["url"]).query))

        seen: dict[str, dict[str, Any]] = {}
        shapes: dict[str, str] = {}
        todo: dict[str, dict[str, Any]] = {self.address: {"url": self.address, "text": "", "depth": 0}}
        best: tuple[tuple[int, int], str, dict[str, str], dict[str, str]] | None = None
        while todo and len(seen) < MAX_PAGES:
            link = min(todo.values(), key=lambda a: (-about(a) - (about(a) > 0 and new(a)), a["depth"]))
            del todo[link["url"]]
            seen[link["url"]] = link
            try:
                self.open(link["url"])
            except NotAPage:
                continue
            for _, method, fields in self.forms():
                found, trouble = match(columns, fields, kind, answers)
                score = (len(found), about(link))
                if method == "post" and found and not any(f.value for f in fields if f.name in found.values() and f.kind != "select") and (
                        best is None or score > best[0]):
                    best = score, link["url"], found, trouble
            for a in self.links():
                shape = re.sub(r"\d+", "#", a["url"].removeprefix(self.address))
                if a["url"] not in seen and a["url"] not in todo and only_looks(a["url"], a["text"], kind) and not _of_a_record(a["url"]) and (
                        "#" not in shape or shapes.setdefault(shape, a["url"]) == a["url"]):
                    todo[a["url"]] = {**a, "depth": link["depth"] + 1}
            if best and not best[3] and best[0][1]:
                break
            if best and best[0][1] and not any(map(about, todo.values())):
                break  # the form is known, and nothing left has to do with these records
            if about(link):
                for url in self._buttons(one):
                    if url not in seen:
                        todo[url] = {"url": url, "text": "new", "depth": link["depth"] + 1}
        if best is None:
            raise Puzzle(f"I found no form for new {kind} in {len(seen)} pages")
        if best[3]:
            raise Puzzle(f"the best form I found is {best[1]}, but " + "; ".join(f'"{c}": {why}' for c, why in best[3].items()))
        out = Learned(best[1], best[2], "")
        pages = [a for a in [*seen.values(), *todo.values()] if about(a) and not new(a) and a["url"] != best[1]
                 and not a.get("inTable")]
        most = -1
        for a in sorted(pages, key=lambda a: (-about(a), len(a["url"])))[:8]:
            try:
                self.open(a["url"])
            except NotAPage:
                continue
            if not self.page.query_selector("table"):
                continue
            shape, ids = self._records()
            if len(ids) > most:  # a filtered list shows fewer; the full one is needed to see everything that is there
                most, out.listing, out.link = len(ids), a["url"], shape
        if most < 0:
            raise Puzzle(f"I found the form for new {kind}, but no page that lists them")
        return out

    def _buttons(self, one: str) -> list[str]:
        """Where the buttons that say "new" lead. Only plain buttons outside forms: they cannot send one."""
        start, out = self.page.url, []
        for i in range(self.page.evaluate(_NEW_BUTTONS, one)):
            self.page.click(f"[data-new='{i}']")
            time.sleep(0.5)
            self._quiet()
            if urldefrag(self.page.url)[0] != urldefrag(start)[0]:
                out.append(self.page.url)
                self.open(start)
                self.page.evaluate(_NEW_BUTTONS, one)
        return out

    def _records(self, shape: str = "") -> tuple[str, dict[str, str]]:
        """The links of a list that lead to one record per row: their common shape, and number -> address."""
        groups: dict[str, list[tuple[int, list[str], str]]] = {}
        for a in self.links():
            if (a["row"] >= 0 or shape) and (numbers := _numbers(a["url"])) and not CHANGES.search(a["url"]):
                groups.setdefault(re.sub(r"\d+", "#", a["url"].removeprefix(self.address)), []).append((a["row"], numbers, a["url"]))
        found = {}
        for form, group in groups.items():
            moving = [i for i in range(len(group[0][1])) if len({numbers[i] for _, numbers, _ in group}) > 1]
            if len(moving) > 1 or (shape and form != shape):
                continue  # which number is the record's is not clear
            place = moving[0] if moving else _own_number(group[0][2])
            found[form] = {numbers[place]: (row, url) for row, numbers, url in reversed(group)}
        whole = {s: g for s, g in found.items() if shape or len({row for row, _ in g.values()}) == len(g)}
        if not whole:
            return shape, {}
        shape = max(whole, key=lambda s: (len(whole[s]), -len(s)))
        return shape, {n: url for n, (_, url) in sorted(whole[shape].items(), key=lambda x: x[1][0])}

    def ids(self, learned: Learned) -> list[str]:
        """The numbers of all records, through every page of the list. Half a list is not a list: it would show things as missing."""
        until = time.monotonic() + OUTAGE_S
        while True:
            try:
                return self._ids(learned)
            except BrokenOff as why:
                if time.monotonic() > until:
                    raise ConnectionError(f"the list of records broke off: {why}") from None
                time.sleep(1.0)

    def _ids(self, learned: Learned) -> list[str]:
        self.open(learned.listing)
        turned: list[set[str]] = []
        while (now := set(self._records(learned.link)[1])) not in turned and self._turn(learned.link, back=True):
            turned.append(now)  # some applications open a list where somebody last left it
        found: dict[str, str] = {}
        pages: list[set[str]] = []
        while True:
            shape, here = self._records(learned.link)
            learned.link = learned.link or shape
            if not here and (pages or learned.link):  # a shape of link is only known from records, and nobody takes those away
                raise BrokenOff("a page of it stayed empty")
            if set(here) in pages or not here:
                break
            pages.append(set(here))
            found |= here
            if not self._turn(learned.link):
                break
        hidden = sum(map(len, pages)) - len(found)
        if hidden and found:
            found |= self._hidden(learned, found, hidden)
        if self._known - set(found) and self._doubted < 2:
            self._doubted += 1
            raise BrokenOff("records that were there are not in it")
        self._doubted = 0  # read three times without them: somebody took them away
        self._links = found
        self._known |= set(found)
        return list(found)

    def _hidden(self, learned: Learned, found: dict[str, str], count: int) -> dict[str, str]:
        """Records that a list left out. When equal rows are sorted anew for every page, one can show twice and another never;
        the rows then add up, but not the records. The missing ones are looked for by their numbers."""
        some, out = next(iter(found)), {}
        top = max(map(int, found))
        likely = [*sorted(self._known - set(found), key=int), *(str(n) for n in range(top + count + 3, 0, -1) if str(n) not in found | dict.fromkeys(self._known))]
        for number in likely[:MAX_PAGES] if learned.record else ():
            self.open(learned.record.replace("{id}", number))
            fields = {f.name: f.value for _, _, form in self.forms() for f in form}
            if set(learned.fields.values()) <= set(fields) and any(fields[n] for n in learned.fields.values()):
                out[number] = self._put(found[some], some).replace("{id}", number)
                if len(out) == count:
                    return out
        raise ConnectionError(f"the list shows {len(found) + count} rows but only {len(found) + len(out)} different records, so I cannot see all of them")

    def _turn(self, shape: str, *, back: bool = False) -> bool:
        """Go to the next page of a list. False: there is none."""
        if not self.page.evaluate(_TURN, back):
            return False
        from playwright.sync_api import Error

        before = set(self._records(shape)[1])

        failed: list[str] = []

        def note(answer: Any) -> None:
            if answer.status >= 400 and answer.request.resource_type in ("document", "xhr", "fetch"):
                failed.append(f"status {answer.status}")

        def lost(request: Any) -> None:
            if request.resource_type in ("document", "xhr", "fetch") and "ERR_ABORTED" not in (request.failure or ""):
                failed.append(str(request.failure))

        self.page.on("response", note)
        self.page.on("requestfailed", lost)
        try:
            self.page.click("[data-go-on]")
            time.sleep(0.2)
            self.page.wait_for_load_state("domcontentloaded")
            self._quiet()
            until, last = time.monotonic() + 5, before  # a page that fetches its rows by itself shows the old ones for a while
            while time.monotonic() < until and not failed:
                now = set(self._records(shape)[1])
                if now and now != before and now == last:
                    break
                last = now
                time.sleep(0.15)
        except Error as exc:
            failed.append(str(exc).splitlines()[0])
        finally:
            self.page.remove_listener("response", note)
            self.page.remove_listener("requestfailed", lost)
        if failed or not self.page.url.startswith("http"):
            raise BrokenOff("; ".join(failed) or "the page did not load")
        return True

    def values(self, learned: Learned, number: str) -> dict[str, str]:
        """What the application holds for one record, by column, as its own form shows it."""
        if learned.record:
            self.open(learned.record.replace("{id}", number))
        if (not learned.record or not self._shows(learned)) and not self._find_values(learned, number):
            raise Puzzle(f"I cannot see the values of the record at {self._links[number]}")
        if learned.shown:
            there = dict(self.page.evaluate(_SHOWN))
            return {column: " ".join(there.get(label, "").split()) for column, label in learned.shown.items()}
        fields = {f.name: f for _, _, form in self.forms() for f in form if f.name in learned.fields.values()}
        if len(fields) != len(learned.fields):
            raise ConnectionError(f"record {number} did not open")
        out = {}
        for column, name in learned.fields.items():
            f = fields[name]
            value = f.value
            if f.kind == "select" and value:  # in the sheet's words where it has some: "Germany" for "Germany (DE)"
                value = next((w for w in self.words.get(column, ()) if _chosen(f, w) == f.value), "") or next(t for v, t in f.options if v == f.value)
            out[column] = " ".join(value.split())
        return out

    def _shows(self, learned: Learned) -> bool:
        if learned.shown:
            return bool(set(learned.shown.values()) & {name for name, _ in self.page.evaluate(_SHOWN)})
        return any(set(learned.fields.values()) <= {f.name for f in form} for _, _, form in self.forms())

    def _find_values(self, learned: Learned, number: str) -> bool:
        def ways() -> list[str]:
            mine = [a for a in self.links() if number in _numbers(a["url"])
                    and EDIT & set(plain(a["url"] + " " + a["text"]).split()) and only_looks(a["url"], "", self.kind, EDIT)]
            return [a["url"] for a in mine]

        tries = ways()
        self.open(self._links[number])
        costly = ""  # a way that works, but changes something
        for url in dict.fromkeys([self.page.url, *ways(), *tries]):
            self.open(url)
            changes = bool(self.changed)
            labels = {} if self._shows(learned) else self._labels(learned)
            if not labels and not self._shows(learned):
                continue
            if changes:
                costly = costly or url
                continue
            learned.shown = labels
            lasting = re.sub(r"(?<=[?&])\w+=[0-9a-f]{16,}(?:&|$)", "", url).rstrip("?&")  # without a mark of this sign-in
            if lasting != url:
                self.open(lasting)
                if not self._shows(learned):
                    self.open(url)
                    lasting = url
            learned.record = self._put(lasting, number)
            return True
        if costly:
            self.open(costly)
            learned.record = self._put(costly, number)
            return self._shows(learned)
        return False

    def _labels(self, learned: Learned) -> dict[str, str]:
        """A page that shows every column of a record without a form: column -> label."""
        said = dict.fromkeys(name for name, _ in self.page.evaluate(_SHOWN))
        found, trouble = match(list(learned.fields), [Field(f"[{plain(name)}]", "text", (name,), False, "") for name in said], self.kind)
        names = {f"[{plain(name)}]": name for name in reversed(said)}
        return {} if trouble or len(found) < len(learned.fields) else {column: names[name] for column, name in found.items()}

    @staticmethod
    def _put(url: str, number: str) -> str:
        start = url.index(urlsplit(url).netloc) + len(urlsplit(url).netloc)
        named, times = re.subn(rf"([?&]\w*id=){number}(?!\d)", r"\1{id}", url[start:], count=1)
        return url[:start] + (named if times else re.sub(rf"(?<!\d){number}(?!\d)", "{id}", url[start:], count=1))

    # -- changing
    def prepare(self, learned: Learned, record: Mapping[str, str]) -> int:
        """Fill in the form, without sending it. Returns which form it is."""
        from playwright.sync_api import Error

        index, fields = self._empty_form(learned)
        wanted = {name: option(fields[name], record[column]) if fields[name].kind == "select" else record[column]
                  for column, name in learned.fields.items() if record[column]}
        # Choices first: some forms load themselves again when one is made, and may lose what was typed.
        order = sorted(wanted, key=lambda name: fields[name].kind != "select")
        for _ in range(4):
            wrong = [name for name in order if fields[name].value != wanted[name]]
            if not wrong:
                return index
            for name in wrong:
                try:
                    self.page.evaluate(_FILL, [index, name, wanted[name]])
                except Error:
                    pass  # it has just loaded itself again; what is missing is filled in on the next round
                if fields[name].kind == "select":
                    time.sleep(0.3)
                    self._quiet()
            index, fields = self._form(learned)
        raise Puzzle("the form does not keep " + ", ".join(f'"{wanted[name]}"' for name in wrong))

    def _empty_form(self, learned: Learned) -> tuple[int, dict[str, Field]]:
        self.open(learned.form)
        return self._form(learned)

    def _form(self, learned: Learned) -> tuple[int, dict[str, Field]]:
        from playwright.sync_api import Error

        until = time.monotonic() + 8
        while True:
            try:
                for index, _, form in self.forms():
                    fields = {f.name: f for f in form}
                    if set(learned.fields.values()) <= set(fields):
                        return index, fields
            except Error:
                pass  # it is just loading itself again
            if time.monotonic() > until:
                raise ConnectionError("the form for a new record did not open")
            time.sleep(0.2)

    def check(self, learned: Learned, records: Sequence[Mapping[str, str]]) -> None:
        """Would the form take these records, as far as it shows? Nothing is sent."""
        index, fields = self._empty_form(learned)
        if records and not self.page.evaluate(_SAVE, index):
            raise Puzzle("I found no button that saves the form")
        for record in records:
            for column, name in learned.fields.items():
                if record[column] and fields[name].kind == "select":
                    option(fields[name], record[column])
                if not record[column] and fields[name].required:
                    raise Puzzle(f'the application needs a value for "{column}", and a row has none')
        empty = [f.labels[0] if f.labels else f.name for f in fields.values()
                 if f.required and not f.value and f.name not in learned.fields.values() and f.kind not in ("checkbox", "radio")]
        if empty:
            raise Puzzle(f"the application also needs: {', '.join(empty)}")

    def add(self, learned: Learned, record: Mapping[str, str]) -> dict[str, Any]:
        """Send the form once. ``TimeoutError``: no reply came, so it may or may not have arrived."""
        from playwright.sync_api import Error

        index = self.prepare(learned, record)
        if not self.page.evaluate(_SAVE, index):
            raise Puzzle("I found no button that saves the form")
        try:
            with self.page.expect_response(lambda r: r.request.method not in ("GET", "HEAD", "OPTIONS"), timeout=self.reply_s * 1000) as reply:
                self.page.click("[data-save]", no_wait_after=True)
            status = reply.value.status
            if why := reply.value.headers.get(REFUSED.lower()):
                return {"error": f"it was not let through: {why}", "retryable": False}
        except Error as exc:
            self.page.close()  # nothing of this page may be sent later
            self._new_page()
            raise TimeoutError(f"no reply within {self.reply_s:g} s ({type(exc).__name__})") from None
        said, again = "", False
        # A form that comes back with what was typed was refused. An empty one may be there for the next record.
        kept = {learned.fields[c]: v for c, v in record.items() if v and c in learned.fields}
        try:  # the mark goes away with the page that sent the form; a page that sends in the background keeps it
            self.page.wait_for_function("() => !document.querySelector('[data-save]') && document.readyState !== 'loading'", timeout=3_000)
        except Error:
            pass
        for _ in range(10):  # the page may still be on its way to the next one
            try:
                self._quiet()
                said = self.page.evaluate(_ERRORS)
                again = any(f.name in kept and f.value == kept[f.name] for _, _, form in self.forms() for f in form)
                break
            except Error:
                time.sleep(0.3)
        if again and said:
            return {"error": f"invalid: the application did not take it: {said}"}
        return {"ok": True, "said": said[:200]} if status < 400 else {"error": said or "the application refused it", "status_code": status}


def saved(learned: Learned) -> dict[str, Any]:
    return asdict(learned)
