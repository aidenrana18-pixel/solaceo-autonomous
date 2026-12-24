"""What a person can attach to a request: order, times, conditions and things that must not happen.

The reader (``request_reader``) fills these in and the agent (``joined_agent``) keeps to them. Facts are tuples, such as
``("at", "crate", "leeds")`` or ``("hot", "apple")``: a relation, the thing it is about and, for a location, the place.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

Atom = tuple[str, ...]
Action = tuple[Atom, frozenset, frozenset, frozenset]
ANY = "*"


@dataclass(frozen=True)
class Check:
    """One thing that is or is not so.

    A fact, where "*" fits anything; ("=", a, b), a remembered fact against a place; or ("reads", name, how, value), what
    a gauge of the site shows, with ``how`` one of is, <, <=, >, >=.
    """

    atom: Atom
    holds: bool = True
    needs: frozenset[Atom] = frozenset()  # the gauge shows nothing before these hold

    def true_in(self, state: frozenset[Atom], shown: object = None) -> bool:
        if self.atom[0] == "=":
            return (self.atom[1] == self.atom[2]) == self.holds
        if self.atom[0] == "reads":
            return _compare(shown, *self.atom[2:]) == self.holds
        found = any(len(f) == len(self.atom) and all(a in (ANY, b) for a, b in zip(self.atom, f, strict=True)) for f in state)
        return found == self.holds


def _compare(shown: object, how: str, value: str) -> bool:
    if how == "is" and not isinstance(shown, (int, float)):
        return str(shown).strip().casefold() == value.casefold()
    left, right = float(str(shown)), float(value)  # ValueError: not a number, so there is no answer
    return {"is": left == right, "<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}[how]


@dataclass(frozen=True)
class When:
    """"If", "unless", "otherwise": looked at once, when the first step that depends on it is due."""

    checks: tuple[Check, ...]
    holds: bool = True  # False: the step is for when the checks do not all hold
    key: int = 0  # an "if" and its "otherwise" share one, and so share one look
    wait: bool = False  # "once the crate is there": not yet, instead of never
    words: str = field(default="", compare=False)


@dataclass(frozen=True)
class Step:
    """Steps with the same ``rank`` may be taken in any order, and so may the parts of one ``goal``."""

    goal: frozenset[Atom] = frozenset()
    message: str = ""
    rank: float = 0
    when: tuple[When, ...] = ()
    after: datetime | None = None
    by: datetime | None = None
    ends: frozenset[Atom] = frozenset()  # results of earlier steps that need not last any longer


@dataclass(frozen=True)
class Ban:
    """Something that must not happen. Empty fields fit anything."""

    things: frozenset[str] = frozenset()
    relation: str = ""
    place: str = ""
    moves_only: bool = True  # False: "do not touch it", so no fact about it may change
    message: bool = False  # no message may be sent
    words: str = field(default="", compare=False)

    def broken_by(self, adds: Iterable[Atom], dels: Iterable[Atom], state: frozenset[Atom] = frozenset()) -> bool:
        if self.message:
            return False
        things = _with_carriers(self.things, state)
        # Leaving a place is a change too, unless the ban is only on where something arrives or what it becomes.
        changed = set(adds) - state | (set() if self.relation or self.place else set(dels) & state)
        return any(self._fits(f, things if len(f) == 3 else self.things) for f in changed)

    def _fits(self, fact: Atom, things: frozenset[str]) -> bool:
        return ((not things or fact[1] in things) and self.relation in ("", fact[0])
                and (not self.place or len(fact) == 3 and fact[2] == self.place)
                and (len(fact) == 3 or bool(self.relation) or not self.moves_only))


def _with_carriers(things: frozenset[str], state: frozenset[Atom]) -> frozenset[str]:
    """The things and whatever they are in: moving the mug moves the fork inside it."""
    located = {f[1] for f in state if len(f) == 3}
    out, todo = set(things), list(things)
    while todo:
        thing = todo.pop()
        for f in state:
            if len(f) == 3 and f[1] == thing and f[2] in located and f[2] not in out:
                out.add(f[2])
                todo.append(f[2])
    return frozenset(out)


# ------------------------------------------------------------------------------------------------ times
class Unclear(Exception):
    """A time that cannot be settled without asking."""


@dataclass(frozen=True)
class Spoken:
    """A time as worded: ``mode`` is by, before, after, from, on or within."""

    mode: str
    clock: str = ""  # "17:00", "midnight" or "?5"
    day: str = ""
    length: float = 0  # seconds, for "within"
    words: str = field(default="", compare=False)


_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = "january february march april may june july august september october november december".split()
_MONTH = "|".join(_MONTHS)
_COUNTS = {w: n for n, w in enumerate((
    "zero one two three four five six seven eight nine ten eleven twelve").split())} | {
    "a": 1, "an": 1, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90,
    "forty five": 45, "half an": 0.5, "half": 0.5, "a half": 0.5, "a quarter of an": 0.25, "three quarters of an": 0.75}
_DIGITS = {w: str(n) for w, n in _COUNTS.items() if " " not in w and w not in ("a", "an", "half", "zero")}
_UNITS = {"second": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600, "day": 86400}
_CLOCK = (r"(?P<clock>(?P<h>\d{1,2})(?: : (?P<m>\d\d))? ?(?P<half>am|pm|a \. m(?: \.)?|p \. m(?: \.)?)|(?P<h2>\d{1,2}) : (?P<m2>\d\d)"
          r"|(?:a )?(?P<part>half|quarter|\d{1,2})(?: minutes)? (?P<side>past|to) (?P<of>\d{1,2})|(?P<bh>\d{1,2}) (?P<bm>[1-5][05])"
          r"|noon|midday|midnight|(?P<bare>\d{1,2}))(?: o'clock)?"
          r"(?P<time_of_day> in the morning| this morning| in the afternoon| this afternoon| in the evening| this evening| tonight| at night)?")
_DAY = (rf"(?P<day>today|tonight|tomorrow|(?:this |the coming )?(?:{'|'.join(_DAYS)})|\d{{4}} - \d\d? - \d\d?"
        rf"|(?:the )?\d{{1,2}}(?:st|nd|rd|th)? (?:of )?(?:{_MONTH})(?: \d{{4}})?|(?:{_MONTH}) (?:the )?\d{{1,2}}(?:st|nd|rd|th)?(?:(?: ,)? \d{{4}})?)")
_POINTS = tuple(re.compile(rf"(?:{p})(?= |$)") for p in (
    rf"{_CLOCK}(?:(?: ,)? (?:on )?{_DAY})?", rf"{_DAY}(?: ,)?(?: at)? {_CLOCK}", rf"(?:the )?end of {_DAY}", _DAY, r"(?:the )?end of (?:the|this) (?P<day>day)"))
_LENGTH = re.compile(rf"(?:(?P<n>[2-5]0 [1-9]|\d+|{'|'.join(sorted(_COUNTS, key=len, reverse=True))}) )?(?P<unit>{'|'.join(_UNITS)})s?(?P<half> and a half)?(?: from now)?(?= |$)")
_MODES = {"by": "by|no later than|not later than|not after|due by|due at|due|latest|at the latest by", "before": "before|earlier than|prior to|ahead of|any time before|well before",
          "after": "after|only after|any time after|later than", "on": "on|at|",
          "from": "not before|no earlier than|not earlier than|no sooner than|not until|only from|from|starting from|starting"}
_WITHIN = ("within|within the next|in the next|in less than|in under|in no more than|inside|inside the next|in at most|over the next|"
           "in not more than|no more than|no longer than|at most|less than|under|before the next|during the next")
_LATEST = " at the latest"


def spoken(text: str) -> list[tuple[Spoken, int]]:
    """Every time that ``text`` (tokens joined by spaces, lower case) can start with, and how many tokens it takes."""
    out: list[tuple[Spoken, int]] = []
    text = " ".join(_DIGITS.get(w, w) for w in text.split(" "))

    def found(mode: str, end: int, **kw: str | float) -> None:
        if text[end:].startswith(_LATEST) and mode in ("by", "on"):
            out.append((Spoken("by", words=text[:end], **kw), len(text[:end + len(_LATEST)].split())))  # type: ignore[arg-type]
        elif mode != "on" or text[:end].split()[0] in ("on", "at", "today", "tonight", "tomorrow"):
            out.append((Spoken(mode, words=text[:end], **kw), len(text[:end].split())))  # type: ignore[arg-type]

    for mode, prefixes in _MODES.items():
        for prefix in prefixes.split("|"):
            start = len(prefix) + 1 if prefix else 0
            if prefix and not text.startswith(prefix + " "):
                continue
            for pattern in _POINTS:
                if m := pattern.match(text, start):
                    g = m.groupdict()
                    if mode == "before" and "end of" in m[0]:
                        mode = "by"
                    found(mode, m.end(), clock=_clock(g) if g.get("clock") else "", day=g.get("day") or "")
    for prefix in _WITHIN.split("|"):
        if text.startswith(prefix + " ") and (m := _LENGTH.match(text, len(prefix) + 1)):
            if m["n"] is None and "next" not in prefix:
                continue  # "within the hour", "under minutes"
            count = 1 if m["n"] is None else sum(map(float, m["n"].split())) if m["n"][0].isdigit() else _COUNTS[m["n"]]
            found("within", m.end(), length=(count + (0.5 if m["half"] else 0)) * _UNITS[m["unit"]])
    return out


def _clock(g: dict[str, str | None]) -> str:
    """ "17:00"; or "?5:30" when it can be before or after noon."""
    text, when = str(g["clock"]), g["time_of_day"] or ""
    if re.match("noon|midday", text):
        return "12:00"
    if text.startswith("midnight"):
        return "midnight"
    half = (g["half"] or "")[:1] or ("a" if "morning" in when else "p" if when else "")
    if g["of"]:
        minutes = {"half": 30, "quarter": 15}.get(str(g["part"])) or int(str(g["part"]))
        hour, minute = int(g["of"]), minutes
        if g["side"] == "to":
            hour, minute = (hour - 1 or 12), 60 - minutes
    else:
        hour = int(g["h"] or g["h2"] or g["bh"] or g["bare"] or 0)
        minute = int(g["m"] or g["m2"] or g["bm"] or 0)
    if hour > 23 or minute > 59 or half and hour > 12:
        return "!"
    if half:
        return f"{hour % 12 + (12 if half == 'p' else 0):02}:{minute:02}"
    sure = hour == 0 or hour > 12 or (g["h2"] or "").startswith("0")
    return f"{'' if sure else '?'}{hour:02}:{minute:02}"


def _day(text: str, now: datetime) -> datetime:
    """Midnight at the start of the day."""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if text in ("", "today", "tonight", "day"):
        return today
    if text == "tomorrow":
        return today + timedelta(days=1)
    if text.split()[-1] in _DAYS:
        return today + timedelta(days=(_DAYS.index(text.split()[-1]) - now.weekday()) % 7)
    try:
        if m := re.fullmatch(r"(\d{4}) - (\d+) - (\d+)", text):
            return today.replace(year=int(m[1]), month=int(m[2]), day=int(m[3]))
        month = next(i for i, name in enumerate(_MONTHS, 1) if name in text)
        numbers = [int(n) for n in re.findall(r"\d+", text)]
        day = today.replace(year=numbers[1] if len(numbers) > 1 else now.year, month=month, day=numbers[0])
        return day.replace(year=now.year + 1) if len(numbers) == 1 and day < today else day
    except ValueError:
        raise Unclear(f'"{text}" is not a date I know. Which day do you mean?') from None


def window(said: Spoken, now: datetime | None) -> tuple[datetime | None, datetime | None]:
    """(not before, no later than). Both ends are allowed."""
    if now is None:
        raise Unclear(f'I have no clock here, so I cannot keep to "{said.words}". Should I go ahead anyway?')
    second = timedelta(seconds=1)
    if said.mode == "within":
        return None, now + timedelta(seconds=said.length)
    if said.clock == "!":
        raise Unclear(f'"{said.words}" is not a time I know. When do you mean?')
    start = _day(said.day, now)
    if said.clock.startswith("?"):  # the first one still ahead: for a deadline, that keeps to the other one as well
        hour, minute = int(said.clock[1:3]) % 12, int(said.clock[4:])
        ahead = [t for h in (hour, hour + 12) if (t := start.replace(hour=h, minute=minute)) > now]
        if not ahead or len(ahead) > 1 and said.mode not in ("by", "before"):
            raise Unclear(f'Is "{said.words}" in the morning or in the afternoon?')
        said = replace(said, clock=f"{ahead[0]:%H:%M}")
    end = start + timedelta(days=1) - second
    if said.clock == "midnight":
        if said.day not in ("", "today", "tonight"):
            raise Unclear(f'Is "{said.words}" at the start or at the end of that day?')
        start = end = start + timedelta(days=1)
    elif said.clock:
        start = end = start.replace(hour=int(said.clock[:2]), minute=int(said.clock[3:]))
        if said.mode == "on":
            end += timedelta(seconds=59)
    after, by = {"by": (None, end), "before": (None, start - second), "on": (start, end), "from": (start, None),
                 "after": (end if said.clock else end + second, None)}[said.mode]
    if by is not None and by < now:
        raise Unclear(f'"{said.words}" has already passed. When should it be?')
    return after, by
