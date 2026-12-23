"""What do the remembered notes support as the answer to one question, and which notes say so?

Pure functions, no I/O. ``read_note`` reads one note: which of the known answers it states, which it denies, and whether it is
a statement at all or only a guess, a question or a plan. ``weigh`` then sets all notes about the question against each other:

* only a statement can be the answer. A guess never is, and it never replaces a statement;
* a later note replaces an earlier one that it contradicts. An earlier one never replaces a later one, whenever it arrives;
* it must be about the same matter: where somebody lives says nothing against where they work;
* a correction counts from the moment it was made, and a copy of a replaced note does not undo it, whatever its date;
* two people's instructions do not replace each other;
* a note about every place does not replace an earlier one about this place;
* whatever this does not settle is a question for a person: same date, no date, a later doubt, a later note that cannot be read.

The reading goes by wording, so it misses some. Where it does see that a note is unclear, the result is a question and not an
answer. Nothing here can approve anything (see ``permissions``). Evidence and limits: docs/reports/checked-memory-20261223.
"""
from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from . import memory_conflicts
from .campaign.longmemeval import normalise


def _any(*cues: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(cues) + r")\b", re.IGNORECASE)


_GUESS = _any(
    "thinks?", "thought", "guess(?:es|ed|ing)?", "maybe", "perhaps", "probabl[ey]", "possib(?:ly|le|ility)", "presum(?:ed|abl[ey])", "supposed(?:ly)?",
    "suppose", "apparent(?:ly)?", "allegedly", "(?:un)?likely", "might", "could", "seem(?:s|ed|ingly)?", "appear(?:s|ed)?", "suspect(?:s|ed)?",
    "assum(?:e|es|ed|ing|ption)", "believ(?:e|es|ed)", "reckon", "hunch", "bet", "rumou?rs?", "rumou?red", "heard", "unsure", "uncertain",
    "not (?:entirely |quite |completely )?(?:sure|certain|known|clear|confirmed)", "un(?:clear|known|confirmed)", "unless", "as far as",
    "if", "hopefully", "(?:should|must|ought to) be", "(?:looks?|sounds?) (?:like|as)", "suggest(?:s|ed|ing|ive|ions?)?", "indicat(?:e|es|ed) that", "indicating",
    "hypothes\\w+", "putative(?:ly)?", "propos(?:e|es|ed|ing)", "potential(?:ly)?", "impl(?:y|ies|ied|ying)", "speculat\\w+", "predict(?:s|ed)?",
    "estimat\\w+", "expect(?:s|ed)?", "doubt\\w*", "wonder\\w*", "tentative(?:ly)?", "whether", "either")
_MAY = re.compile(r"\bmay\b")  # not the month
_PLAN = _any("(?<!you )will", "won't", "(?:is|are|am) going to", "plan(?:s|ned|ning)?", "next (?:week|month|quarter|year|time)", "tomorrow", "soon", "as of",
             "starting", "from (?:next|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)", "once the", "scheduled", "intends?")
_FOR_NOW = _any("until", "till", "for now", "for the (?:time being|moment)", "temporar(?:y|ily)", "for (?:this|the) (?:week|day|month)", "for today", "while",
                "in the meantime", "meanwhile", "interim", "stopgap")
_ORDER = _any("always", "must", "should", "please", "has to", "have to", "needs? to", "make sure", "ensure", "(?:is|are) to be")
_IMPERATIVE = re.compile(
    r"^(?:(?:do not|don't|never)\b|(?:send|give|keep|put|use|bring|take|move|store|place|leave|refer|point|route|direct|order|page|call|ship|deliver|return|"
    r"forward|assign|ask|tell|make|let|get|set|switch|change|pick|choose|load|file|report|pass|hand|go)\s+(?!is\b|are\b|was\b))", re.IGNORECASE)
_CORRECTS = _any("correct(?:ion|ed|ing)", "wrong(?:ly)?", "mistaken?", "mistakes?", "errors?", "sorry", "actually", "ignore", "disregard", "scratch that",
                 "never mind", "typo", "out ?dated", "out of date", "not true", "incorrect", "oops", "instead", "rather than", "no longer", "earlier", "previous")
