"""Turn a plain-English request into the joined agent's ``Request``, or say what has to be asked.

    read("Take the red box to wherever Ann works, then tell the team.", vocabulary)

There is no model here, only a grammar and the ``Vocabulary`` of one site. The aim is never to act on a guess:

* every word must be accounted for. A leftover "not", "unless", "by Friday" or "except" makes it ask;
* all ways to read the sentence are tried. If two of them mean different work, it asks;
* a name that fits several things or places is a question with its options, never a pick;
* what was passed over (a colour the site does not record, "from the desk") is listed in ``Reading.notes``.

Rules are not taken from the request: it can ask for them to be checked, but only the caller supplies them.
Evidence and limits: docs/reports/request-reader-20261223.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from itertools import islice
from typing import Any

from .campaign.kinship import RELATIONS
from .joined_agent import Fact, JoinedAgent, Kin, Request, Result

MAX_CHARS = 1000
MAX_READINGS = 400
DEFAULT_MESSAGE = "The work is finished."


# ------------------------------------------------------------------------------------ what a site knows
@dataclass(frozen=True)
class State:
    """Something that can be made true of one thing: ("heated", mug)."""

    relation: str
    words: tuple[str, ...]  # before the name: "hot", "slice of"
    verbs: tuple[str, ...]  # "heat", "warm up"
    after: tuple[str, ...] = ()  # after the name: "(potato) slice"
    undone_by: tuple[str, ...] = ()  # relations that cannot hold at the same time
    where: tuple[str, ...] = ()  # places where it is done, so "heat it in the microwave" is not a destination


@dataclass(frozen=True)
class Lookup:
    """A kind of place that memory knows: ``question`` is asked with "{who}" filled in."""

    question: str
    choices: Mapping[str, str] = field(hash=False)  # answer as worded in notes -> place
    verbs: tuple[str, ...] = ()  # "works", "is working"
    nouns: tuple[str, ...] = ()  # "office", "workplace"


@dataclass(frozen=True)
class Vocabulary:
    things: Mapping[str, tuple[str, ...]]  # what can be moved -> its names, the full one with its colour ("red box")
    places: Mapping[str, tuple[str, ...]]
    at: str = "at"  # (at, thing, place)
    inside: str | None = None  # (inside, thing, container), for ``containers``
    containers: frozenset[str] = frozenset()
    states: tuple[State, ...] = ()
    lookups: tuple[Lookup, ...] = ()
    people: tuple[str, ...] = ()  # full names; a first name is enough if only one person has it
    family: tuple[Mapping[str, str], ...] = ()  # as ``campaign.kinship`` takes them
    audience: tuple[str, ...] = ("me", "us", "the team", "team", "everyone", "everybody")  # whom a message reaches
    landmarks: tuple[str, ...] = ()  # words that only help to describe where something is
    place_verbs: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # place -> "throw away"
    any_copy: bool = False  # things with the same names are copies, and "the mug" may be any of them


@dataclass(frozen=True)
class Reading:
    request: Request | None
    question: str = ""  # what to ask when there is no request
    options: tuple[str, ...] = ()  # objects or places the question is about
    phrase: str = ""  # the unclear words; answer with read(..., answers={phrase: option})
    notes: tuple[str, ...] = ()  # what was assumed or passed over


# -------------------------------------------------------------------------------------------- words
def _set(text: str) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(p.split()) for p in sorted((x.strip() for x in text.split("|")), key=lambda p: -len(p.split())))


# verb: base, -ing, participle
_VERBS = {b: (i, p) for b, i, p in (v.split() for v in """
move moving moved|take taking taken|bring bringing brought|send sending sent|put putting put|place placing placed
shift shifting shifted|transfer transferring transferred|deliver delivering delivered|relocate relocating relocated
carry carrying carried|drop dropping dropped|set setting set|leave leaving left|get getting gotten|ship shipping shipped
forward forwarding forwarded|haul hauling hauled|return returning returned|store storing stored|stick sticking stuck
position positioning positioned|lay laying laid|drive driving driven|throw throwing thrown|toss tossing tossed
transport transporting transported|pass passing passed|insert inserting inserted|stash stashing stashed
load loading loaded|rest resting rested|sit sitting sat|dump dumping dumped|slide sliding slid
""".replace("\n", "|").strip("|").split("|"))}
_GET = {b: (i, p) for b, i, p in (v.split() for v in (
    "pick picking picked|move moving moved|grab grabbing grabbed|get getting gotten|find finding found|take taking taken|"
    "fetch fetching fetched|collect collecting collected|retrieve retrieving retrieved|gather gathering gathered|"
    "locate locating located").split("|"))}
_PARTICLES = _set("over|off|down|back|away|up|along|across|out|straight|directly|together|both")
_PREP = _set("to|in|into|onto|on|at|inside|inside of|in to|on to|over to|across to|through to|on top of|upon|within|"
             "back to|back in|back into|back on|back onto|down on|over in|over at|off at|off in|off to|"
             "straight to|directly to|up in|up on|atop|on to the top of|in the top of")
_NEAR = _set("under|underneath|beneath|below|above|over|next to|near|nearest|closest to|by|beside|behind|in front of|"
             "to the left of|to the right of|on the left of|on the right of|left of|right of|across from|against|"
             "on the left side of|on the right side of|opposite|close to|nearest to|adjacent to")
_SIDES = _set("on the left|on the right|to the left|to the right|in the middle|in the corner|on the wall|"
              "on the floor|in the room|on the end|on the far left|on the far right|on the left side|on the right side")
_LOOKS = set("""red blue green yellow orange purple pink brown black white grey gray silver gold golden dark light tan
beige big small large little tall short long wide narrow round square rectangular oval wooden wood metal plastic glass
ceramic marble old new closed open opened shut empty full heavy nearby far left right top bottom upper lower middle
nearest closest other main single lone same smaller larger biggest smallest tiny thin thick kitchen bathroom bedroom
living room office nearest leather cardboard stainless steel colored coloured shiny lit unlit medium sized
leftmost rightmost clear""".split())
_PARTS = _set("back of|top of|edge of|middle of|inside of|bottom of|surface of|center of|centre of|"
              "end of|corner of|seat of|city of|town of|tank of")
_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
_START = _set("""please|first|can you|could you|would you|will you|can we|could we|would you mind|do you mind|i need you to|
i want you to|i would like you to|we need you to|we want you to|i would like to|hey|hi|hello|solaceo|kindly|just|
go ahead and|let us|you need to|you should|you must|you have to|ok|okay|now|so|i would appreciate it if you|
hey solaceo|hi solaceo|hello solaceo|hey there|hi there|the task is to|your task is to|your job is to|also""")
_END = _set("""please|thanks|thank you|thank you very much|thanks a lot|many thanks|for me|for us|asap|now|right now|
right away|straight away|immediately|when you can|when you get a chance|as soon as possible|if you can|too|as well|
if you do not mind|cheers""")
_WANT = _set("i want|i need|i would like|we want|we need|we would like|have|get|make sure|make sure that|make sure to have|"
             "ensure|ensure that|see that|see to it that|be sure that|please have|please get")
_SURE = _set("make sure|make sure that|ensure|ensure that|see that|see to it that|be sure that")
_MUST = _set("should|must|needs to|need to|has to|have to|ought to|is to|are to")
_GOES = _set("go|be|end up|get|be placed|be going")
_JOIN = _set("and|then|and then|next|after that|and after that|afterwards|and afterwards|finally|and finally|"
             "lastly|first|firstly|second|secondly|also|and also|plus|to then|before you|before|once there|"
             "when you are there|to|so|and so|and to|when you get there|and lastly|as well as")
_JOIN = tuple(j for j in _JOIN if j[0] != "before")
_TELL = _set("tell|let|notify|inform|message|text|ping|update|alert|email")
_NOTE = _set("send a message|send the message|send a note|send an update|send word|report back|report|report in|confirm|"
             "drop a note|post a message|post an update|send a text|leave a message|leave a note|give an update|check in|"
             "send a confirmation|send confirmation")
_GIVE = _set("send|drop|give|leave|write")
_A_NOTE = _set("a message|a note|an update|the message|word|a line|a text|a heads up|a shout|a confirmation|a ping")
_DONE_WHAT = _set("it|that|this|everything|the move|the job|the work|you|all|they|all of it|all that|both|"
                  "the task|things|all of that|the delivery")
_DONE = _set("done|finished|complete|completed|there|moved|delivered|in place|arrived|over|sorted|ready|through|"
             "all done|been done|been moved|been delivered|finished it|done it|done that|done so|gone through|"
             "all finished|all set")
_ALLOWED = _set("allowed|permitted|ok|okay|allowed by the rules|within the rules|ok with the rules|authorised|authorized")
_RULES = _set("the rules|rules|the policy|policy|our rules|our policy")
_KIN = {**{r: r for r in RELATIONS}, "mum": "mother", "mom": "mother", "dad": "father", "grandma": "grandmother",
        "grandpa": "grandfather", "granny": "grandmother", "grandad": "grandfather", "granddad": "grandfather",
        "nan": "grandmother"}
_SPLIT = (("n't", " not"), ("i'd", "i would"), ("'re", " are"), ("'ve", " have"), ("'ll", " will"))
_ONE = ("it", "that", "this", "the item", "the object")
_IS = {"it", "that", "everything", "what", "where", "who", "this", "there", "here", "all", "job", "work"}


@dataclass(frozen=True)
class _Tok:
    low: str
    raw: str
    quote: bool = False


def _tokens(text: str) -> list[_Tok]:
    text = text.translate(str.maketrans("\u2018\u2019\u201c\u201d", "''\"\""))
    out: list[_Tok] = []
    for m in re.finditer(r'"([^"]+)"|[A-Za-z0-9]+(?:\'[A-Za-z]+)*|\'|[^\sA-Za-z0-9]', text):
        if m[1] is not None:
            out.append(_Tok('"', m[1], True))
            continue
        raw, low = m[0], m[0].lower()
        for end, full in _SPLIT:
            if low.endswith(end):
                low = "can not" if low == "can't" else "will not" if low == "won't" else low[: -len(end)] + full
                raw = low
        if low == "let's":
            low = raw = "let us"
        if low.endswith("'s"):
            low, raw = low[:-2] + (" is" if low[:-2] in _IS else " 's"), raw[:-2] + " 's"
        if low == "'":  # "the parents' house"
            low = raw = "'s"
        out += [_Tok(a, b) for a, b in zip(low.split(), raw.split(), strict=True)]
    return out


def _plural(word: str) -> set[str]:
    if not word.isalpha():
        return set()
    out = {word + "s"}
    if re.search(r"(s|x|z|ch|sh|o)$", word):
        out.add(word + "es")
    if re.search(r"[^aeiou]y$", word):
        out = {word[:-1] + "ies"}
    if word.endswith(("f", "fe")):
        out.add(re.sub(r"fe?$", "ves", word))
    return out


# ---------------------------------------------------------------------------------- what was said
@dataclass(frozen=True)
class _Ref:
    """Some things or one place, as worded."""

    phrase: str
    fits: tuple[str, ...] = ()
    count: int | str = 1  # a number, "all" or "both"
    states: tuple[str, ...] = ()
    holds: tuple[_Ref, ...] = ()
    pronoun: bool = False
    fact: tuple[Lookup, str, str] | None = None  # (lookup, person, relation or "")
    notes: tuple[str, ...] = ()
    fresh: bool = False  # "a mug": another one than before, if there is one
    carried: str = ""  # "(the knife) in the cup"


@dataclass(frozen=True)
class _Clause:
    kind: str  # move, get, state, message, rules, there
    things: tuple[_Ref, ...] = ()
    place: _Ref = _Ref("")
    text: str | None = None
    notes: tuple[str, ...] = ()
    after: bool = False  # said as "after you ...", so it must belong to a message


class _Ask(Exception):
    def __init__(self, question: str, options: Iterable[str] = (), phrase: str = "", unfinished: bool = False) -> None:
        super().__init__(question)
        self.unfinished = unfinished  # a reading that leaves something hanging gives way to one that does not
        self.question, self.options, self.phrase = question, tuple(options), phrase


Found = list[tuple[Any, int]]


def _memo(fn: Callable[..., Iterable[tuple[Any, int]]]) -> Callable[..., Found]:
    def wrapped(self: _Parser, i: int, *args: Any) -> Found:
        key = (fn.__name__, i, args)
        if key not in self.seen:
            self.seen[key] = []
            found: Found = []
            for item in fn(self, i, *args):
                if item not in found:
                    found.append(item)
                    self.far = max(self.far, item[1])
            self.seen[key] = found
        return self.seen[key]
    return wrapped


class _Index:
    """Names -> objects. The colour or size in a name is kept apart, so "the box" fits every box."""

    def __init__(self, names: Mapping[str, tuple[str, ...]]) -> None:
        self.rows: dict[tuple[str, ...], list[tuple[str, frozenset[str], bool]]] = {}
        for obj, wordings in names.items():
            for wording in wordings:
                words = wording.lower().split()
                looks = []
                while len(words) > 1 and words[0] in _LOOKS:
                    looks.append(words.pop(0))
                head = words.index("of") - 1 if "of" in words[1:] else len(words) - 1  # "bars of soap"
                for word, plural in [(words[head], False), *((p, True) for p in _plural(words[head]))]:
                    self.rows.setdefault((*words[:head], word, *words[head + 1:]), []).append((obj, frozenset(looks), plural))
        self.longest = max(map(len, self.rows), default=0)

    def at(self, toks: list[_Tok], i: int) -> tuple[tuple[str, ...], int] | None:
        for n in range(min(self.longest, len(toks) - i), 0, -1):
            key = tuple(t.low for t in toks[i:i + n])
            if key in self.rows:
                return key, i + n
        return None

    def fits(self, key: tuple[str, ...], looks: tuple[str, ...]) -> tuple[tuple[str, ...], bool, tuple[str, ...]]:
        """Objects that fit, whether the word is a plural, and looks that the site does not record."""
        rows = self.rows[key]
        plural = all(p for _, _, p in rows)
        known = set().union(*(r[1] for r in rows))
        if not known:
            return tuple(dict.fromkeys(o for o, _, _ in rows)), plural, looks
        return tuple(dict.fromkeys(o for o, has, _ in rows if set(looks) <= has)), plural, ()


# --------------------------------------------------------------------------------------- the grammar
class _Parser:
    def __init__(self, text: str, vocab: Vocabulary) -> None:
        self.toks, self.v = _tokens(text), vocab
        self.seen: dict[Any, Found] = {}
        self.far = 0
        self.things, self.places = _Index(vocab.things), _Index(vocab.places)
        self.marks = _Index({m: (m,) for m in vocab.landmarks})
        self.states = [(tuple(w.split()), s.relation) for s in vocab.states for w in s.words]
        self.state_after = [(tuple(w.split()), s.relation) for s in vocab.states for w in s.after]
        self.people = {tuple(p.lower().split()): p for p in vocab.people}
        firsts: dict[str, list[str]] = {}
        for p in vocab.people:
            firsts.setdefault(p.lower().split()[0], []).append(p)
        self.people |= {(f,): ps[0] for f, ps in firsts.items() if len(ps) == 1 and (f,) not in self.people}
        self.audience = _set("|".join(vocab.audience))

    # -- small pieces: each returns every way to read what starts at i, as (value, next position)
    def low(self, i: int) -> str:
        return self.toks[i].low if i < len(self.toks) and not self.toks[i].quote else ""

    def one(self, i: int, phrases: Iterable[tuple[str, ...]]) -> list[int]:
        out = [i + len(p) for p in phrases if tuple(t.low for t in self.toks[i:i + len(p)] if not t.quote) == p]
        self.far = max([self.far, *out])
        return out

    def maybe(self, i: int, phrases: Iterable[tuple[str, ...]]) -> list[int]:
        return [*self.one(i, phrases), i]

    def words(self, i: int, j: int) -> str:
        return " ".join(t.raw for t in self.toks[i:j]).replace(" 's", "'s")

    def verb(self, i: int, table: Mapping[str, tuple[str, str]], form: str) -> list[int]:
        words = {"base": set(table), "ing": {v[0] for v in table.values()}, "done": {v[1] for v in table.values()}}
        return [i + 1] if self.low(i) in words[form] else []

    # -- people and remembered places
    @_memo
    def person(self, i: int) -> Iterable[tuple[Any, int]]:
        for n in (3, 2, 1):
            name = self.people.get(tuple(t.low for t in self.toks[i:i + n]))
            if name and len(self.toks) >= i + n:
                yield name, i + n
                return
        j = i
        while j < len(self.toks) and j < i + 3 and re.fullmatch(r"[A-Z][A-Za-z]+", self.toks[j].raw) \
                and (self.toks[j].low,) not in self.places.rows:
            j += 1
        if j > i:
            yield self.words(i, j), j

    @_memo
    def who(self, i: int) -> Iterable[tuple[Any, int]]:
        """(person, relation): "Ann", "Ann's son", "the son of Ann"."""
        for name, j in self.person(i):
            yield (name, ""), j
            if self.low(j) == "'s" and self.low(j + 1) in _KIN:
                yield (name, _KIN[self.low(j + 1)]), j + 2
        for j in self.maybe(i, (("the",),)):
            if self.low(j) in _KIN and self.low(j + 1) == "of":
                for name, k in self.person(j + 2):
                    yield (name, _KIN[self.low(j)]), k

    @_memo
    def remembered(self, i: int) -> Iterable[tuple[Any, int]]:
        """A place that memory has to supply: "wherever Ann works", "the city Ann works in", "Ann's office"."""
        for lookup in self.v.lookups:
            kinds = _set("|".join(("city", "town", "place", "location", *lookup.nouns)))
            verbs, nouns = _set("|".join(lookup.verbs)), _set("|".join(lookup.nouns or ("\0",)))
            starts = self.one(i, _set("where|wherever|to where|to wherever"))
            starts += [m for j in self.one(i, _set("the|whichever|whatever|which|any")) for k in self.one(j, kinds)
                       for m in self.maybe(k, _set("where|that|which|in which|in that"))]
            for j in starts:
                for who, k in self.who(j):
                    for m in self.one(k, verbs):
                        for end in self.maybe(m, _set("in|at|now|in now|at now|right now")):
                            yield self._fact(lookup, who, i, end), end
            for who, j in self.who(i):
                if self.low(j) == "'s":
                    for end in self.one(j + 1, nouns):
                        yield self._fact(lookup, who, i, end), end
            for j in self.maybe(i, (("the",),)):
                for k in self.one(j, nouns):
                    if self.low(k) == "of":
                        for who, end in self.who(k + 1):
                            yield self._fact(lookup, who, i, end), end

    def _fact(self, lookup: Lookup, who: tuple[str, str], i: int, j: int) -> _Ref:
        return _Ref(self.words(i, j), fact=(lookup, *who))

    # -- things and places by name
    @_memo
    def described(self, i: int) -> Iterable[tuple[Any, int]]:
        """Words that say where something is now, or which one it is. They are noted, never used to choose."""
        for start in self.maybe(i, _set("that is|which is|that are|which are|from|off|off of|,")):
            for j in self.one(start, _SIDES):
                yield self.words(i, j), j
            near = self.one(start, _NEAR)
            inside = [] if self.low(start - 1) in (",", "off") and start > i else self.one(  # "in a bowl, on the counter"
                start, _set("in|on|inside|from|at|of|on top of")) + ([start] if self.low(i) in ("from", "off") else [])
            for j in self.one(start, (("between",),)):
                for a in self.maybe(j, _set("the|a|an")):
                    for ix in (self.places, self.things, self.marks):
                        for k in self.one(got[1], _set("and|and the|and a")) if (got := ix.at(self.toks, a)) else []:
                            for iy in (self.places, self.things, self.marks):
                                if got := iy.at(self.toks, k):
                                    yield self.words(i, got[1]), got[1]
            for j, indexes in [*((j, (self.places, self.things, self.marks)) for j in near + inside)]:
                for k in self.maybe(j, _set("the|a|an|its|my|our")):
                    while self.low(k) in _LOOKS and not any(ix.at(self.toks, k) for ix in indexes):
                        k += 1
                    for ix in indexes:
                        got = ix.at(self.toks, k)
                        if got:
                            yield self.words(i, got[1]), got[1]

    @_memo
    def adjectives(self, i: int) -> Iterable[tuple[Any, int]]:
        """(looks, states) before a name, as many as there are."""
        yield ((), ()), i
        ends: list[tuple[tuple, tuple, int]] = []
        if self.low(i) in _LOOKS:
            ends.append(((self.low(i),), (), i + 1))
        for words, relation in self.states:
            ends += [((), (relation,), j) for j in self.one(i, (words,))]
        for looks, states, j in ends:
            for k in {j, *self.one(j, _set(",|and|, and"))}:
                for (more, also), end in self.adjectives(k):
                    yield (looks + more, states + also), end

    @_memo
    def thing(self, i: int) -> Iterable[tuple[Any, int]]:
        for j in self.one(i, _set("it|them|that|this|these|those|both of them|them both|all of them|both|the two of them|they|"
                                  "the item|the items|the object|the objects")):
            yield _Ref(self.words(i, j), pronoun=True), j
        for j in self.one(i, _set("everything|all of the things|all the things|all things|every item|all items|"
                                  "all the items|all of it")):
            yield _Ref(self.words(i, j), tuple(self.v.things), "all"), j
        starts: list[tuple[int, int | str | None, bool]] = [(j, None, False) for j in self.maybe(i, _set(
            "the|this|that|my|our|these|those"))]
        starts += [(j, None, True) for j in self.one(i, _set("a|an|another|some"))]
        starts += [(j, "both", False) for j in self.one(i, _set("both|both the|both of the|the pair of"))]
        starts += [(j, "all", False) for j in self.one(i, _set("all|all the|all of the|every|each|each of the"))]
        starts += [(j, 2, True) for j in self.one(i, _set("a pair of|a couple of|a couple"))]
        for j in self.maybe(i, _set("the|these|those|all")):
            number = _NUMBERS.get(self.low(j)) or (int(self.low(j)) if re.fullmatch(r"[1-9]", self.low(j)) else None)
            if number:
                starts.append((j + 1, number, True))
        for j, count, fresh in starts:
            for (looks, states), k in self.adjectives(j):
                got = self.things.at(self.toks, k)
                if got is None:
                    continue
                key, end = got
                fits, plural, extra = self.things.fits(key, looks)
                wanted = count if count is not None else "all" if plural else 1
                notes = tuple(f"the site does not record \"{w}\"" for w in extra)
                base = _Ref(self.words(i, end), fits, wanted, states, notes=notes, fresh=fresh)
                yield from self._after_thing(base, i, end, ())
                break_at = (words for words, _ in self.state_after)
                for m in self.one(end, tuple(break_at)):
                    relation = next(r for w, r in self.state_after if w == tuple(t.low for t in self.toks[end:m]))
                    yield from self._after_thing(_Ref(self.words(i, m), fits, wanted, (*states, relation), notes=notes,
                                                      fresh=fresh), i, m, ())
        yield from self.numbered(i)

    def _after_thing(self, ref: _Ref, i: int, j: int, _: tuple) -> Iterable[tuple[_Ref, int]]:
        yield ref, j
        for text, k in self.described(j):
            if self.low(j) != "of":  # "a box of keys" says what is in it
                noted = _with(ref, notes=(*ref.notes, f'passed over "{text}"'))
                if re.match(r"(in|on|inside|on top of) ", text) and self.inside_movable(j, k):
                    noted = _with(noted, carried=text)
                yield noted, k
                for more, m in self.described(k):  # "from the sink by the window"
                    yield _with(noted, notes=(*noted.notes, f'passed over "{more}"')), m
        if self.v.inside and self.v.containers & set(ref.fits):
            for held, k in self.holding(j):
                yield _with(ref, holds=(held,), phrase=self.words(i, k)), k

    def inside_movable(self, i: int, j: int) -> bool:
        """Do the words i to j end in the name of something that can itself be moved?"""
        return any((got := self.things.at(self.toks, k)) and got[1] == j for k in range(i, j))

    @_memo
    def holding(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "with a knife in it" """
        for j in self.one(i, _set("with|containing|, containing|holding|, with|that has|that contains|full of|which has|that is holding")):
            for held, k in self.thing(j):
                if held.pronoun or held.holds:
                    continue
                for end in self.maybe(k, _set("in it|inside|inside it|inside of it|in|on it|in them|on top|on top of it|within|in side")):
                    yield held, end

    def numbered(self, i: int) -> Iterable[tuple[_Ref, int]]:
        """ "parcels 1 and 2" """
        for j in self.maybe(i, (("the",),)):
            for key in {k[:-1] for k in self.things.rows if len(k) > 1 and k[-1].isdigit()}:
                heads = [(*key[:-1], p) for p in _plural(key[-1])]
                for k in self.one(j, heads):
                    found: list[str] = []
                    while (*key, self.low(k)) in self.things.rows:
                        found += [o for o, _, _ in self.things.rows[(*key, self.low(k))]]
                        end = k + 1
                        k = max(self.one(end, _set(",|and|, and|&")), default=len(self.toks))
                    if len(found) > 1:
                        yield _Ref(self.words(i, end), tuple(found), "all"), end

    @_memo
    def things_list(self, i: int) -> Iterable[tuple[Any, int]]:
        for ref, j in self.thing(i):
            yield (ref,), j
            if ref.notes and re.match(r'passed over "(in|on|at|inside) ', ref.notes[-1]):
                continue  # "put A in X and B in Y" is two moves, not a list of things to go to Y
            for k in self.one(j, _set("and|,|, and|&|plus|as well as|along with|together with")):
                for rest, end in self.things_list(k):
                    yield (ref, *rest), end

    @_memo
    def place(self, i: int) -> Iterable[tuple[Any, int]]:
        for j in self.one(i, _set("there|that place|the same place|over there")):
            yield _Ref(self.words(i, j), pronoun=True), j
        yield from self.remembered(i)
        for j in self.maybe(i, _set("the|a|an|my|our|that|this|its|one of the|any")):
            for j2 in self.maybe(j, _PARTS):
                for j3 in self.maybe(j2, _set("the|a|an")) if j2 > j else [j2]:
                    for (looks, states), k in self.adjectives(j3):
                        got = self.places.at(self.toks, k)
                        if got is None or states:
                            continue
                        key, end = got
                        fits, _, extra = self.places.fits(key, looks)
                        ref = _Ref(self.words(k, end), fits,
                                   notes=tuple(f"the site does not record \"{w}\"" for w in extra))
                        yield ref, end
                        for text, m in self.described(end):
                            yield _with(ref, notes=(*ref.notes, f'passed over "{text}"')), m
        if self.v.inside:
            for ref, j in self.thing(i):
                if self.v.containers & set(ref.fits) and not ref.holds and ref.count == 1:
                    yield _with(ref, fits=tuple(f for f in ref.fits if f in self.v.containers)), j

    @_memo
    def destination(self, i: int) -> Iterable[tuple[Any, int]]:
        """A preposition and a place, or a word that needs none ("there", "wherever Ann works")."""
        for j in self.one(i, _PREP):
            yield from self.place(j)
        for ref, j in self.place(i):
            if ref.pronoun or self.low(i) in ("wherever", "where"):
                yield ref, j

    # -- clauses
    @_memo
    def clause(self, i: int, form: str) -> Iterable[tuple[Any, int]]:
        for start in self.polite(i):
            for value, j in [*self.moves(start, form), *self.others(start, form)]:
                for end in self.ending(j):
                    yield value, end

    def polite(self, i: int) -> list[int]:
        out, todo = [], [i]
        while todo:
            j = todo.pop()
            if j not in out:
                out.append(j)
                todo += self.one(j, _START)
                if j > i:
                    todo += self.one(j, _set(",|!|."))
        return out

    def ending(self, i: int) -> list[int]:
        out, todo = [], [i]
        while todo:
            j = todo.pop()
            if j not in out:
                out.append(j)
                todo += [k for comma in self.maybe(j, _set(",|.|!|?|-")) for k in self.one(comma, _END)]
        return out

    @_memo
    def moves(self, i: int, form: str) -> Iterable[tuple[Any, int]]:
        """One or more moves with the same verb, as a tuple of clauses."""
        for j in self.verb(i, _VERBS, form):
            for k in self.maybe(j, _PARTICLES):
                for m, end in self.placed(k):
                    yield m, end
                # "pick it up and put in the sink"
                for place, end in self.destination(k):
                    yield (_Clause("move", (_Ref("them", pronoun=True),), place),), end
        for place, verbs in self.v.place_verbs.items():
            for wording in verbs:
                first, *rest = wording.split()
                forms = {"base": first, "ing": _VERBS.get(first, (first + "ing",))[0], "done": first + "ed"}
                if self.low(i) != forms[form]:
                    continue
                target = _Ref(place, (place,))
                for j in self.one(i + 1, (tuple(rest),)) if rest else [i + 1]:
                    yield (_Clause("move", (_Ref("them", pronoun=True),), target),), j
                    for things, k in self.things_list(j):
                        yield (_Clause("move", things, target),), k
                        for where, end in self.destination(k):
                            yield (_Clause("move", things, where),), end
                for things, j in self.things_list(i + 1) if rest else []:
                    for k in self.one(j, (tuple(rest),)):
                        yield (_Clause("move", things, target),), k
        if form == "base":
            yield from self.wishes(i)

    @_memo
    def placed(self, i: int) -> Iterable[tuple[Any, int]]:
        """things, place, and further "things place" pairs that share the verb"""
        for things, j in self.things_list(i):
            for k in [*self.maybe(j, _PARTICLES), *(self.one(j, _set(",")) if things[-1].holds else [])]:
                for place, m in self.destination(k):
                    held: list[tuple[tuple[_Ref, ...], int]] = [((), m)]
                    if self.v.inside and len(things) == 1 and self.v.containers & set(things[0].fits):
                        held += [((h,), e) for h, e in self.holding(m)]
                    for holds, end in held:
                        whole = (_with(things[0], holds=things[0].holds + holds), *things[1:]) if holds else things
                        first = _Clause("move", whole, place)
                        yield (first,), end
                        for n in self.one(end, _set("and|, and|,|then|, then|and then|, and then")):
                            for rest, last in self.placed(n):
                                yield (first, *rest), last

    @_memo
    def wishes(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "I need the box in York", "the box should go to York", "York is where the box belongs" """
        passive = _set("|".join(v[1] for v in _VERBS.values()))
        wants, sure = self.one(i, _WANT), self.one(i, _SURE)
        for start in {i, *wants}:
            for things, j in self.things_list(start):
                links = [(m, True) for k in self.one(j, _MUST) for g in self.maybe(k, _GOES)
                         for m in {g, *(p for p in self.one(g, passive) if g > k)}]
                links += [(k, True) for k in self.one(j, _set("goes|go|belongs|belong"))]
                if start in wants:
                    links += [(j, True)] + [(k, True) for t in self.maybe(j, _set("to be")) for k in self.one(t, passive)]
                    links += [(k, True) for k in self.one(j, _set("to be|to go|to end up|over"))]
                if start in sure:
                    links += [(m, True) for k in self.one(j, _set("is|are|gets|get|ends up|end up"))
                              for m in self.maybe(k, passive)]
                if start == i and self.one(j, _set("to|into")):
                    links.append((j, False))
                for k, _ in links:
                    for m in self.maybe(k, _PARTICLES):
                        for place, end in self.destination(m):
                            first = _Clause("move", things, place)
                            yield (first,), end
                            for n in self.one(end, _set("and|, and|,|then|, then")):
                                for rest, last in [*self.wishes(n), *(self.linked(n) if start in wants else [])]:
                                    yield (first, *rest), last
        for place, j in self.place(i):
            for k in self.one(j, _set("is where")):
                for things, m in self.things_list(k):
                    for n in self.one(m, _set("should go|goes|go|belongs|belong|needs to go|need to go|should be|"
                                              "needs to be|has to go|must go|ought to go|should end up")):
                        yield (_Clause("move", things, place),), n
        for place, j in self.destination(i):  # "in York, put the box"
            for k in self.maybe(j, _set(",")):
                for m in self.verb(k, _VERBS, "base"):
                    for things, end in self.things_list(m):
                        yield (_Clause("move", things, place),), end

    @_memo
    def linked(self, i: int) -> Iterable[tuple[Any, int]]:
        """The second half of "I want A moved to Oxford and B moved to Leeds"."""
        for things, j in self.things_list(i):
            for k in self.maybe(j, _set("|".join(v[1] for v in _VERBS.values()))):
                for place, end in self.destination(k):
                    yield (_Clause("move", things, place),), end

    @_memo
    def others(self, i: int, form: str) -> Iterable[tuple[Any, int]]:
        for j in self.verb(i, _GET, form):
            for k in self.maybe(j, _set("up|out")):
                for things, m in self.things_list(k):
                    for end in self.maybe(m, _set("up")):
                        yield (_Clause("get", things),), end
        for j in self.one(i, _set("find out|look up|check|work out|see|figure out|find")) if form == "base" else []:
            for ref, end in self.remembered(j):
                yield (_Clause("there", place=ref),), end
        for state in self.v.states:
            for wording in state.verbs:
                first, *rest = wording.split()
                forms = {"base": first, "ing": re.sub(r"e$", "", first) + "ing", "done": re.sub(r"e$", "", first) + "ed"}
                if self.low(i) != forms[form]:
                    continue
                for j in self.one(i + 1, (tuple(rest),)) if rest else [i + 1]:
                    for things, k in [*self.things_list(j), ((_Ref("them", pronoun=True),), j)]:
                        for m in self.maybe(k, (tuple(rest),)) if rest else [k]:
                            did = _Clause("state", things, text=state.relation)
                            if m > i + 1 or things[0].pronoun:
                                yield (did,), m
                            for where, end in [e for p in self.one(m, _set("in|with|inside|using|on|under|at|by using"))
                                               for e in self.place(p)]:
                                if set(where.fits) & set(state.where):
                                    yield (did,), end
                    for k in self.one(j, _set("and|,|, and|and then")):  # "wash and dry the mug"
                        for value, end in [*self.moves(k, form), *self.others(k, form)]:
                            first, *more = value
                            if first.things and not any(t.pronoun for t in first.things):
                                same = _Clause(first.kind, (_Ref("them", pronoun=True),), first.place, first.text)
                                yield (_Clause("state", first.things, text=state.relation), same, *more), end
        if form == "base":
            yield from self.messages(i)
            yield from self.conditions(i)

    @_memo
    def time(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "when it's done": the message always comes last, so this changes nothing."""
        for j in self.one(i, _set("when|once|after|as soon as|after that|whenever")):
            for k in self.maybe(j, _DONE_WHAT):
                for m in self.maybe(k, _set("is|are|has|have|has been|have been|is all|are all|have all")):
                    for end in self.one(m, _DONE):
                        yield None, end
        for j in self.one(i, _set("afterwards|afterward|after|at the end|when done|at the very end|when finished")):
            yield None, j

    @_memo
    def messages(self, i: int) -> Iterable[tuple[Any, int]]:
        for value, j in self._message(i):
            yield value, j
            for _, end in self.time(j):
                yield value, end

    def _message(self, i: int) -> Iterable[tuple[tuple[_Clause, ...], int]]:
        heads: list[tuple[int, bool]] = []  # (position, whether more must follow)
        for j in self.one(i, _TELL):
            for k in self.one(j, self.audience):
                if self.low(i) == "let":
                    heads += [(m, False) for m in self.one(k, _set("know|know about it"))]
                else:
                    heads.append((k, False))
        for j in self.one(i, _NOTE):
            heads.append((j, False))
            heads += [(k, False) for m in self.one(j, _set("to|for|with")) for k in self.one(m, self.audience)]
        for j in self.one(i, _GIVE):
            for k in self.one(j, self.audience):
                heads += [(m, False) for m in self.one(k, _A_NOTE)]
        for j in self.one(i, _set("send|say|post|write|message|text")):
            if j < len(self.toks) and self.toks[j].quote:
                quoted = (_Clause("message", text=self.toks[j].raw),)
                yield quoted, j + 1
                for m in self.one(j + 1, (("to",),)):
                    for k in self.one(m, self.audience):
                        yield quoted, k
        for j, _ in heads:
            yield (_Clause("message", text=DEFAULT_MESSAGE),), j
            for k in self.maybe(j, _set("that|saying|saying that|to say|to say that|:|, saying|with|that says")):
                if k < len(self.toks) and self.toks[k].quote:
                    yield (_Clause("message", text=self.toks[k].raw),), k + 1
                for m in self.one(k, _DONE_WHAT):  # "it is done" says no more than the usual message
                    for n in self.one(m, _set("is|are|has been|have been|is all|are all")):
                        for end in self.one(n, _DONE):
                            words = self.words(k, end) if self.low(k) in ("the", "everything") else DEFAULT_MESSAGE
                            yield (_Clause("message", text=words),), end
                if k > j and k < len(self.toks) and not self.toks[k].quote and self.low(k) not in ("it", "that", "this"):
                    end = k
                    while end < len(self.toks) and (self.low(end) not in {"and", "then", "when", "once", "after", "but",
                                                                          "if", "unless"}) \
                            and self.toks[end].low not in set(",.;!?\""):
                        end += 1
                    if end > k:
                        yield (_Clause("message", text=self.words(k, end)),), end

    @_memo
    def conditions(self, i: int) -> Iterable[tuple[Any, int]]:
        said = _Clause("rules")
        it = _set("it|that|this|to do so|to|so|it to happen|the move")
        for start in self.maybe(i, _set("but|and|check first and")):
            for j in self.one(start, _set("if|only if|as long as|so long as|provided|provided that|providing|assuming|"
                                          "check that|check whether|check if|make sure|make sure that|only when")):
                for k in self.one(j, _set("it|that|this|doing so|the move")):
                    for m in self.one(k, (("is",),)):
                        for end in self.one(m, _ALLOWED):
                            yield (said,), end
                for k in self.one(j, _RULES):
                    for m in self.one(k, _set("allow|permit|allows|permits|say so|say it is ok|says so")):
                        for end in self.maybe(m, it):
                            yield (said,), end
                for end in self.one(j, _set("allowed|permitted")):
                    yield (said,), end
            for j in self.one(start, _set("check|consult|look at|follow|respect")):
                for k in self.one(j, _RULES):
                    yield (said,), k
                    for end in self.one(k, _set("first|beforehand|before you start")):
                        yield (said,), end

    # -- the whole request
    def readings(self, i: int = 0, done: tuple[_Clause, ...] = ()) -> Iterable[tuple[_Clause, ...]]:
        for start in {i, *self.one(i, (("to",),))} if not done else {i}:
            for value, j in self.clause(start, "base"):
                yield from self.rest(j, done + value)
            if not done:
                for value, j in self.clause(start, "ing"):
                    yield from self.rest(j, value)
        for j in self.polite(i) if not done else [i]:  # "once you've moved the box to York, tell the team"
            for value, k in self.afterwards(j):
                if not done:
                    for m in self.maybe(k, _set(",")):
                        for message, end in self.messages(m):
                            yield from self.rest(end, value + message)
            for _, k in self.time(j):  # "once that's done, let me know"
                if done:
                    for m in self.maybe(k, _set(",")):
                        for value, end in self.clause(m, "base"):
                            yield from self.rest(end, done + value)

    @_memo
    def afterwards(self, i: int) -> Iterable[tuple[Any, int]]:
        for j in self.one(i, _set("after|once|when|as soon as")):
            for k, form in [(j, "ing"), *((k, "base") for k in self.one(j, (("you",),))),
                            *((k, "done") for k in self.one(j, _set("you have|you are done")))]:
                for value, end in self.clause(k, form):
                    if all(c.kind == "move" for c in value):
                        yield value, end

    def rest(self, i: int, done: tuple[_Clause, ...]) -> Iterable[tuple[_Clause, ...]]:
        self.far = max(self.far, i)
        if all(t.low in ".!?;" and not t.quote for t in self.toks[i:]):
            yield done
            return
        if done[-1].kind == "message":
            for value, j in self.afterwards(i):
                yield from self.rest(j, done + value)
        starts = set()
        for j in {k for p in (",", ".", ";", "!") for k in self.one(i, ((p,),))} | {i}:
            starts |= {j} if j > i else set()
            for k in self.one(j, _JOIN):
                if done[-1].kind == "message" and self.low(k - 1) == "to":
                    continue  # "tell the team to move the box" is not a request to move it
                starts |= {k, *self.one(k, (("," ,),)), *(m for c in self.maybe(k, _set(",")) for m in self.one(c, _JOIN))}
        if done[-1].kind == "rules":  # "if it is allowed move the box"
            starts.add(i)
        for value, j in self.conditions(i):
            for end in self.ending(j):
                yield from self.rest(end, done + value)
        for j in starts:
            yield from self.readings(j, done)


def _with(ref: _Ref, **new: Any) -> _Ref:
    return _Ref(**{**{f: getattr(ref, f) for f in ref.__dataclass_fields__}, **new})


# -------------------------------------------------------------------------------- from words to a request
class _Meaning:
    """Carry out the clauses on paper, in order, so that "it" and "there" find what they stand for."""

    def __init__(self, vocab: Vocabulary, answers: Mapping[str, str]) -> None:
        self.v, self.answers = vocab, answers
        self.where: dict[str, str] = {}
        self.goal: set[tuple[str, ...]] = set()
        self.facts: dict[tuple[str, str, str], Fact] = {}
        self.last: tuple[str, ...] = ()
        self.holder = ""  # the container that the last things were put into: "them" may mean both
        self.last_place: tuple[str, str] | None = None
        self.used: set[str] = set()
        self.waiting: dict[str, str] = {}  # picked up, and not yet put anywhere
        self.message: str | None = None
        self.rules = False
        self.notes: list[str] = []

    def alike(self, objects: Iterable[str]) -> bool:
        return self.v.any_copy and len({tuple(self.v.things[o]) for o in objects}) == 1

    def pick(self, ref: _Ref) -> tuple[str, ...]:
        self.notes += ref.notes
        if ref.carried:
            raise _Ask(f'"{ref.phrase} {ref.carried}": should only {ref.phrase} be moved, or both together?')
        if ref.pronoun:
            if not self.last:
                raise _Ask(f'What does "{ref.phrase}" stand for?')
            if len(self.last) > 1 and ref.phrase.lower() in _ONE:
                raise _Ask(f'Which one is "{ref.phrase}"?', self.last, ref.phrase)
            return (*self.last, self.holder) if self.holder and ref.phrase.lower() not in _ONE else self.last
        fits = ref.fits
        answer = self.answers.get(ref.phrase)
        if answer in fits and ref.count == 1:
            fits = (answer,)
        elif answer in fits:
            fits = tuple(o for o in fits if self.v.things[o] == self.v.things[answer])
        if not fits:
            raise _Ask(f'I know of no "{ref.phrase}" here.')
        if ref.count == "all":
            got = fits if len(fits) == len(self.v.things) or not self.v.any_copy or self.alike(fits) else ()
        elif len(fits) == (2 if ref.count == "both" else ref.count):
            got = fits
        elif self.alike(fits) and (2 if ref.count == "both" else int(ref.count)) < len(fits):
            wanted = 2 if ref.count == "both" else int(ref.count)
            order = sorted(fits, key=lambda o: (not any((s, o) in self.goal for s in ref.states),
                                                (o in self.used) == ref.fresh))
            got = tuple(order[:wanted])
        else:
            got = ()
        if not got:
            raise _Ask(f'Which do you mean by "{ref.phrase}"?', fits, ref.phrase)
        self.used |= set(got)
        for obj in got:
            for relation in ref.states:
                self.make(relation, obj)
        for held in ref.holds:
            if len(got) != 1:
                raise _Ask(f'What is inside what in "{ref.phrase}"?')
            for obj in self.pick(held):
                self.put(obj, got[0], str(self.v.inside))
        return got

    def make(self, relation: str, obj: str) -> None:
        state = next(s for s in self.v.states if s.relation == relation)
        for other in state.undone_by:
            if (other, obj) in self.goal:
                raise _Ask(f"Should {obj} end up {relation} or {other}?", (relation, other))
        self.goal.add((relation, obj))

    def put(self, obj: str, place: str, relation: str) -> None:
        if self.where.get(obj, place) != place:
            raise _Ask(f"Where should {obj} end up?", (self.where[obj], place))
        if obj == place:
            raise _Ask(f"{obj} cannot be put into itself.")
        self.where[obj] = place
        self.goal.add((relation, obj, place))

    def find(self, ref: _Ref) -> tuple[str, str]:
        """The place, and the relation it takes."""
        self.notes += ref.notes
        if ref.pronoun:
            if self.last_place is None:
                raise _Ask(f'Which place is "{ref.phrase}"?')
            return self.last_place
        if ref.fact:
            lookup, name, relation = ref.fact
            if relation and not self.v.family:
                raise _Ask(f"Who is {name}'s {relation}?")
            if ref.fact[1:] and (key := (lookup.question, name, relation)) not in self.facts:
                slot = "?place" + (str(len(self.facts) + 1) if self.facts else "")
                question = lookup.question if relation else lookup.question.replace("{who}", name)
                kin = Kin(name, relation, self.v.family) if relation else None
                self.facts[key] = Fact(slot, question, lookup.choices, kin, tuple(
                    v for other in self.v.lookups for v in other.verbs if other.question != lookup.question and v not in lookup.verbs))
            self.last_place = self.facts[key].name, self.v.at
            return self.last_place
        fits = ref.fits
        if self.answers.get(ref.phrase) in fits:
            fits = (self.answers[ref.phrase],)
        if fits and all(f in self.v.things for f in fits):
            self.last_place = self.pick(_with(ref, fits=fits, fresh=False, notes=()))[0], str(self.v.inside)
            return self.last_place
        if len(fits) != 1:
            raise _Ask(f'Which place do you mean by "{ref.phrase}"?' if fits else f'I know of no "{ref.phrase}" here.',
                       fits, ref.phrase)
        self.last_place = fits[0], self.v.at
        return self.last_place

    def run(self, clauses: tuple[_Clause, ...]) -> None:
        for c in clauses:
            if c.kind == "message":
                if self.message is not None:
                    raise _Ask("Only one message can be sent. What should it say?")
                self.message = c.text
            elif c.kind == "rules":
                self.rules = True
            elif c.kind == "there":
                self.find(c.place)
            else:
                things = tuple(dict.fromkeys(o for ref in c.things for o in self.pick(ref)))
                if c.kind == "get":
                    self.waiting |= {o: " and ".join(r.phrase for r in c.things) for o in things}
                elif c.kind == "state":
                    for obj in things:
                        self.make(str(c.text), obj)
                        self.waiting.pop(obj, None)
                else:
                    place, relation = self.find(c.place)
                    for obj in things:
                        if self.where.get(obj) in things:  # it goes along inside the other one
                            self.waiting.pop(obj, None)
                            continue
                        self.put(obj, place, relation)
                        self.waiting.pop(obj, None)
                self.last = things
                self.holder = place if c.kind == "move" and place in self.v.things else ""
        if self.waiting:
            raise _Ask(f"What should happen with {next(iter(self.waiting.values()))}?", unfinished=True)
        if not self.goal:
            raise _Ask("What should be moved, and where to?")


def read(text: str, vocab: Vocabulary, *, policy: Mapping[str, Any] | None = None,
         policy_text: tuple[str, str] | None = None, answers: Mapping[str, str] | None = None) -> Reading:
    """The one thing the text asks for, or the question that has to be settled first.

    ``policy`` is the site's own rules; it is always checked when given. ``answers`` settles an earlier question:
    {"table": "coffee_table"}, with ``Reading.phrase`` as the key.
    """
    if not text.strip() or len(text) > MAX_CHARS:
        return Reading(None, "What should be done?" if not text.strip() else "Please give one short request.")
    parser = _Parser(text, vocab)
    if "?" in text and not {t.low for t in parser.toks} & {"can", "could", "would", "will", "mind", "please"}:
        return Reading(None, "Is that a question, or should I do it?")
    readings = list(islice(parser.readings(), MAX_READINGS + 1))
    if not readings:
        rest = parser.words(parser.far, len(parser.toks))
        return Reading(None, f'I could not work out "{rest.rstrip(" .!?,;")}".' if re.search(r"\w", rest)
                       else "What should be moved, and where to?")
    if len(readings) > MAX_READINGS:
        return Reading(None, "This is too long for me to read safely. Please split it up.")
    meanings: list[tuple[Request, tuple[str, ...]]] = []
    asks: list[_Ask] = []
    for clauses in dict.fromkeys(readings):
        meaning = _Meaning(vocab, answers or {})
        try:
            meaning.run(clauses)
            if meaning.rules and policy is None:
                raise _Ask("You asked for the rules to be checked, but I was given none. Is this allowed?")
        except _Ask as ask:
            asks.append(ask)
            continue
        request = Request(text, frozenset(meaning.goal), tuple(meaning.facts.values()), policy, policy_text,
                          meaning.message or "")
        if all(request != other for other, _ in meanings):
            if len(meaning.where) > 1 and any(t.low in ("then", "first", "next", "after") for t in parser.toks):
                meaning.notes.append("the order of the moves is not kept, only where everything ends up")
            meanings.append((request, tuple(dict.fromkeys(meaning.notes))))
    if meanings:
        asks = [a for a in asks if not a.unfinished]
    if asks:
        best = max(asks, key=lambda a: len(a.options))
        return Reading(None, best.question, best.options, best.phrase)
    if len(meanings) > 1:
        return Reading(None, "I can read this in more than one way. Which is right?",
                       tuple(describe(r) for r, _ in meanings))
    return Reading(meanings[0][0], notes=meanings[0][1])


def carry_out_text(agent: JoinedAgent, text: str, vocab: Vocabulary, **options: Any) -> Result:
    """Read the text and let the agent do it. ``options`` go to ``read``. Nothing is touched unless it was understood.

    The safety check sees the text first, so a message that needs a person is never answered with "which box?".
    """
    if route := agent.safety(text):
        return Result("ask", f"safety: {route}")
    reading = read(text, vocab, **options)
    if reading.request is None:
        listed = f" ({', '.join(reading.options)})" if reading.options else ""
        return Result("ask", reading.question + listed)
    result = agent.run(reading.request)
    result.trace[:0] = [f"understood: {describe(reading.request)}", *(f"note: {n}" for n in reading.notes)]
    return result


def describe(request: Request) -> str:
    """The request in plain words, to show before the work starts."""
    facts = {f.name: f'the answer to "{f.question.replace("{who}", f"{f.who.of}'s {f.who.relation}" if f.who else "")}"'
             for f in request.facts}
    parts = [f"{a[1]} {a[0]} {facts.get(a[2], a[2])}" if len(a) == 3 else f"{a[1]} {a[0]}" for a in sorted(request.goal)]
    return "; ".join(parts) + (f'; then send "{request.message}"' if request.message else "")
