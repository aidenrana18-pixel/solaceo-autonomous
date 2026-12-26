"""Small jobs on a web page, by rules and without a model: fill in, tick, slide, choose, open, mark, draw, press.

A request is taken apart into steps before anything is touched. If one step is not understood, or a thing it names is not there exactly once, a person
is asked. Every step is checked on the page after it was made, and once more just before the last press, so "done" says what the page showed. What a
page does behind its last press can't be seen from here.
"""
from __future__ import annotations

import base64
import math
import re
import struct
import time
import zlib
from collections.abc import Callable
from typing import Any

from .pilot import Unclear, Unheard

Item = dict[str, Any]
Call = Callable[..., Any]
Check = Callable[[list[Item]], bool]
_FIELDS = (None, "text", "password", "email", "search", "tel", "url", "number")
_NTH = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "last": -1, "only": 1}
_ORDER = r"(?P<nth>\d+(?:st|nd|rd|th)|" + "|".join(_NTH) + ")"
_PRESS = r"(?:click|press|hit|push|tap)(?: on)?"
_VERBS = r"(?:click|press|hit|push|tap|enter|type|write|fill|put|select|choose|pick|check|tick|untick|uncheck|set|move|highlight|mark|draw|create|open|expand|find|forward|then)\b"


def middle(item: Item) -> tuple[float, float]:
    x, y, w, h = item["box"]
    return x + w / 2, y + h / 2


def steps(request: str) -> list[str]:
    """The request in its steps. What stands in quotes is never taken apart."""
    kept: list[str] = []

    def keep(m: re.Match[str]) -> str:
        kept.append(m[0])
        return f"\x00{len(kept) - 1}\x00"
    text = re.sub(r'"[^"]*"|\([^()]*\)', keep, request.strip())
    parts = re.split(rf"[.;]\s+|[.;]$|,?\s+(?:and\s+)?then\s+|,\s*(?:and\s+)?(?={_VERBS})|\s+and\s+(?={_VERBS})", text, flags=re.IGNORECASE)
    return [re.sub("\x00(\\d+)\x00", lambda m: kept[int(m[1])], p).strip() for p in parts if p and p.strip()]


