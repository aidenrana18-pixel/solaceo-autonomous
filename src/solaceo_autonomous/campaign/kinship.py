"""Family-relation reasoning over named links, and an audit of family stories against their labels.

``solve`` takes facts of the form "``person`` is ``of``'s ``relation``", joins them into a graph, and derives how
the last person of a question is related to the first with composition rules learned elsewhere. Facts read in
either direction are used ("Ann is Bo's mother" also says Bo is Ann's son or daughter), so the reader never has to
turn a sentence round itself. It answers only when the routes through the story point to one relation; otherwise it
abstains and says why.

``label_conflicts`` checks a published question: does the story state, in plain "[P] ... his/her REL [Q]" or
"[P]'s REL [Q]" wording, a relation that contradicts the published edge between the same two people? It reads only
the story and the label, never a system's answer.
"""
from __future__ import annotations

import re
from collections import Counter
from itertools import pairwise
from typing import Any

MALE = {"father", "grandfather", "son", "grandson", "uncle", "nephew", "brother", "husband"}
FEMALE = {"mother", "grandmother", "daughter", "granddaughter", "aunt", "niece", "sister", "wife"}
RELATIONS = sorted(MALE | FEMALE)
_PAIRS = [("father", "mother"), ("son", "daughter"), ("grandfather", "grandmother"), ("grandson", "granddaughter"),
          ("uncle", "aunt"), ("nephew", "niece"), ("brother", "sister"), ("husband", "wife")]
_KIND = {word: i for i, pair in enumerate(_PAIRS) for word in pair}
_INVERSE_KIND = {0: 1, 1: 0, 2: 3, 3: 2, 4: 5, 5: 4, 6: 6, 7: 7}
MAX_ROUTES = 200
MAX_LINKS = 12


def inverse(relation: str) -> tuple[str, str]:
    """If B is A's ``relation``, what A is to B: (word if A is male, word if A is female)."""
    return _PAIRS[_INVERSE_KIND[_KIND[relation]]]


# ------------------------------------------------------------------------------------- solving
def build_graph(facts: list[dict[str, str]]) -> dict[str, dict[str, set[str]]]:
    """graph[a][b] = the possible words for "b is a's ..."; more than one only when a sex is unknown."""
    sexes: dict[str, set[str]] = {}
    for f in facts:
        sexes.setdefault(f["person"], set()).add("male" if f["relation"] in MALE else "female")
    by_word = set(sexes)
    for f in facts:  # a stated sex only fills gaps: the relation word itself wins
        if f.get("of_sex") in ("male", "female") and f["of"] not in by_word:
            sexes.setdefault(f["of"], set()).add(f["of_sex"])
    direct: dict[str, dict[str, set[str]]] = {}
    turned: dict[str, dict[str, set[str]]] = {}
    for f in facts:
        a, b, relation = f["of"], f["person"], f["relation"]
        if a == b:
            continue
        direct.setdefault(a, {}).setdefault(b, set()).add(relation)
        male, female = inverse(relation)
        sex = sexes.get(a, set())
        words = {male} if sex == {"male"} else {female} if sex == {"female"} else {male, female}
        turned.setdefault(b, {}).setdefault(a, set()).update(words)
    graph = {a: {b: set(words) for b, words in row.items()} for a, row in direct.items()}
    for a, row in turned.items():
        for b, words in row.items():
            stated = graph.setdefault(a, {}).get(b)
            if stated is None:
                graph[a][b] = set(words)
            elif not stated & words:  # the story says both "A is B's son" and "B is A's son"
                graph[a][b] = stated | words
    return graph


