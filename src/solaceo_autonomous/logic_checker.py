"""An independent second reading of three kinds of logic puzzle, to catch wrong answers Solaceo cannot see.

Solaceo's own route has a model translate the puzzle and an exact solver finish it. A miscopied fact
gives a confident wrong answer, and the solver cannot tell. This checker shares neither step: it reads
the original text with fixed English patterns and has its own small solvers. It never sees the
model's translation, only the final answer.

* ``theory``: facts and if-then rules, answer true, false or unknown (ProofWriter style);
* ``ordering``: three to seven objects in a fixed order, answer an option letter;
* ``liars``: who tells the truth, answer Yes or No.

``check_*`` returns ``check``: ``passed``, ``failed`` or ``not_checked``, as ``confidence.decide`` expects.
Reading is all or nothing: one sentence that does not fit a pattern means ``not_checked``, because a
skipped fact could change the answer. Standard library only, deterministic, no model calls.
"""
from __future__ import annotations

import re
from itertools import permutations
from typing import Any

SCHEMA_VERSION = "solaceo-logic-check-v1"


class Unread(ValueError):
    """A sentence no pattern covers, or a puzzle with no single answer."""


def _verdict(solve: Any, args: tuple, answer: str) -> dict[str, Any]:
    out: dict[str, Any] = {"schema": SCHEMA_VERSION, "check": "not_checked", "text_gives": None}
    try:
        found = solve(*args)
    except Unread as problem:
        return {**out, "reason": str(problem)}
    same = found.lower() == str(answer).strip().lower()
    return {**out, "check": "passed" if same else "failed", "text_gives": found,
            "reason": "text_gives_this_answer" if same else "text_gives_another_answer"}


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s.strip()]


# ------------------------------------------------------------------------------ facts and rules
ANYONE = {"someone", "something", "somebody", "anyone", "anything"}
BACK = {"they", "it", "he", "she"}
Literal = tuple[bool, str, tuple[str, ...]]  # is it asserted, the property or verb, who


def _who(text: str, last: str | None) -> str:
    name = re.sub(r"^(?:the|a|an) ", "", text.strip().lower())
    if name in ANYONE:
        return "?"
    if name in BACK:
        if last is None:
            raise Unread("pronoun_without_a_subject")
        return last
    if not re.fullmatch(r"[a-z]+(?: [a-z]+)?", name):
        raise Unread("unread_sentence")
    return name


SUBJECT = r"(?P<who>(?:the )?[a-z]+(?: [a-z]+)??)"
CLAUSES = (
    re.compile(SUBJECT + r" (?:is|are) (?P<no>not )?(?P<what>[a-z]+)"),
    re.compile(SUBJECT + r" (?:does|do) (?P<no>not )(?P<verb>[a-z]+) (?P<whom>the [a-z]+(?: [a-z]+)?|[a-z]+)"),
    re.compile(SUBJECT + r" (?P<no>(?!))?(?P<verb>[a-z]+) (?P<whom>the [a-z]+(?: [a-z]+)?|it|them)"),
)


def _clause(text: str, last: str | None) -> tuple[Literal, str]:
    text = text.strip().lower()
    if last is not None and (short := re.fullmatch(r"(not )?([a-z]+)", text)):  # "... is blue and not quiet"
        return (not short.group(1), short.group(2), (last,)), last
    for pattern in CLAUSES:
        if match := pattern.fullmatch(text):
            part = match.groupdict()
            who = _who(part["who"], last)
            if part.get("what"):
                return (not part["no"], part["what"], (who,)), who
            verb = part["verb"] if part["no"] else re.sub(r"s$", "", part["verb"])
            whom = part["whom"]
            return (not part["no"], verb, (who, _who(whom, last))), who
    raise Unread("unread_sentence")


def _conditions(text: str) -> tuple[list[Literal], str]:
    found, last = [], None
    for part in re.split(r"\s*,\s*(?:and )?|\s+and\s+", text):
        literal, last = _clause(part, last)
        found.append(literal)
    return found, str(last)


def _read_theory(theory: str) -> tuple[set[Literal], list[tuple[list[Literal], list[Literal]]]]:
    facts: set[Literal] = set()
    rules = []
    for sentence in _sentences(theory):
        text = sentence.rstrip(".").lower()
        if match := re.fullmatch(r"if (.+?),? then (.+)", text):
            body, last = _conditions(match.group(1))
            if any("?" in who for _, _, who in body):
                last = "?"
            literal, _ = _clause(match.group(2), last)
            rules.append((body, [literal]))
        elif match := re.fullmatch(r"(?:all )?([a-z]+(?:(?:, | and |, and )[a-z]+)*) (?:people|things) are (not )?([a-z]+)", text):
            words = re.split(r", and |, | and ", match.group(1))
            rules.append(([(True, w, ("?",)) for w in words], [(not match.group(2), match.group(3), ("?",))]))
        else:
            literal, _ = _clause(text, None)
            if "?" in literal[2]:
                raise Unread("unread_sentence")
            facts.add(literal)
    return facts, rules


def solve_theory(theory: str, statement: str) -> str:
    """true if the statement follows, false if its opposite does, unknown if neither."""
    facts, rules = _read_theory(theory)
    asked, _ = _clause(statement.strip().rstrip("."), None)
    known = set(facts)
    people = {p for _, _, who in known | {asked} for p in who}
    people |= {p for body, head in rules for _, _, who in body + head for p in who if p != "?"}

    def put(literal: Literal, person: str) -> Literal:
        return literal[0], literal[1], tuple(person if p == "?" else p for p in literal[2])

    size = -1
    while len(known) != size:
        size = len(known)
        for body, head in rules:
            for person in people:
                if all(put(part, person) in known for part in body):
                    known.update(put(part, person) for part in head)
    opposite = (not asked[0], asked[1], asked[2])
    if asked in known and opposite in known:
        raise Unread("text_contradicts_itself")
    return "true" if asked in known else "false" if opposite in known else "unknown"


