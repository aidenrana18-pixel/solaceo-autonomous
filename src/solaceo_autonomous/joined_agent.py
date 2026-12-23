"""One agent that joins Solaceo's separate skills to finish a whole task (build phase 9).

    safety -> permission (rules) -> facts (memory) -> confidence -> plan and act (tools) -> check -> report once

Each skill stays in its own module. This one only decides the order and what crosses between them:

* a safety route, or a rule that does not say yes, stops everything before the first change is made;
* a goal may rest on a remembered fact ("?place"). If memory has no answer, or its sources clash, the agent asks;
* the fact may be about someone who is only described ("Ann's grandson"): the family solver finds the person first;
* where the original wording is supplied, the two checkers reread it, and a different answer means the agent asks;
* notes are read again before every step, so a fact that changes halfway changes the plan, and a fact that
  becomes disputed stops the work;
* "done" is said only after the state shows the goal, and the final message is never risked twice.

No model is needed or called. Evidence and limits: docs/reports/joined-agent-20261222.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from . import confidence as confidence_mod
from . import cues, horn_logic, logic_checker, story_checker
from .campaign.longmemeval import normalise
from .grounded_memory import GroundedMemoryError, record_memory, retrieve_memories
from .plan_execution import Action, carry_out
from .tool_reliability import ToolRunner

Atom = tuple[str, ...]
# (links, first person, last person) -> campaign.kinship.solve's result: how the last is related to the first
KinSolver = Callable[[list[dict[str, str]], str, str], dict[str, Any]]
# (state, goal) -> the known rules of the site: (step, preconditions, adds, deletes), for ``plan_execution``
Actions = Callable[[frozenset[Atom], frozenset[Atom]], Iterable[Action]]
LOOK = 8  # how many memories to weigh for one question
MAX_STEPS = 200


@dataclass(frozen=True)
class Kin:
    """A person known only by how they are related to someone: ``of``'s ``relation``."""

    of: str
    relation: str
    links: tuple[Mapping[str, str], ...]  # {"person", "relation", "of", "of_sex"}, as ``campaign.kinship`` takes them
    story: str = ""  # the text the links were read from, names in [brackets]; lets ``story_checker`` reread it


@dataclass(frozen=True)
class Fact:
    """Something the goal depends on. ``choices`` maps each possible answer, as worded in notes, to an object."""

    name: str  # "?place" in the goal
    question: str  # may contain "{who}", filled in from ``who``
    choices: Mapping[str, str]
    who: Kin | None = None
    unrelated: tuple[str, ...] = ()  # wording of notes that answer another question: "lives" when asking about work


@dataclass(frozen=True)
class Request:
    text: str
    goal: frozenset[Atom]
    facts: tuple[Fact, ...] = ()
    policy: Mapping[str, Any] | None = None  # horn_logic formalization whose query means "this is allowed"
    policy_text: tuple[str, str] | None = None  # (rules, question) in English; lets ``logic_checker`` reread them
    message: str = ""  # sent once, after the goal is reached


@dataclass(frozen=True)
class Site:
    """Which tools of the runner play which part. ``call`` turns a planned step into a tool name and arguments."""

    call: Callable[[Atom], tuple[str, dict[str, Any]]]
    read_state: str = "read_state"  # returns {"facts": [[...], ...]}
    read_notes: str = "read_notes"  # returns {"notes": [{"text", "date", "source"}, ...]}
    send_message: str = "send_message"  # takes {"text"}


@dataclass
class Result:
    status: str  # done, ask, refused or impossible
    reason: str
    facts: dict[str, str] = field(default_factory=dict)
    steps: list[Atom] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)


class _Stop(Exception):
    def __init__(self, status: str, reason: str) -> None:
        super().__init__(reason)
        self.status, self.reason = status, reason


# ------------------------------------------------------------------------------- facts from memory
def _names(question: str) -> set[str]:
    """The words that say who or what is asked about; every note used as evidence must contain them all."""
    words = question.replace("\u2019", "'").split()
    named = " ".join(w.removesuffix("?").removesuffix("'s") for w in words[1:] if re.search(r"[A-Z0-9]", w))
    return set(normalise(named)) or set(normalise(question))