DENIES = _any("not", "cannot", "never", "no longer", "no more", "instead of", "rather than", "no(?! ?\\d)", "without", "lack(?:s|ed|ing)?", "absen(?:t|ce)", "fail(?:s|ed)?",
               "unable", "neither", "none", "gone", "(?<!is )(?<!are )(?<!was )(?<!were )(?<!be )used to", "former(?:ly)?", "previously", "stopped", "ceased", "left",
               "(?:removed|gone|away) from", "(?:taken|moved) (?:off|out of|away from|from)", "typo", "wrong", "mistake", "incorrect", "error", "outdated")
CONTRACTED = _any(r"\w+n't")
_BACK = _any("it", "that", "this", "he", "she", "they", "there", "what I (?:said|wrote)", "(?:last|earlier|previous) (?:note|message|entry)", "(?:he|she|it|that|there)'s", "they're")
_SEGMENT = re.compile(r"[.;:!?,\n]+|\s[-\u2013\u2014]\s|\u2014|\b(?:but|now|today|currently)\b", re.IGNORECASE)
_SLOT = re.compile("\x00(\\d+)\x00")


@dataclass(frozen=True)
class Reading:
    says: frozenset[str] = frozenset()
    denies: frozenset[str] = frozenset()
    unsure: str = ""  # why this is no statement of what is so now
    corrects: bool = False
    orders: bool = False
    points_back: bool = False  # leans on something said before: "it is in bay 3"


def _mask(text: str, question: str, choices: Iterable[str]) -> tuple[str, list[str]]:
    """Each known answer replaced by a number. Longer names win, so "New York City" is not read as "New York"."""
    found: list[str] = []
    for name in sorted(choices, key=len, reverse=True):
        if name.casefold() not in question.casefold():
            text, n = re.subn(rf"(?<!\w){re.escape(name)}(?!\w)", f"\x00{len(found)}\x00", text, flags=re.IGNORECASE)
            if n:
                found.append(name)
    return text, found


def _in(words: str, text: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(words)}(?!\w)", text.replace("\u2019", "'"), re.IGNORECASE))


def cues(pattern: re.Pattern[str], text: str, question: str = "") -> list[re.Match[str]]:
    """Where a cue stands, unless it is in the question too or part of a name: "The Wonder Years", "Don't Be Cruel"."""
    return [m for m in pattern.finditer(text) if not _in(m.group(), question)
            and not (re.match(r"[A-Z][a-z]", m.group()) and re.search(r"[^\s.;:!?,\u2014-]\s+$", text[:m.start()]))]


def read_note(claim: str, question: str = "", choices: Collection[str] = ()) -> Reading:
    text, names = _mask(claim.replace("\u2019", "'"), question, choices)

    def cue(pattern: re.Pattern[str]) -> bool:
        return bool(cues(pattern, text, question))

    says, denies = set(), set()
    text_left = text
    for m in re.finditer("\\bfrom \x00(\\d+)\x00 to \x00(\\d+)\x00", text):
        denies.add(names[int(m[1])])
        says.add(names[int(m[2])])
        text_left = text_left.replace(m.group(), " ")
    for segment in _SEGMENT.split(text_left):
        no = [m.start() for p in (DENIES, CONTRACTED) for m in cues(p, segment, question)]
        slots = [(m.start(), names[int(m[1])]) for m in _SLOT.finditer(segment)]
        after = {name for at, name in slots if no and at > min(no)}
        denied = after or ({name for _, name in slots} if no else set())
        denies |= denied
        says |= {name for _, name in slots} - denied
    unsure = ("it is a question" if "?" in claim else "it is only a guess" if cue(_GUESS) or _MAY.search(text) else
              "it is about later" if cue(_PLAN) else "it is only for a time" if cue(_FOR_NOW) else
              "it names more than one answer" if len(says) > 1 else "it says yes and no" if says & denies else "")
    orders = cue(_ORDER) or any(
        (m := _IMPERATIVE.match(s)) and not _in(m.group().strip(), question) for s in re.split(r"[.;:!?,]\s*", text))
    return Reading(frozenset(says), frozenset(denies), unsure, cue(_CORRECTS), orders, cue(_BACK))


