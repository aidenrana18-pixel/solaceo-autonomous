"""The only door between the agent's browser and an application: a request passes only under a current approval.

Opening a page can change something, and no word in an address tells. So the first try is a **rehearsal** on a disposable copy:
there the guard lets everything pass, one request at a time, and has the copy's stored data compared before and after each. What was
seen to change nothing becomes a list of ``Rule``s. A person approves the rules and the records, and on the real application the guard
refuses every request that no approved rule covers, whatever the agent, the page or its scripts want. Approvals are looked up for every single
request, so one that ends or is revoked counts at once.

A rule is as narrow as the evidence: words have to be the same; a number may only differ where two different ones were seen to be harmless; the
long random marks that applications hand out may differ. A form that adds a record passes only with exactly the content that was rehearsed.

It has to run outside the agent, as another user, with the agent's network closed except for this door. It sees HTTP as it is; an
application behind HTTPS needs the door behind the point where the encryption ends.

What it cannot promise: that the real application answers a rehearsed request as its copy did, and that a change was one the watch can see.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from .permissions import Gate

RUN = re.compile(r"[A-Za-z0-9]+")
NUMBER = re.compile(r"[0-9]+")
STATIC = re.compile(r"\.(css|js|mjs|png|jpe?g|gif|svg|ico|woff2?|ttf|map)$", re.IGNORECASE)
REFUSED = "X-Page-Guard-Refused"
CHANGED = "X-Page-Guard-Changed"  # in a rehearsal: what this request changed
OVERRIDES = ("x-http-method-override", "x-http-method", "x-method-override")  # would turn one kind of request into another
Changes = Sequence[str]


def _random(run: str) -> bool:
    return len(run) >= 10 and bool(re.search(r"\d", run) and re.search(r"[A-Za-z]", run))


def _kind(name: str, value: str) -> str:
    """number, token (a random mark), secret or word."""
    if re.search(r"passw|pwd|^=_?pass$", name, re.IGNORECASE):
        return "secret"
    if value.isascii() and value.isdigit():
        return "number"
    if len(value) >= 16 and any(map(_random, RUN.findall(value))) and re.fullmatch(r"[\w.~+/=-]+", value):
        return "token"
    return "word"


def _body(kind: str, body: bytes) -> list[tuple[str, str]]:
    if not body:
        return []
    if kind.startswith("application/x-www-form-urlencoded"):
        return [("=" + k, v) for k, v in parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True)]
    if kind.startswith("multipart/form-data"):
        parts: Any = BytesParser().parsebytes(b"Content-Type: " + kind.encode() + b"\r\n\r\n" + body)
        if parts.is_multipart():
            out = []
            for part in parts.get_payload():
                data = part.get_payload(decode=True) or b""
                name, file = part.get_param("name", header="content-disposition"), part.get_filename()
                out.append((f"={name}", data.decode("utf-8", "replace") if file is None else f"file {file!r} {hashlib.sha256(data).hexdigest()}"))
            return out
    return [("=", "body " + hashlib.sha256(body).hexdigest())]


@dataclass(frozen=True)
class Ask:
    """One request, taken apart: what has to be the same (``frame``) and the values in it, numbers inside a value on their own."""

    frame: tuple[str, ...]
    values: tuple[tuple[str, str], ...]
    whole: tuple[str, ...]  # for every value the field it was found in

    @classmethod
    def of(cls, method: str, target: str, kind: str = "", body: bytes = b"") -> Ask:
        parts = urlsplit(target)
        path = unquote(parts.path)
        named, values, whole = [], [], []
        for name, value in [("/", path)] + [("?" + k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)] + _body(kind, body):
            name = RUN.sub(lambda m: "~" if _random(m[0]) else m[0], name)  # some applications make up new field names for every form
            if name == "/" or _kind(name, value) == "word":
                named.append(f"{name} {NUMBER.sub('#', value)}" if not name.startswith("=") else name)
                inside = NUMBER.findall(value)
                values += [(f"{name} {n}", v) for n, v in enumerate(inside, 1)]
                whole += [value] * len(inside)
                if name.startswith("=") or not named[-1].endswith(value):
                    values.append((name, NUMBER.sub("#", value)))
                    whole.append(value)
            else:
                named.append(name)
                values.append((name, value))
                whole.append(value)
        return cls((method, *named), tuple(values), tuple(whole))

    def group(self) -> tuple[Any, ...]:
        return self.frame, tuple(v if (k := _kind(n, v)) == "word" else k for n, v in self.values)


@dataclass(frozen=True)
class Rule:
    """``said`` holds for every value what it may be. A person approves ``text``. ``record``: the row that this form adds."""

    frame: tuple[str, ...]
    names: tuple[str, ...]
    said: tuple[str, ...]
    record: Mapping[str, str] | None = None

    @property
    def text(self) -> str:
        return f"{' '.join(self.frame)} [{'; '.join(f'{n}: {s}' for n, s in zip(self.names, self.said, strict=True))}]"


@dataclass
class Seen:
    ask: Ask
    changes: list[str] = field(default_factory=list)


def _exactly(salt: str, name: str, value: str) -> str:
    if name.startswith("="):  # what is typed into forms may be private, so it is only kept as a mark
        return "exactly " + hashlib.sha256(f"{salt}{name}{value}".encode()).hexdigest()[:24]
    return f'"{value}"'


def _rule(salt: str, ask: Ask, free: Callable[[int], bool], record: Mapping[str, str] | None = None) -> Rule:
    said = []
    for i, (name, value) in enumerate(ask.values):
        kind = _kind(name, value)
        said.append(f"any {kind}" if kind in ("token", "secret") or (kind == "number" and free(i)) else _exactly(salt, name, value))
    return Rule(ask.frame, tuple(n for n, _ in ask.values), tuple(said), record)


def harmless(seen: Sequence[Seen], salt: str) -> list[Rule]:
    """The rules that the evidence allows. A kind of request that changed something even once is left out."""
    groups: dict[Any, list[Seen]] = {}
    for s in seen:
        groups.setdefault(s.ask.group(), []).append(s)
    out: dict[str, Rule] = {}
    for group in groups.values():
        if any(s.changes for s in group):
            continue
        several = [len({s.ask.values[i][1] for s in group}) > 1 for i in range(len(group[0].ask.values))]
        for s in group:
            rule = _rule(salt, s.ask, several.__getitem__)
            out.setdefault(rule.text, rule)
    return list(out.values())


def adding(seen: Sequence[Seen], salt: str, records: Sequence[Mapping[str, str]], table: str, also: Sequence[str] = ()) -> list[Rule]:
    """Rules for the forms that added one new entry to ``table`` and changed nothing else, new entries in ``also`` aside. The record is the one
    whose values the form holds."""
    added: list[tuple[Seen, Mapping[str, str]]] = []
    for s in seen:
        rest = [c for c in s.changes if c != f"{table}: 1 new" and not re.fullmatch(rf"({'|'.join(map(re.escape, also)) or '(?!)'}): \d+ new", c)]
        if s.ask.frame[0] != "POST" or rest or f"{table}: 1 new" not in s.changes:
            continue
        sent = {" ".join(v.split()) for v in s.ask.whole}
        held = sorted(((sum(v in sent for v in r.values() if v) / max(1, sum(bool(v) for v in r.values())), i) for i, r in enumerate(records)), reverse=True)
        if held and held[0][0] >= 0.75 and (len(held) == 1 or held[1][0] < held[0][0]):  # clearly one of them
            added.append((s, records[held[0][1]]))
    out: dict[str, Rule] = {}
    for s, record in added:
        def free(i: int, s: Seen = s, record: Mapping[str, str] = record) -> bool:
            """A number that is not the record's, such as the next free number the application suggests, and that was another one in another form."""
            name, value = s.ask.values[i]
            return " ".join(s.ask.whole[i].split()) not in record.values() and any(
                o.ask.frame == s.ask.frame and n == name and _kind(n, v) == "number" and v != value and " ".join(whole.split()) not in r.values()
                for o, r in added for (n, v), whole in zip(o.ask.values, o.ask.whole, strict=True))

        rule = _rule(salt, s.ask, free, record)
        out.setdefault(rule.text, rule)
    return list(out.values())


