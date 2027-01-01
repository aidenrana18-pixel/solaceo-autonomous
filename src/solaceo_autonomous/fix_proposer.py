"""Propose small changes to Solaceo's own code from failures that were recorded. No model.

    propose(source, cases, bench) -> [Fix, ...]

A recorded case says what went in, what should have come out, and what came out: "right", "asked" or "wrong".
``bench(source, cases)`` repeats cases with other source text and gives their verdicts. Two kinds of fix are looked for:

* **a missing word.** Take the words that failing cases share and the others hardly have. Put a word that the code does know
  in their place: if the case comes out right when "plop" is replaced by "put", then "plop" belongs in the list that holds "put".
  This changes one thing at a time in the case, so the code says itself which list is short of what;
* **a wrong condition.** Ask the conditions that failing cases reach a little differently (``repair_ideas``).

Every idea is then written into the source and tried on all recorded cases. It is proposed only if it repairs several and
harms at most one for every ten that it repairs. That is all this file can say: whether a fix is good is decided by somebody else, on
cases that it has not seen (``evaluation/self_fixes``), and by a person. Nothing here writes to the code base.
"""
from __future__ import annotations

import ast
import difflib
import io
import math
import re
import token
import tokenize
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from .repair_ideas import Idea, other_conditions

Case = dict[str, Any]  # "text", "verdict" and whatever the bench needs to repeat it
Bench = Callable[[str | None, Sequence[Case]], list[str]]  # None: the source as it is

MIN_REPAIRED = 3  # one or two cases are an accident
MOST_HARMED = 0.1  # for each case that it repairs: the records have mistakes too
MAX_PHRASES = 2500
MODELS = 2  # words of each list that are tried in place of a phrase
MAX_TRIED = 6  # failing cases that a phrase is tried in
AT_ONCE = 4
MAX_CONDITIONS = 300
SAMPLE = 60  # failing cases, and as many others, that a change is tried on first
WORDS = 4  # the longest phrase
_WORD = re.compile(r"[a-z][a-z'-]*")
_ITEM = re.compile(r"[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,4}")
_BARS = re.compile(r"(?<![\w\\?])" + _ITEM.pattern + r"(?:\s*\|\s*" + _ITEM.pattern + r")+")


@dataclass(frozen=True)
class WordList:
    """A place in the source where words are listed."""

    name: str
    line: int
    kind: str  # "bars": "a|b|c"; "rows": "move moving moved|..."; "split": "a b c".split(); "items": {"a", "b"}; "keys": {"a": ...}
    words: tuple[str, ...]
    at: int  # where a new word goes in
    values: tuple[tuple[str, str], ...] = ()  # for "keys": the source of each word's value

    def add(self, source: str, word: str, like: str) -> str | None:
        """The source with one more word, treated as ``like`` is; None if this list cannot hold it."""
        if self.kind == "rows":
            new = None if " " in word else "|" + " ".join(_forms(word))
        elif self.kind == "split":
            new = None if " " in word else " " + word
        elif self.kind == "items":
            new = f', "{word}"'
        elif self.kind == "keys":
            new = f', "{word}": {dict(self.values)[like]}'
        else:
            new = "|" + word
        return None if new is None else source[: self.at] + new + source[self.at:]


@dataclass(frozen=True)
class Fix:
    words: str  # what it changes, for the person who reviews it
    source: str
    repaired: tuple[str, ...]  # ids of the recorded cases
    harmed: tuple[str, ...]

    def diff(self, old: str, path: str) -> str:
        lines = difflib.unified_diff(old.splitlines(keepends=True), self.source.splitlines(keepends=True), f"a/{path}", f"b/{path}")
        return f"diff --git a/{path} b/{path}\n" + "".join(lines)


def _forms(verb: str) -> tuple[str, str, str]:
    """ "drop" -> drop, dropping, dropped."""
    if re.fullmatch(r"[^aeiou]*[aeiou][bdgmnprt]", verb):
        return verb, verb + verb[-1] + "ing", verb + verb[-1] + "ed"
    if verb.endswith("e"):
        return verb, verb[:-1] + "ing", verb + "d"
    return verb, verb + "ing", (verb[:-1] + "ied" if re.search(r"[^aeiou]y$", verb) else verb + "ed")