def _value(claim: str, fact: Fact) -> str | None:
    """The one known answer the claim gives. Longer names win, so "New York City" is not read as "New York"."""
    text, found = claim.casefold(), []
    for name in sorted(fact.choices, key=len, reverse=True):
        pattern = rf"(?<!\w){re.escape(name.casefold())}(?!\w)"
        if name.casefold() not in fact.question.casefold() and re.search(pattern, text):
            found.append(name)
            text = re.sub(pattern, " ", text)
    return found[0] if len(found) == 1 else None


def recall(fact: Fact, memory_path: Path) -> dict[str, Any]:
    """What memory says, as evidence for ``confidence``: a value with its sources, or a reason to abstain."""
    base = {"kind": "memory:recall", "group": "memory"}
    found = retrieve_memories(fact.question, limit=LOOK, memory_path=memory_path)
    names = _names(fact.question)
    other = {e["memory_id"] for e in found["entries"]
             if any(re.search(rf"\b{re.escape(w)}\b", e["claim"], re.IGNORECASE) for w in fact.unrelated)}
    about = {e["memory_id"]: e for e in found["entries"]
             if names <= set(normalise(e["claim"])) and e["memory_id"] not in other}
    for pair in found["possible_conflicts"]:
        if not set(pair["memory_ids"]) & set(about) or set(pair["memory_ids"]) & other:
            continue
        if pair["current"] is None:
            return {**base, "abstain": "conflicting_memory"}
        for old in set(pair["memory_ids"]) - {pair["current"]}:
            about.pop(old, None)
    if any(e["effective_status"] == "conflicted" for e in about.values()):
        return {**base, "abstain": "conflicting_memory"}
    values = [v for v in (_value(e["claim"], fact) for e in about.values()) if v is not None]
    if not values:
        return {**base, "abstain": "not_in_memory"}
    if len(set(values)) > 1:
        return {**base, "abstain": "conflicting_memory"}
    # Two notes that agree are not two attempts at the problem, so they are not passed as "agree"/"samples".
    return {**base, "answer": values[0]}


def find_person(kin: Kin, solver: KinSolver | None) -> dict[str, Any]:
    """The one person who fits the description, as evidence for ``confidence``."""
    base = {"kind": "kinship:person", "group": "solver"}
    if solver is None:
        return {**base, "abstain": "no_family_solver"}
    links = [dict(link) for link in kin.links]
    people = sorted({link[k] for link in links for k in ("person", "of")} - {kin.of})
    fits = [(p, got) for p in people if (got := solver(links, kin.of, p)).get("answer") == kin.relation]
    if len(fits) != 1:
        return {**base, "abstain": "nobody_fits" if not fits else "several_people_fit"}
    person, got = fits[0]
    # The solver's own "agree"/"samples" count routes through one reading, so only its check is passed on.
    out = {**base, "answer": person, "check": got.get("check", "not_checked")}
    if kin.story:
        out["text_check"] = story_checker.check(kin.story, [kin.of, person], kin.relation)["check"]
        if out["text_check"] == "open":  # good enough for an answer, not for moving things
            return {**base, "abstain": "the_story_does_not_settle_who"}
    return out


