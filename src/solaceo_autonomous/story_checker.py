"""An independent second reading of a family story, to catch wrong answers Solaceo cannot see itself.

Two methods that start from the same extracted chain of relations agree on the same wrong answer.
This checker shares nothing with them: it takes no model output except the final answer, uses no
extracted chain and no learned rule table. It reads the original story with fixed English patterns,
builds the families that fit every sentence it could read, and works out how the two people are
related in each of them.

``check(story, people, answer)`` returns the ``check`` field that ``confidence.decide`` understands:

* ``passed``: every family that fits the story gives this answer (or gives this relation, when the
  story never says whether the person is a man or a woman);
* ``failed``: no family that fits the story gives this answer;
* ``open``: the answer fits, but so does another one (``ambiguous``), or it is a loose word for someone
  related only by a marriage the story does not state (a child's other parent's father as "father");
* ``not_checked``: the story could not be read well enough or contradicts itself.

Family assumptions, the same as the puzzles': one marriage per person, brothers and sisters share both
parents, and an aunt or uncle is a parent's sister or brother. A grandparent, aunt or uncle can be on
either side unless the story says which; both sides are tried. Standard library only, deterministic.
"""
from __future__ import annotations

import re
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = "solaceo-story-check-v1"
MAX_FAMILIES = 512

# word -> (relation, gender of the person it names)
WORDS = {
    "mother": ("parent", "f"), "mom": ("parent", "f"), "mum": ("parent", "f"),
    "father": ("parent", "m"), "dad": ("parent", "m"), "parent": ("parent", None),
    "son": ("child", "m"), "daughter": ("child", "f"), "child": ("child", None), "children": ("child", None),
    "brother": ("sibling", "m"), "sister": ("sibling", "f"), "sibling": ("sibling", None),
    "husband": ("spouse", "m"), "wife": ("spouse", "f"),
    "grandmother": ("grandparent", "f"), "grandma": ("grandparent", "f"),
    "grandfather": ("grandparent", "m"), "grandpa": ("grandparent", "m"), "grandad": ("grandparent", "m"),
    "granddad": ("grandparent", "m"),
    "grandson": ("grandchild", "m"), "granddaughter": ("grandchild", "f"), "grandchild": ("grandchild", None),
    "aunt": ("pibling", "f"), "uncle": ("pibling", "m"),
    "niece": ("nibling", "f"), "nephew": ("nibling", "m"), "kid": ("child", None),
    "mother-in-law": ("parent-in-law", "f"), "father-in-law": ("parent-in-law", "m"),
    "daughter-in-law": ("child-in-law", "f"), "son-in-law": ("child-in-law", "m"),
    "sister-in-law": ("sibling-in-law", "f"), "brother-in-law": ("sibling-in-law", "m"),
}
NAMES = {  # relation -> the word for a man, the word for a woman
    "parent": ("father", "mother"), "child": ("son", "daughter"), "sibling": ("brother", "sister"),
    "spouse": ("husband", "wife"), "grandparent": ("grandfather", "grandmother"),
    "grandchild": ("grandson", "granddaughter"), "pibling": ("uncle", "aunt"), "nibling": ("nephew", "niece"),
    "parent-in-law": ("father-in-law", "mother-in-law"), "child-in-law": ("son-in-law", "daughter-in-law"),
    "sibling-in-law": ("brother-in-law", "sister-in-law"),
}
ANSWERS = {word: (relation, "mf"[i]) for relation, pair in NAMES.items() for i, word in enumerate(pair)}

REL = "(?:" + "|".join(sorted(WORDS, key=len, reverse=True)) + ")"
N = r"\[([^\]]+)\]"
MOD = (r"(?:(?:own|other|another|favorite|lovely|dear|beloved|two|three|older|younger|oldest|youngest|little|big|"
       r"baby|new|paternal|maternal|twin|only|brand|first|second|newborn|newly born|first born|adoring|loving|young|"
       r"wonderful|unfriendly|handsome|caring|adult|beautiful|annoying|sick|proud|sweet|great|good|smart|happy|wise|"
       r"elderly) )*")