# ------------------------------------------------------------------------------------ the lists in a source
def _strings(source: str) -> list[tuple[int, int, str]]:
    """Where the text inside each string literal starts and ends."""
    starts = [0]
    for line in source.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    out = []
    for t in tokenize.generate_tokens(io.StringIO(source).readline):
        a, b = starts[t.start[0] - 1] + t.start[1], starts[t.end[0] - 1] + t.end[1]
        if t.type == token.STRING and (m := re.match(r"[A-Za-z]*(\"\"\"|'''|\"|')", t.string)):
            out.append((a + m.end(), b - len(m[1]), t.string[m.end(): -len(m[1])]))
        elif t.type == getattr(token, "FSTRING_MIDDLE", -1) and "{" not in source[a:b] and "}" not in source[a:b]:
            out.append((a, b, source[a:b]))
    return out


def word_lists(source: str) -> list[WordList]:
    tree = ast.parse(source)
    starts = [0]
    for line in source.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    lines = source.splitlines(keepends=True)

    def place(line: int, column: int) -> int:
        return starts[line - 1] + len(lines[line - 1].encode()[:column].decode())

    owner: list[tuple[int, int, str]] = []
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
                docs.add(place(node.body[0].lineno, node.body[0].col_offset))
            if not isinstance(node, ast.Module):
                owner.append((place(node.lineno, node.col_offset), place(node.end_lineno or 0, node.end_col_offset or 0), node.name))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            owner.append((place(node.lineno, node.col_offset), place(node.end_lineno or 0, node.end_col_offset or 0), ast.unparse(target)))

    def name(at: int) -> str:
        around = [(b - a, n) for a, b, n in owner if a <= at < b]
        return min(around)[1] if around else "the module"

    out: list[WordList] = []
    split = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "split" and not node.args and \
                isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str):
            value = node.func.value
            split[place(value.lineno, value.col_offset)] = place(value.end_lineno or 0, value.end_col_offset or 0)
        entries: list[tuple[ast.expr, ast.expr | None]] = []
        if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
            entries = [(e, None) for e in node.elts]
        elif isinstance(node, ast.Dict):
            entries = [(k, v) for k, v in zip(node.keys, node.values, strict=True) if k is not None]
        plain = [(e.value, v) for e, v in entries if isinstance(e, ast.Constant) and isinstance(e.value, str) and _ITEM.fullmatch(e.value)]
        if len(plain) >= 3 and len(plain) == len(entries):
            last = entries[-1][1] or entries[-1][0]
            values = tuple((word, ast.get_source_segment(source, v) or "") for word, v in plain if v is not None)
            out.append(WordList(name(place(node.lineno, node.col_offset)), node.lineno, "keys" if values else "items", tuple(w for w, _ in plain),
                                place(last.end_lineno or 0, last.end_col_offset or 0), values))
    grouped: dict[str, list[tuple[int, list[str]]]] = defaultdict(list)
    for start, end, text in _strings(source):
        if any(a <= start <= b for a, b in split.items()):
            if words := _WORD.findall(text):
                out.append(WordList(name(start), source.count("\n", 0, start) + 1, "split", tuple(words), start + len(text.rstrip())))
            continue
        if any(d <= start <= d + 5 for d in docs):
            continue
        for run in _BARS.finditer(text):
            words, stop = [w.strip() for w in run[0].split("|")], run.end()
            if re.match(r"[\w(\[\\?*+{']", text[stop:]):  # the last one goes on as a pattern
                stop = run.start() + run[0].rindex("|")
                words = words[:-1]
            if len(words) >= 2:
                key = name(start) if "(" not in text else f"{name(start)} at {start + run.start()}"  # a list may go over several lines
                grouped[key].append((start + stop, words))
    for key, runs in grouped.items():
        every = tuple(w for _, words in runs for w in words)
        rows = len(every) >= 5 and sum(bool(re.fullmatch(r"\w+ \w+ing \w+", w)) for w in every) >= 0.8 * len(every)
        at = runs[-1][0]
        out.append(WordList(key.split(" at ")[0], source.count("\n", 0, at) + 1, "rows" if rows else "bars", every, at))
    return sorted(out, key=lambda x: x.at)