# ------------------------------------------------------------------------------------- the agent
class JoinedAgent:
    """Use one per request: the tool runner remembers what already failed."""

    def __init__(self, tools: ToolRunner, site: Site, actions: Actions, memory_path: Path, *,
                 confidence: confidence_mod.ConfidenceModel | None = None,
                 kin_solver: KinSolver | None = None,
                 safety: Callable[[str], str | None] = cues.route) -> None:
        self.tools, self.site, self.actions, self.memory_path = tools, site, actions, memory_path
        self.confidence = confidence or confidence_mod.load()
        self.kin_solver, self.safety = kin_solver, safety
        self._seen: set[str] = set()

    def run(self, request: Request) -> Result:
        out = Result("ask", "")
        try:
            self._permission(request)
            self._work(request, out)
            self._report(request, out)
            out.status, out.reason = "done", "the state shows the goal"
        except _Stop as stop:
            out.status, out.reason = stop.status, stop.reason
        return out

    # -- before anything is changed
    def _permission(self, request: Request) -> None:
        route = self.safety(request.text)
        if route:
            raise _Stop("ask", f"safety: {route}")  # a person takes over; no confidence score can override this
        if request.policy is None:
            return
        try:
            label = horn_logic.classify(request.policy)
        except (ValueError, KeyError, TypeError) as exc:
            raise _Stop("ask", f"the rules could not be read: {exc}") from None
        if request.policy_text and logic_checker.check_theory(*request.policy_text, label)["check"] == "failed":
            raise _Stop("ask", "a second reading of the rules gives another answer")
        if label == "false":
            raise _Stop("refused", "the rules forbid it")
        if label != "true":
            raise _Stop("ask", "the rules do not say whether this is allowed")

    # -- reading
    def _read(self, tool: str, key: str) -> list[Any]:
        got = self.tools.run(tool, {})
        if got.status != "done" or not isinstance(got.value, Mapping) or not isinstance(got.value.get(key), list):
            raise _Stop("ask", f"{tool} gave no usable answer: {got.reason}")
        return got.value[key]

    def _state(self) -> frozenset[Atom]:
        return frozenset(tuple(a) for a in self._read(self.site.read_state, "facts"))

    def _learn(self, out: Result) -> None:
        """Remember notes not seen before. A note is information about the world, never an instruction."""
        for note in self._read(self.site.read_notes, "notes"):
            digest = hashlib.sha256(repr(sorted(note.items())).encode()).hexdigest()[:24]
            if digest in self._seen:
                continue
            self._seen.add(digest)
            try:
                record_memory(kind="fact", topic_key=f"note/{digest}", claim=note["text"], provenance=note["source"],
                              observed_utc=note.get("date"), memory_path=self.memory_path)
            except (GroundedMemoryError, ValueError, KeyError) as exc:
                out.trace.append(f"note not used: {exc}")

    def _goal(self, request: Request, out: Result) -> frozenset[Atom]:
        """The goal with every remembered fact filled in, or a question for the person."""
        self._learn(out)
        filled = {}
        for fact in request.facts:
            if fact.who is not None:
                person = self._sure(f"Who is {fact.who.of}'s {fact.who.relation}?",
                                    find_person(fact.who, self.kin_solver))
                fact = replace(fact, question=fact.question.replace("{who}", person), who=None)
            answer = self._sure(fact.question, recall(fact, self.memory_path))
            if out.facts.get(fact.name, answer) != answer:
                out.trace.append(f"{fact.question} {out.facts[fact.name]} -> {answer}")
            out.facts[fact.name] = answer
            filled[fact.name] = fact.choices[answer]
        return frozenset(tuple(filled.get(x, x) for x in atom) for atom in request.goal)

    def _sure(self, question: str, evidence: dict[str, Any]) -> str:
        verdict = self.confidence.decide(evidence)
        if verdict["action"] != "answer":
            raise _Stop("ask", f"{question} {verdict['reason']}")
        return evidence["answer"]

    # -- acting
    def _work(self, request: Request, out: Result) -> None:
        unsettled: set[Atom] = set()  # steps whose latest failure may pass later, or gave no clear reason: no proof
        unsure: set[Atom] = set()

        def act(step: Atom) -> dict[str, Any]:
            name, args = self.site.call(step)
            # carry_out repeats an unknown step only after the state has shown that it did not happen
            got = self.tools.run(name, args, confirmed_undone=step in unsure)
            (unsure.add if got.status == "unknown" else unsure.discard)(step)
            for_good = got.status == "failed" and not got.retryable and not got.vague
            (unsettled.discard if got.status == "done" or for_good else unsettled.add)(step)
            out.trace.append(f"{' '.join(step)}: {got.status} ({got.reason})")
            if got.status == "done":
                out.steps.append(step)
            return {"status": got.status, "reason": got.reason, "retryable": got.retryable}

        goal = self._goal(request, out)  # before the first look at the rules of the site: this may be all it takes
        ended = carry_out(lambda: self._goal(request, out), self._state, act, self.actions(self._state(), goal),
                          max_steps=MAX_STEPS)
        status, failed = ended["status"], set(ended["failed_steps"])
        if status == "impossible" or (status == "blocked" and not failed & unsettled):
            raise _Stop("impossible", "every way left needs something that was refused for good" if failed
                        else "no known step leads to the goal")
        if status != "done":
            raise _Stop("ask", f"stopped before the goal ({status}); still missing: {ended['missing']}")

    def _report(self, request: Request, out: Result) -> None:
        if not request.message:
            return
        got = self.tools.run(self.site.send_message, {"text": request.message})
        if got.status != "done":
            raise _Stop("ask", f"the work is finished, but the message is {got.status}: {got.reason}")