JOIN = r"(?:\s*,\s*and\s+|\s*,\s*|\s+and\s+)"
NOT_OWNER = r"(?!\s*'s\s+" + MOD + REL + r"s?\b)"
# One or more names after a relation word: "her brothers [A] and [B]", "his sister, [A]".
AFTER = re.compile(r"(?:\s*'s(?=\s*,?\s*\[)|\s*'s name)?\s*[,:]?\s*(?:(?:is|was)\s+(?:named\s+|called\s+)?(?=\[[^\]]+\]\s*(?!'s)))?"
                   r"(?:(?:named|names|called|namely called|whose name is)\s+)?" + N)
MORE = re.compile(JOIN + N + NOT_OWNER)
SWITCH = re.compile(JOIN + r"(?:(his|her|their)\s+)?(" + MOD + r")(" + REL + r")s?\b", re.I)
OWNED = re.compile(N + r"(?:\s*'s\s+|\s+(?=" + REL + r"\s*(?:,|\[|is\b)))(" + MOD + ")(" + REL + r")s?\b(?!-)", re.I)
PRONOUN = re.compile(r"\b(his|her|their)\s+(" + MOD + ")(" + REL + r")s?\b(?!-)", re.I)
# Up to four plain words that describe someone: "the drunken, deadbeat", "a man named", "the marvelous".
SOME = r"(?:(?!" + REL + r"\b|of\b|and\b|his\b|her\b|their\b|to\b|not\b)[a-z-]+,?\s+){0,4}"
OF = re.compile(N + r"(?:\s*,)?\s*(?:who\s+)?(?:(?:is|was|us|being)\s+)?" + SOME + "()(" + REL + r")\s+of\s+" + SOME + N, re.I)
ALSO_OF = re.compile(r"\s*,?\s*and\s+" + SOME + "(" + REL + r")\s+of\s+" + SOME + N, re.I)
OF_BABY = re.compile(N + r"\s+(?:is|was)\s+" + SOME + r"(mother|father)\s+of\s+(?:a|an|his|her)\s+" + SOME
                     + r"(son|boy|daughter|girl|child)\s+" + SOME + N, re.I)
WELCOMED = re.compile(N + r"[^\[\]]*\b(?:the couple|they)\s+(?:had|welcomed)\s+" + N, re.I)
HAS = re.compile(r"\b(?:has|have|had|raised|(?:man|woman|boy|girl|guy|lady|person) with|having|such)\s+"
                 r"(?:a|an|one|two|three|\d|a few)?\s*(" + MOD + ")(" + REL + r")s?\b(?:\s+(?:who|that)\s+[a-z ]{1,30}?(?=named|called))?", re.I)
BIRTH = re.compile(r"\bbirth to a (son|boy|daughter|girl)\b.*?\bnamed (?:him |her )?" + N, re.I)
THEIR_PARENT = re.compile(N + r"\s+and\s+" + N + r"[^\[\]]*?\btheir\s+(?:mother|father|mom|dad|parents)\b", re.I)
SIBLINGS = re.compile(N + r"\s+and\s+" + N + r"\s*,?\s+(?:are|were|although|got into a fight as)\s+(?:(?:twin|both|once|close)\s+)*"
                      r"(?:siblings|brothers|sisters|twins|brother and sister)\b", re.I)
MARRIED = re.compile(N + r"\s+and\s+" + N + r"\s+(?:(?:got|are|were|have been)\s+(?:happily\s+)?married|have a happy marriage|(?:are|were)\s+(?:a\s+happy couple|happy with each other)|\s*,?\s*the happy couple"
                     r"|[^\[\]]*\b(?:their (?:own )?(?:kids|children|honeymoon|wedding|(?:\w+ (?:year )?)?anniversary)))", re.I)