# ------------------------------------------------------------------------------------ missing words
def _phrases(text: str) -> set[str]:
    out = set()
    for part in re.split(r"[^a-z' -]+", text.lower()):
        words = _WORD.findall(part)
        out |= {" ".join(words[i:i + n]) for n in range(1, WORDS + 1) for i in range(len(words) - n + 1)}
    return out


def _swap(text: str, old: str, new: str) -> str:
    return re.sub(rf"(?<![\w'-]){re.escape(old)}(?![\w'-])", new, text, flags=re.IGNORECASE)


def _suspects(cases: Sequence[Case]) -> list[tuple[str, list[Case]]]:
    """Phrases that failing cases have more often than the others, the most telling first."""
    failing: dict[str, list[Case]] = defaultdict(list)
    fine: Counter[str] = Counter()
    for case in cases:
        for phrase in _phrases(case["text"]):
            if case["verdict"] == "right":
                fine[phrase] += 1
            else:
                failing[phrase].append(case)
    share = sum(c["verdict"] != "right" for c in cases) / max(1, len(cases))
    scored = []
    for phrase, found in failing.items():
        n, k = len(found) + fine[phrase], len(found)
        if k >= MIN_REPAIRED and k / n > share:
            scored.append(((k / n - share) * math.sqrt(n), phrase))
    return [(p, failing[p]) for _, p in sorted(scored, key=lambda x: (-x[0], x[1]))[:MAX_PHRASES]]


def _known(lists: Sequence[WordList], cases: Sequence[Case]) -> dict[WordList, list[str]]:
    """For each list, the words in it that cases with a right answer use most: they surely do their work."""
    used = Counter(p for c in cases if c["verdict"] == "right" for p in _phrases(c["text"]))
    out = {}
    for words in lists:
        plain = {w.split()[0] if words.kind == "rows" else w for w in words.words}
        out[words] = [w for w in sorted(plain, key=lambda w: (-used[w], w)) if used[w]][:MODELS]
    return out


def missing_words(source: str, cases: Sequence[Case], bench: Bench) -> list[Fix]:
    known = _known(word_lists(source), cases)
    suspects = _suspects(cases)
    models = sorted({m for some in known.values() for m in some})
    hits: Counter[tuple[str, str]] = Counter()
    for part in (slice(0, 2), slice(2, MAX_TRIED)):  # only what helps in one of two cases is tried in more
        tries, about = [], []
        for phrase, found in suspects:
            for model in models:
                if part.start == 0 or hits[phrase, model]:
                    tries += [{**case, "text": _swap(case["text"], phrase, model)} for case in found[part]]
                    about += [(phrase, model)] * len(found[part])
        for key, verdict in zip(about, bench(None, tries), strict=True):
            hits[key] += verdict == "right"
    fixes = []
    for phrase, _ in suspects:
        for words, some in known.items():
            model = max(some, key=lambda m: hits[phrase, m], default="")
            if hits[phrase, model] < 2 or phrase in words.words or not (new := words.add(source, phrase, model)) or not _parses(new):
                continue
            fixes.append(Idea(len(words.words), f'"{phrase}" is taken as "{model}" is ({words.name}, line {words.line})', phrase, new))
    has = {c["id"]: _phrases(c["text"]) for c in cases}
    # A word more in a list can only matter to a case that has the word, so the others are not run again.
    return _keep(fixes, lambda idea: [c for c in cases if has[c["id"]] & {idea.file, *_forms(idea.file)}], bench)


