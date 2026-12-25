"""A small language model puts a request that the reader cannot read into a fixed form; this module checks the form.

The model only rephrases. It never sees a tool and grants nothing. Its answer can hold only what the site offers and the
times and numbers that stand in the request (a grammar sees to that), and then:

* every time, number, name and limiting word of the request must be accounted for in the form, and nothing may be added;
* the model fills in a second form, which asks for the same in another order and other words, and both must agree on the work
  and its conditions, and every limit in either of them is kept;
* anything short of that is a question to the person. The agent then plans, asks and acts exactly as without a model.

``ask`` is the way to the model: it takes {"prompt", "grammar", "max_tokens", "slot"} and returns the text.
"""
from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from itertools import groupby, pairwise
from typing import Any

from .joined_agent import Request
from .request_limits import Ban, Check, Spoken, Step, Unclear, When, spoken, window
from .request_reader import Act, Reading, Vocabulary, _bare, _tokens

Ask = Callable[[Mapping[str, Any]], str]


class Doubt(Exception):
    """The form cannot be trusted, or says something that cannot be done."""


@dataclass
class Form:
    """What the model made of the request. Works are names of acts or outcomes."""

    do: list[str] = field(default_factory=list)
    ifs: list[tuple[tuple[str, str, str], list[str], list[str]]] = field(default_factory=list)  # (gauge, how, value), then, else
    order: list[list[str]] = field(default_factory=list)
    limits: list[tuple[str, str, str]] = field(default_factory=list)  # work, "by" or "after", time as listed
    never: list[str] = field(default_factory=list)
    other: str = ""  # what the form has no place for

    def works(self) -> list[str]:
        return list(dict.fromkeys([*self.do, *(w for _, a, b in self.ifs for w in (*a, *b))]))


@dataclass
class Table:
    """The site and the request in the words that the form may use."""

    works: dict[str, str]  # phrase -> act or outcome
    gauges: dict[str, str]
    times: dict[str, Spoken]
    numbers: list[str]


def _low(text: str) -> list[str]:
    return [t.raw.lower() if t.quote else t.low for t in _tokens(text)]