THEY_HAD = re.compile(r"^\s*they\s+(?:had|have)\s+(?:a|one)\s+" + MOD + "(" + REL + r")\s*,?\s*(?:(?:named|called)\s*,?\s*)?" + N, re.I)
FOR_THEIR = re.compile(r"^\s*for\s+(?:his|her)\s+" + MOD + "(" + REL + r")\s*,\s*" + N + r"\s*,\s*" + N, re.I)
AND_KIN = re.compile(r"^\s*" + N + r"\s+and\s+(" + REL + r")\s+" + N, re.I)
# Nothing about another relative in between: "[A]'s brother married [B]" does not marry A.
WED = re.compile(N + r"(?!\s*'s)(?:(?!\b" + REL + r"\b)[^\[\]])*?(?:\bmarried(?:\s+to)?\s+(?:someone\s+named\s+)?(?:(?:his|her)\s+)?(?:loving\s+)?(?:husband\s+|wife\s+)?" + N + r"(?!\s*'s)|\bsurprised\s+" + N
                 + r"[^\[\]]*\banniversary\b|\bfell in love with\s+" + N + r"[^\[\]]*\b(?:wed|married)\b)", re.I)
IS_THE = re.compile(r"^\s*" + N + r"\s+is\s+the\s+(" + REL + r")'s\s+name\b", re.I)
UNNAMED = re.compile(r"\b(?:his|her)\s+" + MOD + "(" + REL + r")\b(?!\s*'?s?\s*,?\s*(?:(?:named|called)\s+)?\[)", re.I)
NAMED = re.compile(r"^\s*(?:his|her|their|the)\s+(?:(" + REL + r")(?:'?s)?\s+)?name(?:s)?\s+(?:is|was)\s+" + N, re.I)
NEW_GRANDPARENT = re.compile(r"\b(maternal |paternal )?grand(?:mother|father)\s*,?\s*" + N, re.I)
# Story generators sometimes drop the full stop, so "... came home [Ann] was" is two sentences.
RUN_ON = re.compile(r"(?<=\])\s+(?=\[)(?!\[[^\]]+\]\s*'s\s+" + REL + r"\s*(?:,|as\b))|\b(home|family|snacks|class|person|park|party|Claire|mall|2017|supermarket|store"
                    r"|other|game|college|fishing|May|dinner|time|market|house|House|bowling|flu|army|goodbye|meal|squirrels|week|cried|marathon|recital|watch|youth|world|boy|girl|problem|well|fun)\s+(?=\[)")


@dataclass(frozen=True)
class Fact:
    """``person`` is the ``relation`` of ``owner``; ``side`` is the gender of the parent it goes through."""
    owner: str
    relation: str
    person: str
    side: str | None = None


@dataclass
class Reading:
    facts: list[Fact] = field(default_factory=list)
    gender: dict[str, dict[str, int]] = field(default_factory=lambda: defaultdict(lambda: {"m": 0, "f": 0}))
    unread: list[str] = field(default_factory=list)
    people: list[str] = field(default_factory=list)

    def sex(self, name: str) -> str | None:
        votes = self.gender[name]
        return None if votes["m"] == votes["f"] else max(votes, key=votes.__getitem__)


# ----------------------------------------------------------------------------------- reading
def sentences(story: str) -> list[str]:
    text = re.sub(r"\bHie\b", "His", story)
    text = re.sub(r"''s\b", "'s", " " + text)
    text = re.sub(r"\bgrandaughter", "granddaughter", text, flags=re.I)
    text = re.sub(r"\b(?:id|us)(?= \[[^\]]+\]'s\b)", "is", text)
    text = re.sub(r"(went to school with his (?:aunt|uncle)) (?=\[)", r"\1. ", text)
    text = re.sub(r"\]\s*'\s*(?=" + MOD + REL + r"\b)", "]'s ", text)  # "[Ann] 'father" is "[Ann]'s father"
    text = re.sub(r"\bis (?=(?:sister|brother|mother|father) \[)", "his ", text)
    text = RUN_ON.sub(lambda m: (m.group(1) or "") + ". ", text)
    text = re.sub(r"\b([ap])\.m\.", r"\1m.", text)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _names_after(text: str, at: int) -> tuple[list[str], int]:
    """The names a relation word introduces, and where they end."""
    found = AFTER.match(text, at)
    if not found:
        return [], at
    names, at = [found.group(1)], found.end()
    while more := MORE.match(text, at):
        names.append(more.group(1))
        at = more.end()
    return names, at


def _side(mod: str) -> str | None:
    return "m" if "paternal" in mod.lower() else "f" if "maternal" in mod.lower() else None