def _best(rules: dict[str, dict[str, int]], a: str, b: str, min_support: int) -> str | None:
    counts = rules.get(f"{a}|{b}")
    if not counts:
        return None
    label, support = min(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return label if support >= min_support else None


def compose(links: list[set[str]], rules: dict[str, dict[str, int]], min_support: int = 1) -> set[str]:
    """Every relation the chain can reduce to, over all orders of applying the rules."""
    n = len(links)
    table = {(i, i + 1): set(links[i]) for i in range(n)}
    for width in range(2, n + 1):
        for i in range(n - width + 1):
            table[i, i + width] = {
                word for cut in range(i + 1, i + width) for a in table[i, cut] for b in table[cut, i + width]
                if (word := _best(rules, a, b, min_support)) is not None}
    return table[0, n]


def learn_ties(chains: list[list], rules: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    """How the training data settles chains that reduce to different relations in different orders.

    A husband's daughter's grandmother reduces to both "mother" and "mother-in-law"; the published training answers
    say which reading is usual. Keys are the sorted options, values count the published answers among them.
    """
    ties: dict[str, Counter] = {}
    for chain, target in chains:
        options = compose([{word} for word in chain], rules)
        if len(options) > 1 and target in options:
            ties.setdefault("|".join(sorted(options)), Counter())[target] += 1
    return {key: dict(sorted(c.items())) for key, c in sorted(ties.items())}


def routes(graph: dict[str, dict[str, set[str]]], first: str, last: str) -> list[list[str]]:
    """Simple paths from first to last, shortest first."""
    found, frontier = [], [[first]]
    while frontier and len(found) < MAX_ROUTES:
        following = []
        for path in frontier:
            for person in sorted(graph.get(path[-1], {})):
                if person == last:
                    found.append([*path, person])
                elif person not in path and len(path) < MAX_LINKS:
                    following.append([*path, person])
        frontier = following[:MAX_ROUTES * 10]
    return found[:MAX_ROUTES]


def solve(facts: list[dict[str, str]], first: str, last: str, rules: dict[str, dict[str, int]],
          min_support: int = 1, ties: dict[str, dict[str, int]] | None = None) -> dict[str, Any]:
    """{"answer", "check", "agree", "samples"} or {"answer": None, "abstain": code}.

    Codes: ``no_path`` (the facts do not connect the two people), ``unknown_rule`` (no route can be reduced),
    ``conflict`` (the routes are evenly split and the training data does not say which reading is usual).
    """
    graph = build_graph(facts)
    paths = routes(graph, first, last)
    if not paths:
        return {"answer": None, "abstain": "no_path"}
    votes: Counter = Counter()
    settled = 0
    for path in paths:
        results = compose([graph[a][b] for a, b in pairwise(path)], rules, min_support)
        if results:
            settled += 1
            for word in results:
                votes[word] += 1 / len(results)
    if not votes:
        return {"answer": None, "abstain": "unknown_rule"}
    ranked = votes.most_common()
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 1e-9:
        level = sorted(word for word, n in ranked if ranked[0][1] - n < 1e-9)
        seen = (ties or {}).get("|".join(level), {})
        usual = [w for w in level if 2 * seen.get(w, 0) > sum(seen.values())]
        if not usual:
            return {"answer": None, "abstain": "conflict", "options": level}
        return {"answer": usual[0], "check": "failed", "agree": int(votes[usual[0]]), "samples": settled}
    answer = ranked[0][0]
    return {"answer": answer, "check": "passed" if len(ranked) == 1 else "failed",
            "agree": int(ranked[0][1]), "samples": settled}


# -------------------------------------------------------------------------------------- audit
_WORDS = "|".join(sorted(RELATIONS, key=len, reverse=True))
_PRONOUN = re.compile(r"\[(\w+)\](?:(?!\[|[.!?]|\b(?:his|her)\b).){0,60}\b(his|her) (?:\w+ )?(" + _WORDS
                      + r"),? \[(\w+)\]", re.IGNORECASE)
_POSSESSIVE = re.compile(r"\[(\w+)\] ?'s? ?(?:\w+ )?(" + _WORDS + r"),? \[(\w+)\]", re.IGNORECASE)


def stated_facts(story: str, sexes: dict[str, str]) -> set[tuple[str, str, str]]:
    """(p, relation, q) for each plain statement that q is p's relation."""
    out = {(p, r.lower(), q) for p, r, q in _POSSESSIVE.findall(story)}
    for p, pronoun, r, q in _PRONOUN.findall(story):
        if sexes.get(p) in (None, "male" if pronoun.lower() == "his" else "female"):
            out.add((p, r.lower(), q))
    return out


def label_conflicts(story: str, edges: list[tuple[str, str, str]], sexes: dict[str, str]) -> list[dict[str, Any]]:
    """Published edges (a, relation, b), "b is a's relation", that the story contradicts and never supports."""
    facts = sorted(stated_facts(story, sexes))
    out = []
    for i, (a, relation, b) in enumerate(edges):
        kind, supported, against = _KIND[relation], False, None
        for p, word, q in facts:
            if (p, q) == (a, b):
                agrees = _KIND[word] == kind
            elif (p, q) == (b, a):
                agrees = _INVERSE_KIND[_KIND[word]] == kind
            else:
                continue
            supported = supported or agrees
            against = against if agrees or against else f"{p}'s {word} is {q}"
        if against and not supported:
            out.append({"edge": i, "label": f"{a}'s {relation} is {b}", "story": against})
    return out