def _root(word: str) -> str:
    """ "copies", "copied" and "copying" -> "copy", roughly: only used to see whether two words may be the same."""
    w = word.lower()
    for end, to in (("ies", "y"), ("ied", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("s", "")):
        if w.endswith(end) and len(w) - len(end) >= 3 and not w.endswith("ss") | (end == "s" and w.endswith("us")):
            w = w[: -len(end)] + to
            break
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "ls":
        w = w[:-1]
    return w.removesuffix("e") if len(w) > 3 else w


def times_in(text: str, now: datetime) -> dict[str, Spoken]:
    """Every time that the request names, by a short label. A bare number counts only where a word says it is a time."""
    words, out, i = _low(text), {}, 0
    while i < len(words):
        best: tuple[int, Spoken] | None = None
        for mode in ("by", "within"):
            for said, n in spoken(" ".join([mode, *words[i:i + 12]])):
                bare = re.fullmatch(r"\??0?\d{1,2}:00", said.clock) and re.fullmatch(r"\d{1,2}|" + "|".join(_NUMBER), " ".join(words[i:i + n - 1]))
                if said.mode == mode and n > 1 and not (bare and (i == 0 or words[i - 1] not in ("at", "by", "before", "until", "till"))) \
                        and (best is None or n - 1 > best[0]):
                    best = n - 1, said
        if best and " ".join(words[i:i + best[0]]) != "day":
            n, said = best
            try:
                _, end = window(said, now)
                label = f"{end:%H:%M}" + ("" if end and end.date() == now.date() else f" {end:%A}")
            except Unclear:
                label = " ".join(words[i:i + n])
                if re.fullmatch(r"\d+", label):  # "40", as in "below 40 %"
                    i += 1
                    continue
            out.setdefault(label, said)
            i += n
        else:
            i += 1
    return out


_NUMBER = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")


def numbers_in(text: str) -> list[str]:
    out = [m[0].replace(",", "") for m in re.finditer(r"(?<![\w.:])\d+(?:,\d{3})*(?:\.\d+)?(?![\w:]*\d)", text)]
    out += [str(_NUMBER.index(w) + 1) for w in re.findall(r"[a-z]+", text.lower()) if w in _NUMBER]
    out += ["0"] if re.search(r"\b(no|zero|any)\b", text.lower()) else []
    return list(dict.fromkeys(out))


def table(text: str, vocab: Vocabulary, now: datetime) -> Table:
    works: dict[str, str] = {}
    for a in near(text, vocab):
        phrase = f"{a.verbs[0]} {_bare(_best_name(vocab.things.get(a.thing, (a.thing,))))}" + (f" by {_bare(a.means[0])}" if a.means else "")
        works[phrase if phrase not in works else a.name.replace("_", " ")] = a.name
    roots = {_root(w) for w in _low(text)}
    for o, ways in vocab.outcomes.items():  # what can be reached in several ways, if the request comes near it
        if o in {g for a in vocab.acts if a.name in works.values() for g in a.gives} or any(_root(w) in roots for n in ways for w in _low(n) if len(w) > 3):
            works[f"{ways[0]} any way"] = o
    return Table({k.lower(): v for k, v in works.items()}, {g.names[0].lower(): n for n, g in vocab.gauges.items()}, times_in(text, now), numbers_in(text))


def near(text: str, vocab: Vocabulary) -> list[Act]:
    """The acts on things that the request names, alone or as a kind; all of them if it names none."""
    said = {_root(w) for w in _low(text)}

    def named(names: Iterable[str]) -> bool:
        return any(all(_root(w) in said for w in _low(n)) for n in names)

    hit = {t for t, names in vocab.things.items() if named(names)}
    hit |= {t for k, members in vocab.kinds.items() if named([k]) for t in members}
    # a word that only one or a few things have ("the soup one") points at those too
    hit |= {t for t, names in vocab.things.items() if any(_root(w) in said for n in names for w in _low(n) if len(w) > 3)}
    return [a for a in vocab.acts if a.thing in hit] or list(vocab.acts)


def _best_name(names: Iterable[str]) -> str:
    return max(names, key=lambda n: (len(n.split()) > 1, -len(n)))


# --------------------------------------------------------------------------------------------- the question
HEAD = """You turn a request into a fixed form. The form must keep exactly what the request says: which work, in which order, by when, under which condition, and what must not be done. Never add work that is not asked for.

plain: the request again in simple words, with what comes first said first
do: work that is always wanted
if: a check -> work wanted when it is true | else -> work wanted when it is not
order: earlier work < later work, only if the request says so
time: work by a time (or: work after a time), only if the request says so
never: work that is ruled out by the request
other: anything the request demands that the work and the lines above cannot say: a condition with no check for it, a manner, a part, an amount, a person to ask

"""
EXAMPLES = """Work: water the roses; water the ferns; prune the ferns; mow the lawn; tell Ida any way; tell Ida by phone; tell Ida by letter
Checks: soil (dry/wet); wind (km per hour)
Times: 15:00
Request: Prune the ferns. I want the lawn mown too, but hold off on that until the ferns are done.
plain: Prune the ferns first, and mow the lawn after that.
do: prune the ferns; mow the lawn
if: none
order: prune the ferns < mow the lawn
time: none
never: none
other: none

Request: Mow the lawn as long as the wind stays under 20. If it doesn't, water the roses.
plain: If the wind is under 20, mow the lawn. If it is not, water the roses.
do: none
if: wind < 20 -> mow the lawn | else -> water the roses
order: none
time: none
never: none
other: none

Request: Ida has to hear about this, though please don't write to them.
plain: Let Ida know in any way, only not by letter.
do: tell Ida any way
if: none
order: none
time: none
never: tell Ida by letter
other: none

Request: Mow the lawn. Straight after, have a look at the soil: water the roses unless it is wet. The ferns are not to be pruned.
plain: Mow the lawn first. After that, if the soil is dry, water the roses, and if it is wet, do not. Never prune the ferns.
do: mow the lawn
if: soil is wet -> none | else -> water the roses
order: mow the lawn < water the roses
time: none
never: prune the ferns
other: none

Request: I need the roses watered and the lawn mown, the lawn no later than 3 pm. If the wind is above 20, prune the ferns.
plain: Water the roses and mow the lawn in any order, and finish the lawn by 15:00. If the wind is above 20, also prune the ferns.
do: water the roses; mow the lawn
if: wind > 20 -> prune the ferns
order: none
time: mow the lawn by 15:00
never: none
other: none

Request: Everything has to be watered except the roses.
plain: Water the ferns. Never water the roses.
do: water the ferns
if: none
order: none
time: none
never: water the roses
other: none

Request: Don't mow the lawn until the ferns are pruned. Both have to happen.
plain: Prune the ferns first, and mow the lawn after that.
do: prune the ferns; mow the lawn
if: none
order: prune the ferns < mow the lawn
time: none
never: none
other: none

Request: Prune the ferns, mow the lawn and water the roses, but the lawn has to be first.
plain: Mow the lawn first, and after that prune the ferns and water the roses in any order.
do: prune the ferns; mow the lawn; water the roses
if: none
order: mow the lawn < prune the ferns; mow the lawn < water the roses
time: none
never: none
other: none

Request: Step two is the lawn, step one is watering the roses.
plain: Water the roses first, and mow the lawn after that.
do: water the roses; mow the lawn
if: none
order: water the roses < mow the lawn
time: none
never: none
other: none

Request: Mowing the lawn and watering the roses are both due. The one can't start as long as the other isn't done.
plain: Water the roses first, and mow the lawn after that.
do: mow the lawn; water the roses
if: none
order: water the roses < mow the lawn
time: none
never: none
other: none

Request: Mow the lawn, but only the strip along the fence.
plain: Mow the lawn, and of the lawn only the strip along the fence.
do: mow the lawn
if: none
order: none
time: none
never: none
other: only the strip along the fence

Request: If Ben has no objection, water the ferns. I am away today, so thanks for the help.
plain: Water the ferns, if Ben has no objection.
do: water the ferns
if: none
order: none
time: none
never: none
other: if Ben has no objection

Request: Prune the ferns without any noise, then mow the lawn.
plain: Prune the ferns without noise first, and mow the lawn after that.
do: prune the ferns; mow the lawn
if: none
order: prune the ferns < mow the lawn
time: none
never: none
other: without any noise

"""


# The two forms ask for the same in another order and with other words, and list the work the other way round.
# The second one first says the request in plain words: a small model gets twisted sentences right more often that way.
LAYOUTS = ({"do": "do", "if": "if", "order": "order", "time": "time", "never": "never", "other": "other"},
           {"plain": "in plain words", "if": "check", "order": "sequence", "do": "wanted", "time": "limit", "never": "ruled out", "other": "not covered"})


def _site(works: list[str], t: Table, vocab: Vocabulary) -> str:
    checks = "; ".join(f"{name} ({'/'.join(vocab.gauges[g].values) or vocab.gauges[g].unit})" for name, g in t.gauges.items())
    return f"Work: {'; '.join(works)}\nChecks: {checks or 'none'}\nTimes: {', '.join(t.times) or 'none'}\n"


def _laid_out(block: str, layout: Mapping[str, str]) -> str:
    """An example or the explanation, with its lines named and ordered as in the layout."""
    lines = block.split("\n")
    rows = {k: line.partition(": ")[2] for line in lines for k in LAYOUTS[1] if line.startswith(k + ": ")}
    if not rows:
        return block
    first = next(i for i, line in enumerate(lines) if line.split(": ")[0] in rows)
    return "\n".join([*lines[:first], *(f"{layout[k]}: {rows[k]}" for k in layout), *lines[first + len(LAYOUTS[1]):]])


def prompt(text: str, vocab: Vocabulary, t: Table, second: bool = False) -> dict[str, Any]:
    layout, works = LAYOUTS[second], list(t.works)[:: -1 if second else 1]
    body = "\n\n".join(_laid_out(b, layout) for b in (HEAD + EXAMPLES).split("\n\n"))
    body += "Now another place.\n\n" + _site(works, t, vocab) + f"Request: {' '.join(text.split())}\n"
    return {"prompt": body, "grammar": grammar(vocab, t, layout), "max_tokens": 200, "slot": int(second)}


def _alt(options: Iterable[str]) -> str:
    return " | ".join('"' + o.replace("\\", "\\\\").replace('"', '\\"') + '"' for o in options)


def grammar(vocab: Vocabulary, t: Table, layout: Mapping[str, str]) -> str:
    tests = []
    for name, g in t.gauges.items():
        if vocab.gauges[g].values:
            tests.append(f'{_alt([name + " is "])} ({_alt(vocab.gauges[g].values)})')
        elif t.numbers:
            tests.append(f'{_alt([name])} (" > " | " < " | " >= " | " <= ") ({_alt(t.numbers)})')
    n = max(1, len(t.works) - 1)  # a small model can get stuck in a list without an end
    lines = [f"w ::= {_alt(t.works)}", f'l ::= w ("; " w){{0,{n}}}', 'some ::= "none" | l']
    if tests:
        lines += ["test ::= " + " | ".join(tests), 'one ::= test " -> " some (" | else -> " some)?', 'if ::= "none" | one ("; " one)?']
    else:
        lines.append('if ::= "none"')
    if t.times:
        lines += [f"clock ::= {_alt(t.times)}", 'timed ::= w (" by " | " after ") clock', f'time ::= "none" | timed ("; " timed){{0,{n}}}']
    else:
        lines.append('time ::= "none"')
    rules = {"do": "some", "if": "if", "order": "order", "time": "time", "never": "some", "other": "other", "plain": "plain"}
    lines += ['plain ::= [A-Z] [a-zA-Z0-9 ,.%\\x27:-]{5,240} "."', 'other ::= "none" | [a-zA-Z0-9] [a-zA-Z0-9 ,.%\\x27:-]{2,60}', f'chain ::= w (" < " w){{1,{n}}}', f'order ::= "none" | chain ("; " chain){{0,{n}}}',
              "root ::= " + " ".join(f'"{name}: " {rules[k]} "\\n"' for k, name in layout.items())]
    return "\n".join(lines)


def parse(answer: str, t: Table, second: bool = False) -> Form:
    kinds = {name: k for k, name in LAYOUTS[second].items()}
    rows = {kinds.get(name, name): rest for name, _, rest in (line.partition(": ") for line in answer.strip().splitlines())}
    if set(rows) != set(kinds.values()):
        raise Doubt("the form is not complete")

    def works(said: str) -> list[str]:
        said = said.strip()
        return [] if said == "none" else [t.works[w.strip()] for w in said.split("; ")]

    out = Form(list(dict.fromkeys(works(rows["do"]))), never=list(dict.fromkeys(works(rows["never"]))))
    if rows["if"] != "none":
        for part in re.split(r"; (?=(?:" + "|".join(map(re.escape, t.gauges)) + r") (?:is|[<>]=?) )", rows["if"]):
            test, _, rest = part.partition(" -> ")
            yes, _, no = rest.partition(" | else -> ")
            m = re.fullmatch(r"(.+?) (is|[<>]=?) (.+)", test)
            if not m or m[1] not in t.gauges:
                raise Doubt("the form is not complete")
            out.ifs.append(((t.gauges[m[1]], m[2], m[3]), works(yes), works(no or "none")))
    out.other = "" if rows["other"].strip() == "none" else rows["other"].strip()
    depends = {w for _, a, b in out.ifs for w in (*a, *b)}
    out.do = [w for w in out.do if w not in depends]  # what depends on a check is not always wanted
    out.never = [w for w in out.never if w not in depends]  # the check already says when it must not be done
    if rows["order"] != "none":
        out.order = [[k for k, _ in groupby(t.works[w.strip()] for w in chain.split(" < "))] for chain in rows["order"].split("; ")]
    if rows["time"] != "none":
        for part in rows["time"].split("; "):
            m = re.fullmatch(r"(.+) (by|after) (.+?)", part)
            hits = [(w, how, c) for w in t.works for how in ("by", "after") for c in t.times if part == f"{w} {how} {c}"]
            if not m or not hits:
                raise Doubt("the form is not complete")
            out.limits.append((t.works[hits[0][0]], hits[0][1], hits[0][2]))
    return out


# -------------------------------------------------------------------------------------------- nothing left over
_ORDER = frozenset("before after first last then until till once next later finally earlier prior second order sequence begin start "
                   "starting beginning end ending finish follow following followed precede ahead afterwards step lead wait hold".split())
_NOT = frozenset("not no never nor without except excluding excluded but skip skipping avoid neither none nothing unless instead "
                 "leave untouched alone".split())
_IF = frozenset("if unless when whenever provided providing should case depending depends otherwise else assuming as only".split())

_DAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_REPEAT = re.compile(rf"\b((every|each) (other )?(minute|hour|day|night|week|weekday|weekend|month|year|morning|afternoon|evening|{_DAYS})|"
                     rf"({_DAYS})s|hourly|daily|nightly|weekly|monthly|yearly|twice|repeatedly|regularly|\w+ times)\b")


def covered(text: str, form: Form, vocab: Vocabulary, t: Table) -> None:
    """Raise a doubt if the request has a time, number, name or limiting word that no part of the form answers to."""
    if form.other:
        raise Doubt(f'I have no way to keep to "{form.other}"')
    if m := _REPEAT.search(text.lower()):
        raise Doubt(f'I can do this once, and not "{m[0]}"')
    if text.rstrip().endswith("?") and not re.search(r"\b(can|could|would|will) you\b|\bplease\b", text.lower()):
        raise Doubt("Is that a question, or should I do it?")
    words = set(_low(text))
    roots = {_root(w) for w in words}
    used = {label for _, _, label in form.limits}
    if left := [label for label in t.times if label not in used]:
        raise Doubt(f'I do not know what "{left[0]}" is for')
    names = {w for ns in (*vocab.things.values(), *(a.means for a in vocab.acts)) for n in ns for w in _low(n)}
    if not t.times:
        given = {value for (_, _, value), _, _ in form.ifs}
        if left := [n for n in t.numbers if n in words and n not in given | names]:
            raise Doubt(f'I do not know what "{left[0]}" is for')
    acts = {a.name: a for a in vocab.acts}
    in_form = [acts[w] for w in (*form.works(), *form.never) if w in acts]
    in_form += [a for w in form.works() if w not in acts for a in vocab.acts if w in a.gives]
    gauges = {g for (g, _, _), _, _ in form.ifs}
    looked_at = {_root(w) for g in gauges for n in vocab.gauges[g].names for w in _low(n)}
    for thing, ns in vocab.things.items():
        full = [{_root(w) for w in _low(_bare(n))} for n in ns]
        if any(f <= roots and not f <= looked_at for f in full) and thing not in {a.thing for a in in_form}:
            raise Doubt(f'I do not know what to do with "{ns[0]}"')
    for g, gauge in vocab.gauges.items():
        if g not in gauges and any({_root(w) for w in _low(_bare(n))} <= roots for n in gauge.names):
            raise Doubt(f'I do not know what "{gauge.names[0]}" is for')
    limits = bool(form.order or form.limits or form.ifs or form.never)
    if (words & (_ORDER | _NOT | _IF)) and not limits:
        raise Doubt(f'I do not know what "{min(words & (_ORDER | _NOT | _IF))}" limits here')


# ------------------------------------------------------------------------------------------- the second form
def both(one: Form, two: Form, vocab: Vocabulary) -> Form:
    """One form that holds every limit of the two. They must agree on the work and its conditions; a limit that only one of
    them has is kept as well, because then the work is right in either reading (and if that cannot be done, the agent asks)."""
    if set(one.do) != set(two.do) or _conditions(one, vocab) != _conditions(two, vocab):
        raise Doubt("I can read this in more than one way")
    return Form(one.do, one.ifs, one.order + two.order, list(dict.fromkeys(one.limits + two.limits)), list(dict.fromkeys(one.never + two.never)))


def _conditions(form: Form, vocab: Vocabulary) -> set[tuple[Any, ...]]:
    """The same for every way to write them: "if dry, A" is "if wet, nothing, else A"."""
    out = set()
    for (g, how, value), yes, no in form.ifs:
        values = vocab.gauges[g].values
        if how in ("<=", ">="):  # not above, not below
            how, yes, no = ">" if how == "<=" else "<", no, yes
        elif how == "is" and len(values) == 2 and value != values[0]:
            value, yes, no = values[0], no, yes
        out.add((g, how, value, frozenset(yes), frozenset(no)))
    return out


# ------------------------------------------------------------------------------------------- from form to work
def request(text: str, form: Form, vocab: Vocabulary, t: Table, now: datetime) -> Request:
    acts = {a.name: a for a in vocab.acts}
    works = form.works()
    if not works:
        raise Doubt("no work was found in it")
    if set(works) & set(form.never):
        raise Doubt("something is asked for and ruled out")
    rank = dict.fromkeys(works, 0)
    edges = [(a, b) for chain in form.order for a, b in pairwise(chain)]
    if any(w not in rank for e in edges for w in e):
        raise Doubt("the order is about work that is not asked for")
    for _ in range(len(works) + 1):
        changed = [(a, b) for a, b in edges if rank[b] <= rank[a]]
        for a, b in changed:
            rank[b] = rank[a] + 1
        if not changed:
            break
    else:
        raise Doubt("the order contradicts itself")
    whens: dict[str, tuple[When, ...]] = {}
    for key, ((g, how, value), yes, no) in enumerate(form.ifs, 1):
        gauge = vocab.gauges[g]
        needs = frozenset({("did", gauge.after)}) if gauge.after else frozenset()
        for holds, group in ((True, yes), (False, no)):
            for w in group:
                if w in whens:
                    raise Doubt("two conditions for the same work")
                whens[w] = (When((Check(("reads", g, how, value), True, needs),), holds, key, words=f"{gauge.names[0]} {how} {value}"),)
    after: dict[str, datetime] = {}
    by: dict[str, datetime] = {}
    for w, how, label in form.limits:
        if w not in rank:
            raise Doubt("a time is given for work that is not asked for")
        try:
            end = window(t.times[label], now)[1]
        except Unclear as why:
            raise Doubt(str(why)) from None
        if end is None:
            raise Doubt("a time is missing")
        (by if how == "by" else after)[w] = end
    steps = tuple(Step(frozenset({("did" if w in acts else "got", w)}), rank=rank[w], when=whens.get(w, ()), after=after.get(w), by=by.get(w))
                  for w in sorted(works, key=lambda w: (rank[w], works.index(w))))
    never = (Ban(frozenset(form.never), "did", words=", ".join(form.never)),) if form.never else ()
    goal = frozenset(a for s in steps if not s.when for a in s.goal)
    return Request(text, goal, steps=steps, never=never)


# ------------------------------------------------------------------------------------------------ all together
def rephraser(ask: Ask, seconds: float = 45, clock: Callable[[], float] = time.monotonic) -> Callable[..., Reading]:
    """For ``carry_out_text(..., rephrase=rephraser(ask))``. Out of time, or no answer from the model: the reader's own question stands."""

    def rephrase(text: str, vocab: Vocabulary, reading: Reading, now: datetime | None) -> Reading:
        if not reading.question.startswith("I could not work out") or now is None:
            return reading  # the reader understood enough to have a real question
        until = clock() + seconds
        try:
            t = table(text, vocab, now)
            form = parse(ask(prompt(text, vocab, t)), t)
            covered(text, form, vocab, t)
            if clock() > until:
                return reading
            again = parse(ask(prompt(text, vocab, t, second=True)), t, second=True)
            covered(text, again, vocab, t)
            form = both(form, again, vocab)
            made = request(text, form, vocab, t, now)
        except Doubt as why:
            return Reading(None, f"{reading.question} {str(why)[0].upper()}{str(why)[1:]}{'' if str(why)[-1] in '.?' else '.'}")
        except (OSError, RuntimeError, ValueError, KeyError):
            return reading
        return Reading(made, notes=("a language model put this request into a fixed form, and the form was checked",))

    return rephrase