class _Reader:
    def __init__(self, story: str):
        self.out = Reading()
        self.sentences = sentences(story)
        self.known: dict[str, str | None] = {}  # genders settled by the previous pass
        self.opener: str | None = None  # who the pronoun that opens the current sentence means
        self.last_opener: str | None = None
        self.matched = False  # did the current sentence state any relation?
        self.out.people = list(dict.fromkeys(re.findall(N, story)))

    def fact(self, owner: str, word: str, person: str, mod: str = "") -> None:
        relation, sex = WORDS[word.lower()]
        self.matched = True
        if owner == person:
            return
        if sex:
            self.out.gender[person][sex] += 2
        made = Fact(owner, relation, person, _side(mod))
        if made not in self.out.facts:
            self.out.facts.append(made)

    def subject(self, sentence: str) -> str | None:
        """Who the sentence is about: "[A]'s father, [B], took ..." is about B."""
        owned = OWNED.match(sentence)
        if owned:
            names, _ = _names_after(sentence, owned.end())
            if names:
                return names[0]
        first = re.search(N, sentence)
        return first.group(1) if first else None

    def antecedent(self, i: int, at: int, pronoun: str, exclude: set[str]) -> str | None:
        """The person a "his" or "her" at this place means: the subject if the gender fits, then others.

        After "[A] and [B] asked their mother, [C]" the subject is a pair, so "her" means the latest.
        """
        sex = "m" if pronoun.lower() == "his" else "f"
        here = self.sentences[i]
        opening = re.match(r"(his|her)\b", here, re.I)
        if opening and at > 0 and opening.group(1).lower() == pronoun.lower() and self.opener:
            return self.opener  # "Her father [A] and her mother [B]": both are the same person's
        last = re.match(r"(his|her)\b", self.sentences[i - 1], re.I) if i else None
        if opening and at == 0 and last and last.group(1).lower() == pronoun.lower() and self.last_opener:
            self.opener = self.last_opener  # "Her father [A] left. Her brother [B] stayed."
            return self.opener
        fallback = None
        for back in range(i, max(-1, i - 4), -1):
            sentence = self.sentences[back]
            before = re.findall(N, sentence[:at] if back == i else sentence)
            paired = re.search(r"\btheir\s+" + REL + r"\s*,?\s*\[", sentence[:at] if back == i else sentence)
            order = [] if paired else [s for s in [self.subject(sentence)] if s in before]
            order = [p for p in dict.fromkeys(order + before[::-1]) if p not in exclude]
            for wanted in ((sex,), (None,)) if self.known else ((sex, None),):
                for person in order:
                    if (self.known.get(person) or self.out.sex(person)) in wanted:
                        if len(order) == 1:
                            self.out.gender[person][sex] += 1
                        if at == 0:
                            self.opener = person
                        return person
            if back == i and order:
                fallback = order[0]  # the story's own pronouns are sometimes wrong
        return fallback

    def unclear(self, s: str, at: int, pronoun: str, owner: str) -> bool:
        """Could this "his" or "her" well mean someone else than the usual rules say? Then nothing is read from it."""
        before = s[:at]
        if re.search(r"'s\s+" + MOD + REL + r"\s*,?\s*" + N + r"\s*,?\s+and\s+$", before, re.I):
            return True  # "[A]'s daughter, [B], and her husband [C]": A's or B's husband?
        if re.match(r"(?:while|when|after|as|before|for)\b", s, re.I) and not re.search(N, before):
            return True  # "While watching his son, [A] could not help ..." does not name the son
        if re.search(r"\bhelp(?:ing)?\s+(?:his|her)\s+" + REL + r"\s+by\b", before, re.I):
            return True  # "... to help her sister by watching her child [B]": the sister's child
        sex = "m" if pronoun.lower() == "his" else "f"
        if self.known.get(owner) in (None, sex):
            return False
        # "[A] picked up his daughter, and her son [B]": the daughter's son
        return any(WORDS[m.group(1).lower()][1] == sex for m in UNNAMED.finditer(before))

    def read(self) -> Reading:
        for _ in range(3):  # each pass knows more genders, which settles more pronouns
            self.known = {p: self.out.sex(p) for p in self.out.people}
            if not any(self.known.values()):
                self.known = {}
            self.out = Reading(people=self.out.people)
            pending: tuple[str, str] | None = None
            for i, sentence in enumerate(self.sentences):
                self.matched, self.last_opener, self.opener = False, self.opener, None
                pending = self.sentence(i, sentence, pending)
                if len(set(re.findall(N, sentence))) > 1 and not self.matched:
                    self.out.unread.append(sentence)
            if self.known == {p: self.out.sex(p) for p in self.out.people}:
                break
        return self.out

    def sentence(self, i: int, s: str, pending: tuple[str, str] | None) -> tuple[str, str] | None:
        named = NAMED.match(s)
        if named and pending:
            self.fact(pending[0], named.group(1) or pending[1], named.group(2))
        pending = None
        if (m := IS_THE.match(s)) and i:  # "[A] is proud of his son. [B] is the son's name."
            owner = self.subject(self.sentences[i - 1])
            if owner:
                self.fact(owner, m.group(2), m.group(1))
        for m in OF.finditer(s):
            self.fact(m.group(4), m.group(3), m.group(1), m.group(2))
            if also := ALSO_OF.match(s, m.end()):
                self.fact(also.group(2), also.group(1), m.group(1))
        for m in OF_BABY.finditer(s):
            self.fact(m.group(1), {"boy": "son", "girl": "daughter"}.get(m.group(3).lower(), m.group(3)), m.group(4))
            self.fact(m.group(4), m.group(2), m.group(1))
        for m in WELCOMED.finditer(s):
            self.fact(m.group(1), "child", m.group(2))
        couple = MARRIED.search(self.sentences[i - 1]) if i else None
        if couple and (m := THEY_HAD.match(s)):
            for owner in couple.groups()[:2]:
                self.fact(owner, m.group(1), m.group(2))
        for m in FOR_THEIR.finditer(s):  # "For her daughter, [A], [B] made some fudge": B's daughter
            self.fact(m.group(3), m.group(1), m.group(2))
        for m in AND_KIN.finditer(s):  # "[A] and granddaughter [B] made cookies"
            self.fact(m.group(1), m.group(2), m.group(3))
        for m in WED.finditer(s):
            self.matched = True
            made = Fact(m.group(1), "spouse", next(g for g in m.groups()[1:] if g))
            if made not in self.out.facts:
                self.out.facts.append(made)
        for pattern, relation in ((SIBLINGS, "sibling"), (THEIR_PARENT, "sibling"), (MARRIED, "spouse")):
            for m in pattern.finditer(s):
                self.matched = True
                made = Fact(m.group(1), relation, m.group(2))
                if made not in self.out.facts:
                    self.out.facts.append(made)
        subject = self.subject(s)
        for m in BIRTH.finditer(s):
            owner = subject if subject != m.group(2) else None
            if owner:
                self.fact(owner, {"boy": "son", "girl": "daughter"}.get(m.group(1).lower(), m.group(1)), m.group(2))
        for m in OWNED.finditer(s):
            self.relation(s, m.end(), m.start(), [m.group(1)], m.group(2), m.group(3))
        for m in HAS.finditer(s):
            before = re.findall(N, s[:m.start()])
            if before:
                names, _ = _names_after(s, m.end())
                for person in names:
                    self.fact(before[-1], m.group(2), person)
                if not names:
                    pending = (before[-1], m.group(2))
        for m in PRONOUN.finditer(s):
            pronoun, mod, word = m.groups()
            names, _ = _names_after(s, m.end())
            chained = re.match(r"\s*'s\s+(" + REL + r")\b\s*,?\s*" + N, s[m.end():], re.I)
            apposed = re.search(N + r"\s*,?\s*(?:(?:who\s+)?(?:is|was)\s+)?$", s[:m.start()])
            exclude = set(names)
            if not names and not chained and apposed:
                exclude.add(apposed.group(1))
            if pronoun.lower() == "their":
                group = [p for p in dict.fromkeys(re.findall(N, s[:m.start()])) if p not in exclude][-2:]
                if names and len(group) == 2:
                    self.relation(s, m.end(), m.start(), group, mod, word)
                continue
            owner = self.antecedent(i, m.start(), pronoun, exclude)
            if owner is None or (names and self.unclear(s, m.start(), pronoun, owner)):
                continue
            if chained:
                self.chained(owner, word, chained.group(1), chained.group(2))
            elif names:
                self.relation(s, m.end(), m.start(), [owner], mod, word)
            elif apposed and re.match(r"\s*(?:,|\.|$|came|was|is|had)", s[m.end():]):
                sex = "m" if pronoun.lower() == "his" else "f"
                others = {p for p in re.findall(N, s[:m.start()]) if self.out.sex(p) == sex} - exclude - {owner}
                if not others:  # "[A] called [B], so [C], his son, came": A's or B's?
                    self.fact(owner, word, apposed.group(1), mod)
            elif further := re.match(r"\s*'s\s+(" + REL + r")\b", s[m.end():], re.I):
                merged = self.merged(word, further.group(1))  # "her son's daughter. Her name is [A]"
                pending = (owner, merged) if merged else None
            else:
                pending = (owner, word)
        new = NEW_GRANDPARENT.search(s)
        if new and re.search(r"\bhad a baby\b", s) and subject and subject != new.group(2):
            word = "mother" if "grandmother" in new.group(0).lower() else "father"
            if (new.group(1) or "maternal ").lower().startswith("maternal"):
                self.fact(subject, word, new.group(2))
        return pending

    def chained(self, owner: str, first: str, second: str, person: str) -> None:
        merged = self.merged(first, second)
        if merged:
            self.fact(owner, merged, person)

    @staticmethod
    def merged(first: str, second: str) -> str | None:
        """The one word for "mother's husband" or "sister's son"."""
        pair = (WORDS[first.lower()][0], WORDS[second.lower()][0])
        merged = {("parent", "spouse"): "parent", ("sibling", "child"): "nibling", ("child", "child"): "grandchild",
                  ("parent", "parent"): "grandparent", ("parent", "sibling"): "pibling", ("sibling", "sibling"): "sibling",
                  ("child", "sibling"): "child", ("sibling", "parent"): "parent", ("spouse", "child"): "child"}.get(pair)
        return NAMES[merged]["mf".index(WORDS[second.lower()][1] or "m")] if merged else None

    def relation(self, s: str, at: int, start: int, owners: list[str], mod: str, word: str) -> None:
        names, end = _names_after(s, at)
        if names:
            for owner in owners:
                for person in names:
                    self.fact(owner, word, person, mod)
            # "her son [A] and husband [B]", "her brother [A] and her sister [B]" is found by its own pronoun
            switch = SWITCH.match(s, end)
            if switch and not switch.group(1):
                more, _ = _names_after(s, switch.end())
                for owner in owners:
                    for person in more:
                        self.fact(owner, switch.group(3), person, switch.group(2))
            return
        if len(owners) == 1:  # "[B], [A]'s brother, came by"
            apposed = re.search(N + r"\s*,?\s*(?:(?:who\s+)?(?:is|was|being)\s+(?:the\s+|one\s+of\s+)?)?$", s[:start])
            if apposed and apposed.group(1) != owners[0]:
                self.fact(owners[0], word, apposed.group(1), mod)