def check_theory(theory: str, statement: str, answer: str) -> dict[str, Any]:
    return _verdict(solve_theory, (theory, statement), answer)


# ------------------------------------------------------------------------------------- ordering
LOW = {"left", "leftmost", "old", "older", "oldest", "cheap", "cheaper", "cheapest", "above", "first", "top"}
HIGH = {"right", "rightmost", "new", "newer", "newest", "expensive", "below", "last", "bottom"}
COUNT = {"second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7}


def _place(text: str, n: int) -> int:
    """"the second from the left", "the third-newest", "last" -> a position counted from the low end."""
    words = re.findall(r"[a-z]+", text.lower())
    nth = next((COUNT[w] for w in words if w in COUNT), 1)
    ends = [w for w in words if w in LOW | HIGH]
    if not ends and nth > 1:  # "finished third"
        return nth
    if len(ends) != 1 or set(words) - LOW - HIGH - set(COUNT) - {"the", "from", "to", "most"}:
        raise Unread("unread_sentence")
    if nth > n:
        raise Unread("unread_sentence")
    return nth if ends[0] in LOW else n + 1 - nth


def _object(text: str, things: list[str]) -> str:
    name = re.sub(r"^(?:the|a|an) ", "", text.strip().lower())
    if name not in things:
        raise Unread("unread_sentence")
    return name


def _order_claim(text: str, things: list[str]) -> Any:
    text = text.strip().rstrip(".").lower()
    if match := re.fullmatch(r"(.+?) (?:is|are|finished) (?:to the )?(?:(less|more) )?([a-z]+) (?:of|than) (.+)", text):
        a, sign, word, b = match.groups()
        if word not in LOW | HIGH or (sign and word != "expensive"):
            raise Unread("unread_sentence")
        a, b = _object(a, things), _object(b, things)
        before = (word in LOW) != (sign == "less")
        return lambda at: (at[a] < at[b]) == before
    if match := re.fullmatch(r"(.+?) finished (above|below) (.+)", text):
        a, b = _object(match.group(1), things), _object(match.group(3), things)
        before = match.group(2) == "above"
        return lambda at: (at[a] < at[b]) == before
    if match := re.fullmatch(r"(.+?) (?:is|are|finished) (.+)", text):
        a, place = _object(match.group(1), things), _place(match.group(2), len(things))
        return lambda at: at[a] == place
    raise Unread("unread_sentence")


def solve_ordering(problem: str) -> str:
    body, _, listed = problem.partition("Options:")
    options = re.findall(r"\(([A-Z])\)\s*(.+)", listed)
    sentences = _sentences(body)
    start = next((i for i, s in enumerate(sentences) if ": " in s), None)
    if start is None or not options:
        raise Unread("unread_sentence")
    items = re.split(r",\s*(?:and )?|\s+and\s+", sentences[start].split(": ", 1)[1].rstrip("."))
    things = [re.sub(r"^(?:the|a|an) ", "", t.strip().lower()) for t in items if t.strip()]
    if not 2 <= len(things) <= 7 or len(set(things)) != len(things):
        raise Unread("unread_sentence")
    claims = [_order_claim(s, things) for s in sentences[start + 1:]]
    choices = [(letter, _order_claim(text, things)) for letter, text in options]
    fits = []
    for order in permutations(things):
        at = {thing: i + 1 for i, thing in enumerate(order)}
        if all(claim(at) for claim in claims):
            fits.append(at)
    if not fits:
        raise Unread("text_contradicts_itself")
    right = [letter for letter, claim in choices if all(claim(at) for at in fits)]
    if len(right) != 1:
        raise Unread("no_single_option_fits")
    return f"({right[0]})"


def check_ordering(problem: str, answer: str) -> dict[str, Any]:
    return _verdict(solve_ordering, (problem,), answer)


# ---------------------------------------------------------------------------------------- liars
def solve_liars(problem: str) -> str:
    text = re.sub(r"^\s*question:\s*", "", problem.strip(), flags=re.I)
    *said, question = _sentences(text)
    asked = re.fullmatch(r"Does ([\w'-]+) tell the truth\?", question)
    if not asked:
        raise Unread("unread_sentence")
    links: list[tuple[str, str | None, bool]] = []
    for sentence in said:
        if match := re.fullmatch(r"([\w'-]+) says ([\w'-]+) (tells the truth|lies)\.", sentence):
            links.append((match.group(1), match.group(2), match.group(3) != "lies"))
        elif match := re.fullmatch(r"([\w'-]+) (tells the truth|lies)\.", sentence):
            links.append((match.group(1), None, match.group(2) != "lies"))
        else:
            raise Unread("unread_sentence")
    honest: dict[str, bool] = {}
    for _ in range(len(links) + 1):
        for speaker, about, claim in links:
            if about is None:
                value = claim
            elif about in honest:
                value = honest[about] == claim
            else:
                continue
            if honest.setdefault(speaker, value) != value:
                raise Unread("text_contradicts_itself")
    if asked.group(1) not in honest:
        raise Unread("text_leaves_the_answer_open")
    return "Yes" if honest[asked.group(1)] else "No"


def check_liars(problem: str, answer: str) -> dict[str, Any]:
    return _verdict(solve_liars, (problem,), answer)