def basis_of(claim: str) -> str:
    """How the writer of a note seems to know, as ``grounded_memory.BASES``, when the note does not say."""
    if "?" in claim or cues(_GUESS, claim) or _MAY.search(claim):
        return "guess"
    return "instruction" if read_note(claim).orders else "reported"


@dataclass
class Weighed:
    """``answer`` or the reason why there is none; ``used`` are the notes that carry it, ``set_aside`` the others and why."""

    answer: str | None = None
    abstain: str = ""
    used: list[Mapping[str, Any]] = field(default_factory=list)
    set_aside: list[tuple[Mapping[str, Any], str]] = field(default_factory=list)
    against: list[Mapping[str, Any]] = field(default_factory=list)  # with no answer: the notes that stand in the way


def names_in(question: str) -> set[str]:
    """The words that say who or what is asked about; every note used as evidence must contain them all."""
    words = question.replace("\u2019", "'").split()
    named = " ".join(w.removesuffix("?").removesuffix("'s") for w in words[1:] if re.search(r"[A-Z0-9]", w))
    return set(normalise(named)) or set(normalise(question))


@dataclass(frozen=True)
class _Note:
    entry: Mapping[str, Any]
    reading: Reading
    about: bool  # names what is asked about, instead of only pointing back at it

    @property
    def value(self) -> str | None:
        return next(iter(self.reading.says)) if len(self.reading.says) == 1 else None

    @property
    def orders(self) -> bool:
        """Said to be one, or worded like one. The question can show that a name was taken for an order ("Don't Be Cruel")."""
        return self.reading.orders or (self.entry.get("basis") == "instruction" and basis_of(self.entry["claim"]) != "instruction")

    @property
    def doubtful(self) -> str:
        return "it is marked as a guess" if self.entry.get("basis") == "guess" else self.reading.unsure

    @property
    def quoted(self) -> str:
        return f'"{self.entry["claim"]}" ({self.entry["provenance"]}, {str(self.entry.get("observed_utc") or "no date")[:10]})'


def _has_own_subject(claim: str, question: str, choices: Collection[str]) -> bool:
    """Names somebody or something that is not in the question, so "it" is probably about that."""
    text = _SLOT.sub(" ", _mask(claim, question, choices)[0])
    inside = [w for s in re.split(r"[.;:!?]\s*", text) for w in re.findall(r"[\w']+", s)[1:]]
    return any(re.search(r"[A-Z0-9]", w) and w.split("'")[0] != "I" and not _in(w, question) for w in inside)


def _same_matter(a: _Note, b: _Note, question: str) -> bool:
    """Does ``a`` tell the same thing as ``b``? "Lives in Leeds" does not make "works in Oxford" out of date.

    Either it adds no words of its own, or it shares one that says what is asked, which the kind of answer ("city") does not.
    """
    if a.reading.corrects and b.value in a.reading.denies:
        return True
    text = a.entry["claim"].replace("\u2019", "'")
    for pattern in (_CORRECTS, DENIES, CONTRACTED, _BACK):
        text = pattern.sub(" ", text)
    known = set(normalise(question)) | set(normalise(b.entry["claim"]))
    answers = {w for v in a.reading.says | a.reading.denies for w in normalise(v)}
    kind = re.match(r"\W*(?:which|what)\s+(\w+)", question, re.IGNORECASE)
    own = set(normalise(text)) - names_in(question) - answers
    return own <= known or bool(own & known - set(normalise(kind[1] if kind else "")))


def _replaces(a: _Note, b: _Note, question: str) -> bool:
    """Is ``a`` a clear statement about the same matter, later than ``b``, that may take its place?"""
    if a.doubtful or not a.about or (a.orders and b.orders and a.entry["provenance"] != b.entry["provenance"]):
        return False
    if b.entry.get("applies_to") and not a.entry.get("applies_to"):
        return False
    return memory_conflicts.newer(a.entry, b.entry) and _same_matter(a, b, question)