def read(story: str) -> Reading:
    return _Reader(story).read()


# ---------------------------------------------------------------------------------- families
class _Clash(Exception):
    pass


class Family:
    """People and couples. A couple has at most two members and any number of children."""

    def __init__(self, names: list[str]):
        self.names = set(names)
        self.born: dict[str, int] = {}   # person -> the couple that are their parents
        self.wed: dict[str, int] = {}    # person -> the couple they belong to
        self.fresh = 0

    def _new(self) -> int:
        self.fresh += 1
        return self.fresh

    def couple(self, table: str, person: str) -> int:
        return getattr(self, table).setdefault(person, self._new())

    def members(self, couple: int) -> list[str]:
        return [p for p, c in self.wed.items() if c == couple]

    def slots(self, couple: int) -> list[str]:
        """Both members, inventing unnamed ones where the story names fewer."""
        while len(self.members(couple)) < 2:
            self.wed[f"?{self._new()}"] = couple
        return self.members(couple)

    def join(self, a: int, b: int) -> None:
        """These are the same couple."""
        if a == b:
            return
        for table in (self.born, self.wed):
            for person, couple in table.items():
                if couple == b:
                    table[person] = a

    def same_person(self, a: str, b: str) -> None:
        if a in self.names and b in self.names:
            raise _Clash("two names for one person")
        keep, drop = (a, b) if a in self.names else (b, a)
        for table in (self.born, self.wed):
            if drop in table:
                couple = table.pop(drop)
                if keep in table:
                    self.join(table[keep], couple)
                else:
                    table[keep] = couple

    def settle(self) -> list[Family]:
        """Every way to bring each couple down to two people."""
        for couple in sorted(set(self.wed.values())):
            people = self.members(couple)
            if len(people) <= 2:
                continue
            out = []
            for i, a in enumerate(people):
                for b in people[i + 1:]:
                    if a in self.names and b in self.names:
                        continue
                    copy = deepcopy(self)
                    copy.same_person(a, b)
                    out += copy.settle()
            return out
        return [self]

    def possible(self) -> bool:
        for couple in set(self.wed.values()):
            births = [self.born[p] for p in self.members(couple) if p in self.born]
            if len(births) != len(set(births)):
                return False  # brother and sister do not marry
        parents = defaultdict(set)
        for person, couple in self.born.items():
            if person in self.wed:
                parents[self.wed[person]].add(couple)
        state: dict[int, int] = {}

        def loops(c: int) -> bool:
            if state.get(c) == 1:
                return True
            if state.get(c) == 2:
                return False
            state[c] = 1
            found = any(loops(up) for up in parents.get(c, ()))
            state[c] = 2
            return found

        return not any(loops(c) for c in list(parents))

    def add(self, fact: Fact, sex: Any) -> list[Family]:
        a, b, relation = fact.owner, fact.person, fact.relation
        if relation in ("child", "grandchild", "nibling", "child-in-law"):
            back = {"child-in-law": "parent-in-law", "child": "parent", "grandchild": "grandparent", "nibling": "pibling"}[relation]
            return self.add(Fact(b, back, a), sex)
        out: list[Family] = []
        if relation == "sibling-in-law":  # a husband or wife's brother, or a sister's husband
            for x, y in ((a, b), (b, a)):
                base = deepcopy(self)
                other = next(p for p in base.slots(base.couple("wed", x)) if p != x)
                out += base.add(Fact(other, "sibling", y), sex)
            return out
        if relation in ("sibling", "spouse", "parent"):
            copy = deepcopy(self)
            left = copy.couple("wed" if relation == "spouse" else "born", a)
            right = copy.couple("born" if relation == "sibling" else "wed", b)
            copy.join(left, right)
            out = [copy]
        else:
            base = deepcopy(self)
            if relation == "parent-in-law":  # the husband or wife's parent
                couple = base.couple("wed", a)
                a = next(p for p in base.slots(couple) if p != a)
                return base.add(Fact(a, "parent", b), sex)
            for parent in base.slots(base.couple("born", a)):
                if fact.side and sex(parent) not in (None, fact.side):
                    continue
                if parent == b:
                    continue
                copy = deepcopy(base)
                copy.join(copy.couple("born", parent), copy.couple("wed" if relation == "grandparent" else "born", b))
                out.append(copy)
        return [f for made in out for f in made.settle() if f.possible()]

    def key(self) -> tuple:
        """Families that differ only in invented numbers are the same family."""
        def label(couple: int) -> tuple:
            return (tuple(sorted(p for p in self.members(couple) if p in self.names)),
                    tuple(sorted(p for p, c in self.born.items() if c == couple and p in self.names)))
        def side(person: str) -> tuple:
            return (label(self.born[person]) if person in self.born else None,)
        return tuple(sorted((label(c), tuple(sorted(map(repr, map(side, self.members(c))))))
                            for c in set(self.wed.values()) | set(self.born.values())))

    def relations(self, a: str, b: str) -> set[str]:
        """Every way b is related to a in this family."""
        parents = lambda p: set(self.members(self.born[p])) if p in self.born else set()
        children = lambda p: {q for q, c in self.born.items() if p in self.wed and c == self.wed[p]}
        siblings = lambda p: {q for q, c in self.born.items() if p in self.born and c == self.born[p]} - {p}
        spouse = lambda p: (set(self.members(self.wed[p])) if p in self.wed else set()) - {p}
        each = lambda f, group: {y for x in group for y in f(x)}
        ways = {"parent": parents(a), "child": children(a), "sibling": siblings(a), "spouse": spouse(a),
                "grandparent": each(parents, parents(a)), "grandchild": each(children, children(a)),
                # an uncle's wife is an aunt, and a wife's nephew is a nephew
                "pibling": each(siblings, parents(a)) | each(spouse, each(siblings, parents(a))),
                "nibling": each(children, siblings(a) | each(siblings, spouse(a))),
                "parent-in-law": each(parents, spouse(a)), "child-in-law": each(spouse, children(a)),
                "sibling-in-law": each(siblings, spouse(a)) | each(spouse, siblings(a))}
        return {name for name, group in ways.items() if b in group}


