"""Jobs on a web page in anybody's words, with a model's help. ``page_work`` does by rules what it understands; this is for the rest.

The model sees the request and what stands on the page, and says which thing gets which value. It touches nothing. Rules check its plan: every thing exists, every value comes from the
request, nothing the request names is left out, and a second reading of the page in another order gives the same plan. Then each step is made and checked on the page as in ``page_work``.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from .model_help import LANGUAGE, TEXT, Helper, form, rows
from .page_work import Call, Item, _Page, middle, steps, understood
from .page_work import carry_out as by_rules
from .pilot import Unclear

ROUNDS = 4
PLAN = form(steps=rows(form(do={"type": "string", "enum": ["fill", "choose", "tick", "untick", "press"]}, thing={"type": "integer"}, value=TEXT), 12),
            finished={"type": "boolean"}, not_offered=TEXT, unclear=TEXT)
_NUMBERS = {w: str(n) for n, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"])}
_PLACED = re.compile(r"\b(first|second|third|fourth|fifth|last|next|previous|top|bottom|above|below|under|\d+(st|nd|rd|th))\b", re.IGNORECASE)
_PLAIN = {"click", "press", "button", "icon", "link", "image", "page", "site", "form", "field", "list", "menu", "option", "enable", "disable", "select", "choose", "pick", "check", "tick", "mark", "find", "show", "look", "open", "close", "view", "display", "order", "book", "make", "want", "need", "like", "please", "could", "would", "then", "from", "with", "using", "into", "onto", "that", "this", "them", "some", "more", "have", "give", "take", "turn", "sort", "filter", "filters", "results", "search", "enter", "type", "fill", "submit", "first", "second", "third", "last", "next", "play", "start", "stop", "apply", "done", "finish", "read", "rated", "only", "also", "just", "both", "each", "every", "than", "over", "under", "about"}
_PLAIN |= {"january", "february", "march", "april", "june", "july", "august", "september", "october", "november", "december"}  # a page may show a date in figures
_SMALL = {"i", "i'd", "i'm", "i'll", "i've"}


def _name(item: Item, items: list[Item]) -> str:
    """What the page calls this thing: its label, its own words, or the words just before it in the same row or right above it."""
    if own := (item.get("name") or "").strip() or item["text"].strip() or (str(item["value"]) if item["type"] in ("submit", "button") else ""):
        return " ".join(own.split())[:80]
    inside = [i["text"].strip() for i in items if i is not item and i["text"].strip() and _within(i["box"], item["box"])]
    if inside:
        return " ".join(inside)[:80]
    x, y = item["box"][0], middle(item)[1]
    near = [(abs(middle(i)[1] - y) * 2 + abs(x - i["box"][0] - i["box"][2]), i["text"].strip()) for i in items
            if i["text"].strip() and (abs(middle(i)[1] - y) < 14 and i["box"][0] < x or 0 <= item["box"][1] - i["box"][1] - i["box"][3] < 25 and abs(i["box"][0] - x) < 60)]
    return min(near)[1][:80] if near else str(item.get("hint") or "")[:80]


def _within(a: list[int], b: list[int]) -> bool:
    return b[0] <= a[0] and b[1] <= a[1] and a[0] + a[2] <= b[0] + b[2] and a[1] + a[3] <= b[1] + b[3]


def _kind(item: Item) -> str:
    """fill, choose, tick or press; empty for what is only there to be read."""
    if item["tag"] == "select":
        return "choose"
    if item["tag"] == "textarea" or item["tag"] == "input" and item["type"] in (None, "text", "password", "email", "search", "tel", "url", "number", "date", "range"):
        return "fill"
    if item["tag"] == "input" and item["type"] in ("checkbox", "radio"):
        return "tick"
    if item["tag"] in ("button", "a", "summary") or item["tag"] == "input" and item["type"] in ("submit", "button", "image") or item.get("pressable") and item["tag"] != "label":
        return "press"
    return ""


def _row(item: Item, items: list[Item]) -> str:
    """The other words in the same row, which tell apart buttons with the same name."""
    y = middle(item)[1]
    return " ".join(i["text"].strip() for i in items if i is not item and i["text"].strip() and not _kind(i) and abs(middle(i)[1] - y) < max(10, item["box"][3] / 2))[:90]


def listing(items: list[Item], backwards: bool = False) -> str:
    out, names = [], [(_kind(i), _name(i, items)) for i in items]
    for i, (kind, name) in zip(items, names, strict=True):
        if not kind:
            if i["text"].strip():
                out.append(f"    text: {' '.join(i['text'].split())[:160]}")
            continue
        now = f", options: {' | '.join(i['options'][:40])}, now {i['chosen']!r}" if kind == "choose" else f", {'ticked' if i['checked'] else 'not ticked'}" if kind == "tick" else \
            f", now {i['value']!r}" + (f", a slider from {i['range'][0]} to {i['range'][1]}" if i.get("range") else " (a date)" if i["type"] == "date" else "") if kind == "fill" else ""
        beside = f", beside: {_row(i, items)}" if names.count((kind, name)) > 1 or not name else ""
        sort = {"a": " (link)", "img": " (image)", "svg": " (image)", "tr": " (row)", "li": " (entry)"}.get(i["tag"], "") if kind == "press" else ""
        out.append(f"{i['ref']}. {kind}{sort}: {name or 'without a name'}{now}{beside}")
    return "\n".join(reversed(out) if backwards else out)


def _words(text: str) -> set[str]:
    return {_NUMBERS.get(w, w) for w in re.findall(r"[a-z0-9]+(?:\.\d+)?", text.lower().replace("'", ""))}


def _in_words(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime(" %B %b %d %Y ") + str(int(iso[-2:]))


def _date(value: str) -> str:
    plain = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", value).replace(",", "")
    for way in ("%Y-%m-%d", "%B %d %Y", "%d %B %Y", "%b %d %Y", "%d %b %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(plain, way).date().isoformat()
        except ValueError:
            continue
    return ""


def named_in(request: str) -> list[str]:
    """What a request says so exactly that it must turn up in the plan: quotes, numbers, and names with a capital letter inside a sentence."""
    exact = [a or b for a, b in re.findall(r'"([^"]+)"|(?<!\w)\'([^\']+)\'(?!\w)', request)]
    rest = re.sub(r'"[^"]+"|(?<!\w)\'[^\']+\'(?!\w)', " ", request)
    exact += re.findall(r"\d+(?:[.:/-]\d+)*", rest)
    exact += [w for w in re.findall(r"(?<![.!?:]\s)(?<!^)\b[A-Z][\w'-]*", rest) if w.lower() not in _SMALL]
    exact += [w for w in re.findall(r"[a-z]+", rest.lower()) if w in _NUMBERS and w != "one"]
    return exact


def wrong_with(plan: dict[str, Any], request: str, items: list[Item], before: str) -> str:
    """Why a plan can't be right, or nothing."""
    by_ref, used = {i["ref"]: i for i in items}, before
    asked = _words(request)
    for s in plan["steps"]:
        item = by_ref.get(s["thing"])
        if item is None or not _kind(item):
            return f"there is nothing numbered {s['thing']} to operate"
        kind, name = _kind(item), _name(item, items)
        if {"untick": "tick"}.get(s["do"], s["do"]) != kind:
            return f"{s['thing']} is for: {kind}"
        if kind in ("press", "tick") and _words(s["value"]) - _words(f"{name} {_row(item, items)} {request if kind == 'press' else ''}") - {"yes", "true", "on", "x"}:
            return f"{s['thing']} is called {name!r}, not {s['value']!r}"
        if kind == "choose" and s["value"] not in item["options"]:
            return f"{s['thing']} has no option {s['value']!r}"
        if kind == "fill" and not s["value"].strip():
            return f"no value for {s['thing']}"
        if kind == "fill" and (item["type"] == "date" and not _date(s["value"]) or item["type"] != "date" and _words(s["value"]) - asked):
            return f"the request does not say {s['value']!r}"
        used += f" {s['value'] if kind in ('fill', 'choose') else ''} {name} {_row(item, items) if kind in ('press', 'tick') else ''}"
        if item["type"] == "date":
            used += _in_words(_date(s["value"]))
    if plan["finished"]:
        for i in items:  # what stands there already counts, if the plan does not change it
            if _kind(i) in ("fill", "choose") and i["ref"] not in [s["thing"] for s in plan["steps"]]:
                used += f" {i['chosen'] if i['tag'] == 'select' else i['value']}" + (_in_words(i["value"]) if i["type"] == "date" and i["value"] else "")
        have = _words(used)
        for said in named_in(request):
            if not all(w in have or any(w in h for h in have if len(w) > 2 or w.isdigit() and re.fullmatch(rf"{w}[a-z]+", h)) for w in _words(re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", said))):
                return f"the plan does nothing about {said!r}"
    return ""


def unmet(request: str, seen: str) -> list[str]:
    """Words of the request that neither the page nor the steps ever showed. They may be the person's name for something, or a wish that was not met: only the person can tell."""
    plain = re.sub(r"\bto (?:see|show|start|open|view|load|expand|copy|read|hear|get|find|play)\b[^.,]*|\b(?:go to|on) (?:the|a|my|this) [\w ]+?(?=[,.]| and | to |$)", " ", request.lower())
    have = _words(seen)
    return [w for w in dict.fromkeys(re.findall(r"[a-z]{4,}", plain)) if w not in _PLAIN and not any(h.startswith(w[:4]) or len(h) == 1 and h == w[0] for h in have)]


def _needed(plan: dict[str, Any], items: list[Item]) -> dict[str, Any]:
    """The plan without what is already so, and only up to a thing that is not there yet."""
    by_ref, steps = {i["ref"]: i for i in items}, list[dict[str, Any]]()
    for s in plan["steps"]:
        item = by_ref.get(s["thing"])
        if item is None and steps:
            return {**plan, "steps": steps, "finished": False}
        if item is not None and (s["do"] == "choose" and s["value"] == item["chosen"] or s["do"] == "fill" and s["value"] == item["value"] and s["value"]
                                 or s["do"] in ("tick", "untick") and item["checked"] is (s["do"] == "tick")):
            continue
        steps.append(s)
    return {**plan, "steps": steps}


def _agreed(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any] | None:
    """What both readings want. If one of them has to see the page again anyway, the first steps that both have are enough. None if they differ."""
    one, two = ([(s["do"], s["thing"], s["value"].strip().lower() if s["do"] in ("fill", "choose") else "") for s in p["steps"]] for p in (a, b))
    if sorted(one) == sorted(two) and [s for s in one if s[0] == "press"] == [s for s in two if s[0] == "press"]:
        return {**a, "finished": a["finished"] and b["finished"]}
    if a["finished"] and b["finished"]:
        return None
    first = next(n for n, s in enumerate([*one, None]) if s not in two)
    first = min(first, next((n + 1 for n, s in enumerate(one) if s[0] == "press"), len(one)))  # not past a press, after which everything may look different
    return {**a, "steps": a["steps"][:first], "finished": False} if first else None


class _Helped(_Page):
    def make(self, step: dict[str, Any], item: Item, final: bool) -> None:
        ref, do, value = item["ref"], step["do"], step["value"].strip()
        if do == "press":
            self.last(ref)  # every press may turn out to have been the last one
            if not final:
                self.checks.clear()  # new things may stand there now
        elif do in ("tick", "untick"):
            self.tick(ref, do == "tick")
        elif do == "choose":
            def there(items: list[Item]) -> bool:
                return any(i["ref"] == ref and i["chosen"] == value for i in items)
            self.act("select", ref=ref, option=value)
            self.until(there, f"\"{value}\" is chosen in the list")
            self.checks.append(there)
        elif item["type"] == "date":
            self.day(item, _date(value))
        elif item.get("range"):
            self.range(item, float(re.sub(r"[^\d.-]", "", value) or "nan"))
        else:
            self.fill(ref, value)

    def day(self, item: Item, iso: str) -> None:
        def there(items: list[Item]) -> bool:
            return any(i["ref"] == item["ref"] and i["value"] == iso for i in items)
        year, month, day = iso.split("-")
        self.act("click", ref=item["ref"])
        for key in ("ArrowLeft", "ArrowLeft"):  # to the first of the three parts, which is the month in this browser; it is read back below
            self.act("press", key=key)
        self.act("type", text=month + day + year)
        if not there(self.look()):
            raise Unclear("The date field does not take the date as I type it. Could you enter it?")
        self.checks.append(there)

    def range(self, item: Item, target: float) -> None:
        ref, (low, high, step) = item["ref"], item["range"]

        def value(items: list[Item]) -> float:
            return next((float(i["value"]) for i in items if i["ref"] == ref), float("nan"))
        if not low <= target <= high:
            raise Unclear(f"The slider goes from {low} to {high}. Is {target:g} right?")
        x, y, w, h = item["box"]
        self.act("click", x=x + 8 + (w - 16) * (target - low) / (high - low), y=y + h / 2)
        for _ in range(3):
            away = round((target - value(self.look())) / step)
            if away == 0 and value(self.items) == target:
                self.checks.append(lambda items: value(items) == target)
                return
            for _ in range(min(20, abs(away))):
                self.act("press", key="ArrowRight" if away > 0 else "ArrowLeft")
        raise Unclear(f"I can't get the slider to {target:g}. Is that a value it can have?")


def _told(step: dict[str, Any], items: list[Item]) -> str:
    item = next((i for i in items if i["ref"] == step["thing"]), None)
    return "" if item is None else f"{step['do']} \"{_name(item, items)}\"" + (f": {step['value']}" if step["do"] in ("fill", "choose") else "")


def _ask(helper: Helper, request: str, items: list[Item], done: list[str], backwards: bool, note: str) -> dict[str, Any]:
    turned = backwards and not _PLACED.search(request)  # the first of something is hard to find from behind
    order = "from the bottom of the page to the top" if turned else "from top to bottom"
    so_far = "Already done, in this order: " + "; ".join(done) + ". If that completes the job, give no steps and finished true.\n\n" if done else ""
    return helper.ask(LANGUAGE, f"What stands on a web page, {order}. Things with a number can be operated:\n\n{listing(items, turned)}\n\nA person asks: {request}\n\n{so_far}"
                      "Give the steps on this page that do exactly what the person asks, in order, and nothing they do not ask for. Each step names the number of the thing, only numbers that stand here. fill: the value as the "
                      "person says it, for a date as YYYY-MM-DD. choose: one option, copied exactly. tick, untick and press: leave the value empty. Leave out what is already as asked. The last step "
                      "is normally the press that completes the job. finished: true if the person has all they asked for once these steps are made, false only if things that do not stand here yet have to be operated after them. not_offered: "
                      "what the person wants that this page has no way to give or choose, or empty. unclear: empty, "
                      f"or what the person has to say before this can be done.{note}", PLAN, 700)


def carry_out(request: str, call: Call, helper: Helper) -> dict[str, Any]:
    page, done = _Helped(call), list[str]()
    used = shown = ""
    for _ in range(ROUNDS):
        items, note, why = page.look(), "", ""
        shown += " " + listing(items)
        for _ in range(2):
            plan = _needed(_ask(helper, request, items, done, False, note), items)
            if plan["unclear"].strip():
                raise Unclear(plan["unclear"].strip()[:300])
            if plan["not_offered"].strip() and (plan["finished"] or not plan["steps"]):  # else it may turn up later
                raise Unclear(f"I see no way on this page to do this part: {plan['not_offered'].strip()[:200]}. Shall I go on without it?")
            again = bool(done) and all(_told(s, items) in done for s in plan["steps"])  # nothing new; never the same press a second time
            if again and plan["not_offered"].strip():
                raise Unclear(f"I made {len(done)} steps, but I see no way on this page to do the rest: {plan['not_offered'].strip()[:200]}. Could you do that part?")
            if again:
                why = "" if plan["finished"] else "these steps are made already. If something the person asked for is still open, give the steps for it, or say in not_offered what the page has no way to do"
                plan = {**plan, "steps": []}
            else:
                why = wrong_with(plan, request, items, used) or ("" if plan["steps"] else "it has no steps")
            if not why:
                break
            note = f"\n\nAn earlier answer was wrong: {why}."
        if why:
            raise Unclear(f"I am not sure how to do this on the page: {why}. Can you say it in other words?")
        if plan["steps"]:
            both = _agreed(plan, _needed(_ask(helper, request, items, done, True, ""), items))
            if both is None:
                raise Unclear("I can read your request in two ways on this page. Can you say it more exactly?")
            plan = both
        elif (other := _needed(_ask(helper, request, items, done, True, ""), items))["not_offered"].strip() or not other["finished"] or any(_told(s, items) not in done for s in other["steps"]):
            raise Unclear("I am not sure that everything you asked for is done. Could you look at the page?")
        for n, step in enumerate(plan["steps"]):
            was = next(i for i in items if i["ref"] == step["thing"])
            alike = [i for i in page.items if (i["tag"], i["type"], _name(i, page.items)) == (was["tag"], was["type"], _name(was, items))]
            now = next((i for i in alike if i["ref"] == was["ref"]), alike[0] if len(alike) == 1 else None)
            if now is None:
                raise Unclear(f"\"{_name(was, items)}\" is no longer where it was on the page. Could you look at it?")
            page.make(step, now, plan["finished"] and n == len(plan["steps"]) - 1)
            what = _told(step, items)
            used += f" {step['value']} {_name(was, items)} {_row(was, items)}"
            done.append(what)
            page.trace.append(f"did: {what}")
            if not (plan["finished"] and n == len(plan["steps"]) - 1):
                page.look()
        if plan["finished"]:
            if page.before is not None and not page.answered():
                raise Unclear("I made the last press, but the page shows no reaction. Could you look whether it took it?")
            if page.before is None and not all(c(page.look()) for c in page.checks):
                raise Unclear("Something I had set has changed again. Could you look at the page?")
            missing = unmet(request, shown + used)
            return {"status": "done", "trace": page.trace, "reason": f"all {len(done)} steps were made, and each was checked on the page"
                    + (f". The page said nothing about \"{' '.join(missing)}\", so please look at that part yourself" if missing else "")}
    raise Unclear("I am not through after several rounds on this page. Could you look at how far it is?")


def work(request: str, call: Call, helper: Helper) -> dict[str, Any]:
    """By rules if they understand every step, else with help. Once something on the page was touched there is no second way."""
    touched = False

    def watched(need: str, **args: Any) -> Any:
        nonlocal touched
        touched |= need not in ("look", "screenshot")
        return call(need, **args)
    if all(understood(s) for s in steps(request)):
        try:
            return by_rules(request, watched)
        except Unclear:
            if touched:
                raise
    return carry_out(request, watched, helper)