class Rules:
    """Finds the rules for a request. That a rule is listed here allows nothing: the gate decides."""

    def __init__(self, salt: str, rules: Sequence[Rule]) -> None:
        self.salt = salt
        self.by_frame: dict[Any, list[Rule]] = {}
        for rule in rules:
            self.by_frame.setdefault((rule.frame, rule.names), []).append(rule)

    def find(self, ask: Ask) -> list[Rule]:
        fits = [{f"any {_kind(n, v)}", _exactly(self.salt, n, v)} - {"any word"} for n, v in ask.values]
        return [rule for rule in self.by_frame.get((ask.frame, tuple(n for n, _ in ask.values)), ()) if all(s in fit for s, fit in zip(rule.said, fits, strict=True))]


class Guard:
    """``watch``: a rehearsal; it says what has changed since it was last asked. Otherwise ``rules`` and ``gate`` decide."""

    def __init__(self, port: int, target: str, address: str, *, watch: Callable[[], Changes] | None = None, rules: Rules | None = None,
                 gate: Gate | None = None) -> None:
        if (watch is None) == (rules is None or gate is None):
            raise ValueError("either a watch for a copy, or rules and a gate")
        self.target, self.address, self.watch, self.rules, self.gate = target, address, watch, rules, gate
        self.seen: list[Seen] = []
        self.unchecked: list[Seen] = []  # pictures, styles and scripts: compared together, before the next other request
        self.refused: list[str] = []
        self.passed = 0
        self.lock = threading.Lock()
        guard = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def handle_any(self) -> None:
                guard.handle(self)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = handle_any

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request: Any, client_address: Any) -> None:
                pass  # a browser that was killed resets its connections

        self.server = Server(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if self.watch:
            self.settle()

    def settle(self) -> None:
        """What changed after the last comparison belongs to the requests since then."""
        if (late := list(self.watch())) if self.watch else []:
            for s in [*self.unchecked, *self.seen[-1:]]:
                s.changes += late
        self.unchecked.clear()

    def why_not(self, ask: Ask) -> str:
        assert self.rules and self.gate
        reasons = [self.gate.why_not("open_page", {"address": self.address, "page": rule.text}) or (
            self.gate.why_not("add_record", {"address": self.address, "record": dict(rule.record)}) if rule.record is not None else "")
            for rule in self.rules.find(ask)]
        return "" if "" in reasons else reasons[0] if reasons else "this request was not rehearsed without a change"

    def handle(self, h: BaseHTTPRequestHandler) -> None:
        if h.headers.get("Transfer-Encoding") or (h.command in ("GET", "HEAD") and int(h.headers.get("Content-Length") or 0)):
            h.close_connection = True
            return self.answer(h, 403, [(REFUSED, "a request in an unusual form")], b"")
        body = h.rfile.read(int(h.headers.get("Content-Length") or 0))
        ask = Ask.of(h.command, h.path, h.headers.get("Content-Type", ""), body)
        if not self.watch:
            if why := self.why_not(ask):
                self.refused.append(f"{time.time():.1f} {h.command} {h.path[:200]}: {why}")
                return self.answer(h, 403, [(REFUSED, why.encode("ascii", "replace").decode()[:300])], b"not approved")
            self.passed += 1
            return self.answer(h, *self.forward(h, body))
        with self.lock:
            static = h.command == "GET" and bool(STATIC.search(urlsplit(h.path).path))
            if not static:
                self.settle()
            status, headers, data = self.forward(h, body)
            mine = Seen(ask)
            self.seen.append(mine)
            if static:
                self.unchecked.append(mine)
            else:
                mine.changes += self.watch()
                if mine.changes:
                    headers.append((CHANGED, "; ".join(mine.changes).encode("ascii", "replace").decode()[:300]))
        return self.answer(h, status, headers, data)

    def forward(self, h: BaseHTTPRequestHandler, body: bytes) -> tuple[int, list[tuple[str, str]], bytes]:
        c = http.client.HTTPConnection(self.target, timeout=120)
        try:
            c.request(h.command, h.path, body or None, {k: v for k, v in h.headers.items()
                                                       if k.lower() not in ("connection", "accept-encoding", "upgrade", *OVERRIDES)})
            r = c.getresponse()
            return r.status, [(k, v) for k, v in r.getheaders() if k not in (REFUSED, CHANGED)], r.read()
        except (OSError, http.client.HTTPException):
            return 0, [], b""
        finally:
            c.close()

    @staticmethod
    def answer(h: BaseHTTPRequestHandler, status: int, headers: Sequence[tuple[str, str]], data: bytes) -> None:
        if not status:  # the application gave no answer, so neither does the door
            h.close_connection = True
            return
        try:
            h.send_response(status)
            for k, v in headers:
                if k.lower() not in ("transfer-encoding", "connection", "content-length", "date", "server"):
                    h.send_header(k, v)
            if status not in (204, 304):
                h.send_header("Content-Length", str(len(data)))
            h.end_headers()
            if h.command != "HEAD":
                h.wfile.write(data)
        except OSError:
            pass  # the browser has gone


def saved(salt: str, rules: Sequence[Rule]) -> str:
    return json.dumps({"salt": salt, "rules": [asdict(r) for r in rules]}, indent=1, ensure_ascii=False)


def load(text: str) -> Rules:
    said = json.loads(text)
    return Rules(said["salt"], [Rule(tuple(r["frame"]), tuple(r["names"]), tuple(r["said"]), r["record"]) for r in said["rules"]])