ORDER = {"spouse": 0, "sibling": 0, "parent": 0, "child": 0}  # settled facts first, side choices after


def families(reading: Reading) -> list[Family]:
    """Every family that fits all the facts, or none when they contradict each other."""
    made = [Family(reading.people)]
    for fact in sorted(reading.facts, key=lambda f: ORDER.get(f.relation, 1)):
        fitting: dict[tuple, Family] = {}
        for family in made:
            for new in family.add(fact, reading.sex):
                fitting.setdefault(new.key(), new)
        made = list(fitting.values())
        if len(made) > MAX_FAMILIES:
            raise ValueError("too many possible families")
    return made


def possible_answers(story: str, people: list[str] | tuple[str, str]) -> dict[str, Any]:
    """How the second person can be related to the first, read from the story alone."""
    first, second = people
    reading = read(story)
    out: dict[str, Any] = {"answers": [], "loose": [], "facts": len(reading.facts), "unread": len(reading.unread)}
    try:
        made = families(reading)
    except ValueError:
        return {**out, "reason": "too_many_families"}
    if not made:
        return {**out, "reason": "story_contradicts_itself"}
    relations = {r for family in made for r in family.relations(first, second)}
    if not relations:
        return {**out, "reason": "no_connection_found"}
    sex = reading.sex(second)
    genders = [sex] if sex else ["m", "f"]
    out["answers"] = sorted(NAMES[r]["mf".index(g)] for r in relations for g in genders)
    # Two people with a child together need not be married, and people then use looser words for each other's family.
    wed = {p for f in reading.facts if f.relation in ("spouse", "parent-in-law", "child-in-law", "sibling-in-law")
           for p in (f.owner, f.person)}
    unstated = {"parent-in-law": first not in wed, "child-in-law": second not in wed,
                "sibling-in-law": first not in wed and second not in wed}
    out["loose"] = sorted({a.removesuffix("-in-law") for a in out["answers"] if unstated.get(ANSWERS[a][0])}
                          - set(out["answers"]))
    return {**out, "reason": "ok"}


def check(story: str, people: list[str] | tuple[str, str], answer: str) -> dict[str, Any]:
    """Compare one answer with an independent reading of the story."""
    found = possible_answers(story, people)
    if answer not in ANSWERS:
        verdict, reason = "not_checked", "answer_not_a_known_relation"
    elif found["reason"] != "ok":
        verdict, reason = "not_checked", found["reason"]
    elif answer in found["loose"]:
        verdict, reason = "open", "related_only_by_a_marriage_the_story_does_not_state"
    elif answer not in found["answers"]:
        verdict, reason = "failed", "story_gives_another_answer"
    elif len({ANSWERS[a][0] for a in found["answers"]}) == 1 and len(found["answers"]) > 1:
        verdict, reason = "passed", "story_gives_this_relation_but_not_the_gender"
    elif len(found["answers"]) > 1:
        verdict, reason = "open", "ambiguous"
    else:
        verdict, reason = "passed", "story_gives_this_answer"
    return {**found, "schema": SCHEMA_VERSION, "check": verdict, "reason": reason}