# ------------------------------------------------------------------------------------ wrong conditions
def condition_ideas(source: str, cases: Sequence[Case], ran: Sequence[set[int]], limit: int = MAX_CONDITIONS) -> list[Idea]:
    """Changed conditions, those first that go most with failing. ``ran``: the lines of the source that each case runs."""
    bad = [lines for case, lines in zip(cases, ran, strict=True) if case["verdict"] != "right"]
    good = [lines for case, lines in zip(cases, ran, strict=True) if case["verdict"] == "right"]

    def doubt(line: int) -> float:  # Ochiai's measure
        f, g = sum(line in x for x in bad), sum(line in x for x in good)
        return f / math.sqrt(len(bad) * (f + g)) if f else 0.0

    found: dict[str, tuple[float, Idea]] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.If, ast.While)) and (score := doubt(node.lineno)):
            for idea in other_conditions("it", node.lineno, source):
                if (changed := _changed(source, idea.source)) and node.lineno <= changed <= (node.test.end_lineno or node.lineno):
                    found.setdefault(idea.source, (score, Idea(changed, f"line {changed}: {idea.words}", "", idea.source)))
    return [idea for _, idea in sorted(found.values(), key=lambda x: (-x[0], x[1].rank, x[1].words)) if _parses(idea.source)][:limit]


def wrong_conditions(source: str, cases: Sequence[Case], bench: Bench, ran: Callable[[Sequence[Case]], list[set[int]]]) -> list[Fix]:
    """``ran`` says which lines of the source each case runs."""
    some = _some(cases)
    return _keep(condition_ideas(source, some, ran(some)), lambda idea: cases, bench)


def _changed(old: str, new: str) -> int:
    return next((i for i, (a, b) in enumerate(zip(old.splitlines(), new.splitlines(), strict=False), 1) if a != b), 0)


def _parses(source: str) -> bool:
    try:
        ast.parse(source)
    except SyntaxError:
        return False
    return True


# ------------------------------------------------------------------------------------ trying them
def _effect(cases: Iterable[Case], verdicts: Iterable[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Repaired; and harmed: no longer right, or now wrong where it used to ask."""
    repaired, harmed = [], []
    for case, now in zip(cases, verdicts, strict=True):
        if now == "right" and case["verdict"] != "right":
            repaired.append(case["id"])
        elif now != case["verdict"] and now == "wrong" or case["verdict"] == "right" != now:
            harmed.append(case["id"])
    return tuple(repaired), tuple(harmed)


def _some(cases: Sequence[Case]) -> list[Case]:
    return [c for right in (False, True) for c in [c for c in cases if (c["verdict"] == "right") == right][:SAMPLE]]


def _keep(ideas: Sequence[Idea], concerned: Callable[[Idea], Sequence[Case]], bench: Bench) -> list[Fix]:
    """The ideas that repair several recorded cases and harm next to none; of those that repair the same ones, the most specific.
    ``concerned``: the cases that an idea can make a difference to. A few of them are tried first."""
    def look(idea: Idea) -> tuple[Idea, Fix] | None:
        cases = concerned(idea)
        some = _some(cases)
        repaired, harmed = _effect(some, bench(idea.source, some))
        if len(harmed) > MOST_HARMED * len(repaired) or len(repaired) < MIN_REPAIRED:
            return None
        repaired, harmed = _effect(cases, bench(idea.source, cases))
        return None if len(harmed) > MOST_HARMED * len(repaired) else (idea, Fix(idea.words, idea.source, repaired, harmed))

    with ThreadPoolExecutor(AT_ONCE) as pool:  # ``bench`` has to allow this
        good = [x for x in pool.map(look, ideas) if x]
    out: list[Fix] = []
    done: set[str] = set()
    for _, fix in sorted(good, key=lambda x: (len(x[1].harmed) - len(x[1].repaired), x[0].rank, len(x[0].file), x[0].words)):
        if len(set(fix.repaired) - done) >= MIN_REPAIRED:
            done |= set(fix.repaired)
            out.append(fix)
    return out


def propose(source: str, cases: Sequence[Case], bench: Bench, ran: Callable[[Sequence[Case]], list[set[int]]] | None = None) -> list[Fix]:
    """Fixes to try, each on its own against ``source``, the one that repairs most first."""
    fixes = missing_words(source, cases, bench)
    if ran:
        fixes += wrong_conditions(source, cases, bench, ran)
    return sorted(fixes, key=lambda f: -len(f.repaired))