def pixels(png: str) -> tuple[int, list[bytes]]:
    """(bytes per dot, the rows) of a PNG as browsers write them: 8 bits a colour, not interlaced."""
    data, at, packed = base64.b64decode(png), 8, b""
    width, _, bits, kind, _, _, laced = struct.unpack(">IIBBBBB", data[16:29])
    if bits != 8 or kind not in (2, 6) or laced:
        raise ValueError("a picture of a kind I can't read")
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at:at + 8])
        packed += data[at + 8:at + 8 + size] if name == b"IDAT" else b""
        at += size + 12
    raw, step = zlib.decompress(packed), 3 if kind == 2 else 4
    line, rows, before = width * step, list[bytes](), bytearray(width * step)
    for start in range(0, len(raw), line + 1):
        how, row = raw[start], bytearray(raw[start + 1:start + 1 + line])
        for i in range(line):
            left, up, corner = row[i - step] if i >= step else 0, before[i], before[i - step] if i >= step else 0
            if how == 4:
                guess = left + up - corner
                add = min((abs(guess - left), 0, left), (abs(guess - up), 1, up), (abs(guess - corner), 2, corner))[2]
            else:
                add = (0, left, up, (left + up) // 2)[how]
            row[i] = (row[i] + add) & 255
        rows.append(bytes(row))
        before = row
    return step, rows


def _said(items: list[Item]) -> list[tuple[str, str, Any]]:
    return sorted((i["tag"], i["text"], str(i["value"])) for i in items)


class _Page:
    def __init__(self, call: Call) -> None:
        self.call, self.checks, self.trace = call, list[Check](), list[str]()
        self.items: list[Item] = call("look")
        self.before: tuple[list[Item], str] | None = None  # the page just before a press that may end the job

    def look(self) -> list[Item]:
        self.items = self.call("look")
        return self.items

    def act(self, need: str, seen: Callable[[], bool] = lambda: False, /, **args: Any) -> None:
        """One change. If an earlier process died during it, it is made again only if the page does not show it."""
        try:
            self.call(need, **args)
        except Unheard:
            if not seen():
                self.call(need, **args)

    def until(self, good: Callable[[list[Item]], Any], what: str) -> Any:
        """Pages move: look a few times before giving up."""
        for n in range(6):
            if got := good(self.look()):
                return got
            time.sleep(0.1 * 2 ** n)
        raise Unclear(f"I can't see that {what}. Could you look at the page?")

    # ------------------------------------------------------------------------------------------- finding things
    def named(self, name: str, items: list[Item] | None = None) -> Item:
        """The one thing with this name on it. Capital letters count only if they are needed to tell two apart."""
        items = self.items if items is None else items
        for same in (lambda t: t == name, lambda t: t.lower() == name.lower()):
            fit = [i for i in items if same(i["text"].strip()) or i["tag"] == "input" and i["type"] in ("submit", "button") and same(str(i["value"]))]
            if len(fit) == 1:
                return fit[0]
            if fit:
                raise Unclear(f"There are {len(fit)} things called \"{name}\" on the page. Which one do you mean?")
        raise Unclear(f"I see nothing called \"{name}\" on the page. What do you mean by it?")

    def nth(self, word: str, items: list[Item], what: str) -> Item:
        n = _NTH.get(word.lower()) or int(re.sub(r"\D", "", word))
        items = sorted(items, key=lambda i: (round(i["box"][1] / 5), i["box"][0]))
        if n > len(items) or not items:
            raise Unclear(f"I see only {len(items)} of these on the page: {what}. Which one do you mean?")
        return items[n - 1 if n > 0 else -1]

    def fields(self) -> list[Item]:
        return [i for i in self.items if i["tag"] == "textarea" or i["tag"] == "input" and i["type"] in _FIELDS]

    def field(self, label: str) -> Item:
        """The text field that belongs to a label: beside it or right under it."""
        want = label.strip(' "').lower()
        labels = [i for i in self.items if i["text"].strip().rstrip(":*").strip().lower() == want]
        if len(labels) != 1:
            raise Unclear(f"{'No' if not labels else 'More than one'} field on the page is called \"{label}\". Where should the text go?")
        x, y, w, h = labels[0]["box"]
        near = [(abs(middle(f)[1] - y - h / 2) + max(0, f["box"][0] - x - w), f["ref"], f) for f in self.fields()
                if f["box"][0] >= x + w - 2 and abs(middle(f)[1] - y - h / 2) < 12 or 0 <= f["box"][1] - y - h < 25 and abs(f["box"][0] - x) < 40]
        if not near:
            raise Unclear(f"I see no text field beside \"{label}\". Where should the text go?")
        return min(near)[2]

    # ------------------------------------------------------------------------------------------- doing things
    def fill(self, ref: int, text: str) -> None:
        def there(items: list[Item]) -> bool:
            return any(i["ref"] == ref and i["value"] == text for i in items)
        for _ in range(3):  # a second time after an interruption, when it may stand there twice
            self.act("click", ref=ref)
            self.act("press", key="Control+A")
            self.act("type", text=text)
            if there(self.look()):
                self.checks.append(there)
                return
        raise Unclear("The text field does not keep what I type. Is there something I should know about it?")

    def tick(self, ref: int, on: bool) -> None:
        def there(items: list[Item]) -> bool:
            return any(i["ref"] == ref and i["checked"] is on for i in items)
        for _ in range(3):
            if there(self.look()):
                self.checks.append(there)
                return
            self.act("click", lambda: bool(self.look()), ref=ref)  # the next round sees whether it happened
        raise Unclear("The box does not stay as I set it. Is there something I should know about it?")

    def slide(self, target: int) -> None:
        handles = [i for i in self.items if i["type"] == "range" or "slider-handle" in (i["class"] or "") or i["tag"] == "input" and i["type"] == "range"]
        if len(handles) != 1:
            raise Unclear(f"I see {len(handles)} sliders on the page. Which one do you mean?")
        ref, y = handles[0]["ref"], middle(handles[0])[1]

        def value(items: list[Item]) -> int | None:
            if own := next((i for i in items if i["ref"] == ref and i["type"] == "range"), None):
                return int(float(own["value"]))
            shown = [int(i["text"]) for i in items if re.fullmatch(r"-?\d+", i["text"].strip()) and abs(middle(i)[1] - y) < 15]
            return shown[0] if len(shown) == 1 else None
        self.act("click", ref=ref)
        for _ in range(4):
            now = value(self.look())
            if now is None:
                raise Unclear("I can't see which value the slider has. Where is it shown?")
            if now == target:
                self.checks.append(lambda items: value(items) == target)
                return
            if abs(target - now) > 40:
                raise Unclear(f"The slider stands at {now}, and {target} is too far away for me to reach. Is {target} right?")
            for _ in range(abs(target - now)):
                self.act("press", key="ArrowRight" if target > now else "ArrowLeft")
        raise Unclear(f"I can't get the slider to {target}. Is that a value it can have?")

    def choose(self, option: str) -> None:
        lists = [i for i in self.items if i["tag"] == "select"]
        if len(lists) != 1:
            raise Unclear(f"I see {len(lists)} drop-down lists on the page. Which one do you mean?")
        ref = lists[0]["ref"]
        self.act("select", ref=ref, option=option)
        self.until(lambda items: any(i["ref"] == ref and str(i["value"]).strip().lower() == option.lower() for i in items), f"\"{option}\" is chosen in the list")
        self.checks.append(lambda items: any(i["ref"] == ref and str(i["value"]).strip().lower() == option.lower() for i in items))

    def mark(self, item: Item) -> None:
        """Mark a whole text and see in the picture that all of it, and nothing else, changed its background."""
        x, y, w, h = item["box"]
        step, before = pixels(self.call("screenshot"))
        self.act("drag", **{"from": [x + 1, y + 4], "to": [x + w - 1, y + h - 4]})
        _, after = pixels(self.call("screenshot"))
        changed = [n for n, (a, b) in enumerate(zip(before, after, strict=True)) if a != b]
        across = [c // step for n in changed for c in (next(k for k, (a, b) in enumerate(zip(before[n], after[n], strict=True)) if a != b),)]
        if not changed or min(changed) < y - 4 or max(changed) > y + h + 4 or max(changed) - min(changed) < h - 4 or min(across) > x + 3:
            raise Unclear("I could not mark exactly that text. Could you look at the page?")

    def line(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        old = [(i["tag"], i["box"]) for i in self.items]
        self.act("drag", **{"from": list(start), "to": list(end)})
        want = [min(start[0], end[0]), min(start[1], end[1]), abs(end[0] - start[0]), abs(end[1] - start[1])]

        def there(items: list[Item]) -> bool:
            return any(i["tag"] in ("line", "path", "polyline") and (i["tag"], i["box"]) not in old and all(abs(a - b) <= 4 for a, b in zip(i["box"], want, strict=True)) for i in items)
        self.until(there, "the line I drew is there")
        self.checks.append(there)

    def through(self, way: str) -> None:
        dots, areas = [i for i in self.items if i["tag"] == "circle"], [i for i in self.items if i["tag"] in ("svg", "canvas")]
        if len(dots) != 1 or len(areas) != 1:
            raise Unclear(f"I see {len(dots)} dots on the page. Through which one should the line run?")
        (x, y), (left, top, w, h) = middle(dots[0]), areas[0]["box"]
        side, up = min(x - left, left + w - x) - 4, min(y - top, top + h - y) - 4  # the dot is in the middle of the line, where a drag surely passes
        self.line(*(((x - side, y), (x + side, y)) if way == "horizontal" else ((x, y - up), (x, y + up))))

    def bisect(self) -> None:
        arms, dots = [i["box"] for i in self.items if i["tag"] == "line"], [middle(i) for i in self.items if i["tag"] == "circle"]

        def on(dot: tuple[float, float], arm: list[int]) -> bool:
            return any(abs(dot[0] - px) < 4 for px in (arm[0], arm[0] + arm[2])) and any(abs(dot[1] - py) < 4 for py in (arm[1], arm[1] + arm[3]))
        corner = [d for d in dots if len(arms) == 2 and all(on(d, a) for a in arms)]
        if len(corner) != 1 or len(dots) != 3:
            raise Unclear("I can't tell from the page which angle should be cut in two. Which one is it?")
        cx, cy = corner[0]
        ends = [d for d in dots if d != corner[0]]
        parts = [((x - cx) / math.hypot(x - cx, y - cy), (y - cy) / math.hypot(x - cx, y - cy)) for x, y in ends]
        dx, dy = parts[0][0] + parts[1][0], parts[0][1] + parts[1][1]
        if (size := math.hypot(dx, dy)) < 0.05:
            raise Unclear("The angle is almost flat. On which side should the line be?")
        long = min(math.hypot(x - cx, y - cy) for x, y in ends)
        self.line((cx, cy), (cx + dx / size * long, cy + dy / size * long))
        raise Unclear(f"I drew the line as evenly as I can see it, which is to about {math.degrees(1 / long):.1f} degrees. Is that good enough, or shall I leave it?")

    def coordinate(self, x: int, y: int) -> None:
        """Work out from the numbers along both axes where a point lies."""
        numbers = [(int(i["text"]), *middle(i)) for i in self.items if re.fullmatch(r"-?\d+", i["text"].strip()) and i["text"].strip() != "0"]

        def axis(place: int, other: int) -> tuple[float, float]:
            rows = [[n for n in numbers if abs(n[other] - m[other]) < 3.5] for m in numbers]
            row = sorted(max(rows, key=lambda r: len({n[0] for n in r}), default=[]))
            if len(row) < 2 or row[0][0] == row[-1][0]:
                raise Unclear("I can't read the axes of the grid. Where is that point?")
            by = (row[-1][place] - row[0][place]) / (row[-1][0] - row[0][0])
            if any(abs(row[0][place] + by * (n[0] - row[0][0]) - n[place]) > 4 for n in row):
                raise Unclear("The numbers along the axes of the grid are not evenly spaced. Where is that point?")
            return row[0][place] - by * row[0][0], by
        (x0, dx), (y0, dy) = axis(1, 2), axis(2, 1)
        at = x0 + dx * x, y0 + dy * y
        points = [i for i in self.items if i["tag"] in ("circle", "rect") and math.dist(middle(i), at) < min(abs(dx), abs(dy)) / 3]
        if len(points) != 1:
            raise Unclear(f"I see no point at ({x},{y}) on the grid. Where is it?")
        self.last(points[0]["ref"])

    def last(self, ref: int) -> None:
        """A press that may end the job: first see that everything done so far still stands."""
        if self.checks and not all(c(self.items) for c in self.checks) and not all(c(self.look()) for c in self.checks):
            raise Unclear("Something I had set has changed again. Could you look at the page before I go on?")
        self.before = self.items, self.call("screenshot")
        self.act("click", self.answered, ref=ref)

    def answered(self) -> bool:
        """Whether the page took the last press in: other things stand there now, or most of the picture is another one. It says nothing about right or wrong."""
        if self.before is None:
            return False
        items, picture = self.before
        for n in range(4):
            if _said(self.look()) != _said(items):
                return True
            (step, old), (_, new) = pixels(picture), pixels(self.call("screenshot"))
            x, y, w, h = map(int, self.items[0]["box"])
            area = [(a[x * step:(x + w) * step], b[x * step:(x + w) * step]) for a, b in zip(old[y:y + h], new[y:y + h], strict=True)]
            if sum(a[i:i + step] != b[i:i + step] for a, b in area for i in range(0, len(a), step)) > w * len(area) / 2:
                return True
            time.sleep(0.1 * 2 ** n)
        return False

    def unfold(self) -> None:
        """Open a menu that is folded up behind a plus sign."""
        def tiny(items: list[Item]) -> list[Item]:
            return [i for i in items if i["text"].strip() and i["text"].strip() not in "+-" and max(i["box"][2:]) < 6]

        def opening() -> bool:
            time.sleep(0.7)
            return not tiny(self.look())
        for _ in range(2):
            if not tiny(self.items):
                return
            self.act("click", opening, ref=self.named("+")["ref"])
            sizes: list[Any] = []

            def still(items: list[Item], sizes: list[Any] = sizes) -> bool:
                sizes.append([i["box"] for i in items])
                return not tiny(items) and len(sizes) > 1 and sizes[-1] == sizes[-2]
            self.until(still, "the menu is open")

    def open_mail(self, sender: str) -> None:
        def is_open(items: list[Item]) -> bool:
            return any(i["text"].strip().lower() in ("reply", "forward") for i in items)
        self.act("click", lambda: is_open(self.look()), ref=self.named(sender)["ref"])
        self.until(is_open, f"the email by {sender} is open")
        self.named(sender)

    def forward(self, to: str) -> None:
        before = [i["box"] for i in self.items if i["tag"] in ("span", "button", "a", "img", "svg") and not i["text"]]
        def form(items: list[Item]) -> bool:
            return any(i["text"].strip().lower().rstrip(":") == "to" for i in items)
        self.act("click", lambda: form(self.look()), ref=self.named("Forward")["ref"])
        self.until(form, "a form for forwarding is open")
        self.fill(self.field("to")["ref"], to)
        send = [i for i in self.items if i["text"].strip().lower() == "send"]
        if not send:  # icons without a name: one that stood there already while there was nothing to send does something else
            icons = [i for i in self.items if i["tag"] in ("span", "button", "a", "img", "svg") and not i["text"] and 0 < max(i["box"][2:]) < 40]
            send = [i for i in icons if not any(math.dist(i["box"], b) < 6 and b[2:] == i["box"][2:] for b in before)]
        if len(send) != 1:
            raise Unclear("Which of the icons sends the email?")
        self.last(send[0]["ref"])
        self.checks.clear()


def understood(step: str) -> Callable[[_Page], None] | None:
    """What this step means, or None."""
    def match(pattern: str) -> re.Match[str] | None:
        return re.fullmatch(pattern, step, re.IGNORECASE)

    def on(m: re.Match[str], do: Callable[[_Page, re.Match[str]], None]) -> Callable[[_Page], None]:
        return lambda p: do(p, m)
    text = r'"(?P<text>[^"]*)"'
    if m := match(rf"(?:enter|type|write|put|fill in)(?: the)?(?: [\w ]+?)? {text} (?:in|into)(?: the| a)? (?P<where>(?:(?! and ).)+?)(?: (?:text ?)?(?:field|box|input)s?)?"):
        return _filling(m["text"], m["where"], step)
    if m := match(rf"(?P<verb>click|check|tick|untick|uncheck)(?: on)? the {_ORDER} (?:checkbox|check box|box)"):
        return on(m, lambda p, m: p.tick(p.nth(m["nth"], [i for i in p.items if i["type"] == "checkbox"], "checkbox")["ref"], not m["verb"].lower().startswith("un")))
    if m := match(r"(?:select|choose|pick|set) (?P<n>-?\d+) (?:with|on|using) the slider") or match(r"(?:set|move|drag) the slider to (?P<n>-?\d+)"):
        return on(m, lambda p, m: p.slide(int(m["n"])))
    if m := match(r'(?:select|choose|pick) "?(?P<text>(?:(?! and )[^"])+?)"? (?:from|in) the (?:list|menu|drop-?down(?: (?:list|menu))?)'):
        return on(m, lambda p, m: p.choose(m["text"]))
    if m := match(rf"(?:highlight|mark|select) (?:all )?(?:the )?text in the {_ORDER} paragraph"):
        return on(m, lambda p, m: p.mark(p.nth(m["nth"], [i for i in p.items if i["tag"] == "p" and i["text"]], "paragraph")))
    if match(r"(?:expand|open|unfold) the (?:[\w ]+ )?menu(?: below)?"):
        return _Page.unfold
    if m := match(rf"{_PRESS} the (?:grid )?(?:coordinate|point)s? \((?P<x>-?\d+), ?(?P<y>-?\d+)\)"):
        return on(m, lambda p, m: p.coordinate(int(m["x"]), int(m["y"])))
    if m := match(r"(?:draw|create|make) a (?P<way>horizontal|vertical) line (?:that (?:runs|goes|passes) )?through the (?:dot|point|circle)"):
        return on(m, lambda p, m: p.through(m["way"].lower()))
    if match(r"(?:draw|create|make) a line that (?:bisects|halves|cuts) the angle(?: evenly)?(?: in(?:to)? (?:two|half|halves))?"):
        return _Page.bisect
    if m := match(r"(?:find|open) the (?:e-?mail|message) (?:by|from) (?P<who>(?:(?! and )[^,])+)"):
        return on(m, lambda p, m: p.open_mail(m["who"]))
    if m := match(r"forward (?:that e-?mail|the e-?mail|that message|it) to (?P<who>(?:(?! and )[^,])+)"):
        return on(m, lambda p, m: p.forward(m["who"]))
    if m := match(rf'{_PRESS}(?: the)?(?: (?:item|button|link|tab|entry))?(?: (?:labell?ed|named|called|with the text))? "(?P<text>[^"]+)"(?: (?:button|link|tab|item))?') \
            or match(rf"{_PRESS}(?: the)? (?P<text>submit|ok|okay|cancel|next|send|search|login|log in|save)(?: button)?"):
        return on(m, lambda p, m: p.last(p.named(m["text"])["ref"]))
    return None


def _filling(text: str, where: str, step: str) -> Callable[[_Page], None]:
    def work(p: _Page) -> None:
        fields, every = p.fields(), re.fullmatch(r"(both|all|every|each)(?: (?:of )?(?:the )?)?", where, re.IGNORECASE)
        if every:
            if every[1].lower() == "both" and len(fields) != 2 or not fields:
                raise Unclear(f"I see {len(fields)} text fields on the page. Which ones do you mean by \"{step}\"?")
            for f in fields:
                p.fill(f["ref"], text)
        elif where.lower() in ("text", "text field", "field", "box", "input"):
            if len(fields) != 1:
                raise Unclear(f"I see {len(fields)} text fields on the page. Which one do you mean?")
            p.fill(fields[0]["ref"], text)
        else:
            p.fill(p.field(where)["ref"], text)
    return work


def carry_out(request: str, call: Call) -> dict[str, Any]:
    """Do the request on the page, or raise ``Unclear`` with a question. Nothing is touched before every step is understood."""
    todo = [(s, understood(s)) for s in steps(request)]
    if not todo or (odd := next((s for s, do in todo if do is None), None)):
        raise Unclear(f"I don't know how to do this on a page: \"{odd if todo else request}\". Can you say it in simpler steps?")
    page = _Page(call)
    for step, do in todo:
        assert do is not None
        do(page)
        page.trace.append(f"did: {step}")
        if step is not todo[-1][0]:
            page.look()
    if page.before is not None and not page.answered():
        raise Unclear("I made the last press, but the page shows no reaction. Could you look whether it took it?")
    return {"status": "done", "reason": f"all {len(todo)} steps were made, and each was checked on the page before the last press", "trace": page.trace}