def _contradicts(a: _Note, b: _Note, question: str) -> bool:
    """Does ``a`` speak against the one answer that ``b`` gives, or seem to?"""
    said, denied = a.reading.says, a.reading.denies
    if said or denied:
        return b.value in denied or bool(said - {b.value})
    if a.reading.corrects and (a.about or a.entry["provenance"] == b.entry["provenance"]):
        return True  # it takes something back without saying what
    if not a.about:
        return False
    # An answer that is not among the known ones: the words of the question or of ``b``, and then something else.
    names, words = names_in(question), set(normalise(a.entry["claim"]))
    topic = (set(normalise(question)) | set(normalise(b.entry["claim"]))) - names - set(normalise(b.value or ""))
    return memory_conflicts.same_slot(a.entry["claim"], b.entry["claim"]) or bool(words & topic and words - topic - names)


def _looks_copied(note: _Note, notes: list[_Note], question: str) -> bool:
    """The same words as a note that was replaced in the meantime: a copy with a new date, or news?

    From the same source it is news, unless that note was called wrong. From another source nobody can tell.
    """
    for k in notes:
        if k is note or k.value == note.value or not _replaces(note, k, question):
            continue
        old = [x.entry["claim"] for x in notes if x is not note and _replaces(k, x, question)
               and (k.reading.corrects or x.entry["provenance"] != note.entry["provenance"])]
        if any(memory_conflicts.same_claim(note.entry["claim"], c) for c in [*old, k.entry.get("corrected_claim") or ""]):
            return True
    return False


def weigh(entries: Iterable[Mapping[str, Any]], question: str, choices: Collection[str], *, now: datetime,
          unrelated: Collection[str] = (), max_age: timedelta | None = None) -> Weighed:
    """The answer among ``choices`` that the notes support. ``entries``: the current ones, see ``grounded_memory.standing``.

    A note with one of the ``unrelated`` words answers another question. With ``max_age``, older notes are not enough.
    """
    out, names, notes = Weighed(), names_in(question), []
    other = _any(*map(re.escape, unrelated)) if unrelated else None
    for entry in entries:
        claim = entry["claim"]
        if other and other.search(claim):
            continue
        about = names <= set(normalise(claim))
        r = read_note(claim, question, choices)
        if about or (r.points_back and (r.says or r.denies or r.corrects) and not _has_own_subject(claim, question, choices)):
            notes.append(_Note(entry, r, about))
    claims = [n for n in notes if n.about and n.value and not n.doubtful]
    out.set_aside = [(n.entry, n.doubtful) for n in notes if n.doubtful]

    standing, open_ = [], []
    against = {id(c): [n for n in notes if n is not c and _contradicts(n, c, question)] for c in claims}
    for c in claims:
        if by := next((n for n in against[id(c)] if _replaces(n, c, question)), None):
            out.set_aside.append((c.entry, f"replaced by {by.quoted}"))
        else:
            standing.append(c)
    for c in standing:
        # what a later clear statement has answered since is no longer in the way
        open_ += [n for n in against[id(c)] if not _replaces(c, n, question) and not any(
            _replaces(p, n, question) and (not n.value or n.doubtful or n in against[id(p)]) for p in claims)]
    copies = [c for c in standing if _looks_copied(c, notes, question)]
    if copies and len(copies) == len(standing):
        open_ += copies

    if open_:
        out.against = [n.entry for n in {id(n): n for n in [*open_, *standing]}.values()]
        out.abstain = ("put_in_doubt" if all(n.doubtful for n in open_) else "conflicting_memory") + f": {open_[0].quoted}" + (
            f" against {standing[0].quoted}" if standing[0] is not open_[0] else ", but the same words were replaced before")
    elif not standing:
        doubtful = next((n for n in notes if n.doubtful), None)
        out.against = [n.entry for n in notes]
        out.abstain = f"not_in_memory: {doubtful.quoted}, but {doubtful.doubtful}" if doubtful else "not_in_memory"
    elif max_age is not None and not any((at := memory_conflicts.stands_from(c.entry)) and now - at <= max_age for c in standing):
        out.against = [c.entry for c in standing]
        out.abstain = f"too_old: {standing[0].quoted}"
    else:
        out.answer, out.used = standing[0].value, [c.entry for c in standing]
    return out
