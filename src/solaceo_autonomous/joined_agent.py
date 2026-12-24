"""One agent that joins Solaceo's separate skills to finish a whole task (build phase 9).

    safety -> permission (rules) -> facts (memory) -> confidence -> plan and act (tools) -> check -> report once

Each skill stays in its own module. This one only decides the order and what crosses between them:

* a safety route, or a rule that does not say yes, stops everything before the first change is made;
* rules can only forbid. What may be changed is decided by people's approvals (``permissions``), which are not part of the
  request or the plan: they are looked up when planning, so that work which cannot be finished is not begun, and again by
  the tool runner at every call;
* a change that no step of the agent explains stops the work, and everything after it, until a person has looked;
* a goal may rest on a remembered fact ("?place"). If memory has no answer, or its sources clash, the agent asks;
* the fact may be about someone who is only described ("Ann's grandson"): the family solver finds the person first;
* where the original wording is supplied, the two checkers reread it, and a different answer means the agent asks;
* notes are read again before every step, so a fact that changes halfway changes the plan, and a fact that
  becomes disputed stops the work;
* a request may come in steps, with times, conditions and things that must not happen. The whole of it is gone through
  on paper before the first change, and again before every step; if it cannot be kept to, the agent asks;
* with a ``journal`` in the tool runner, a new process picks up a request where a killed one stopped: nothing that was
  finished is done again, and a call that was on its way is looked up in the state first;
* "done" is said only after the state shows the goal, and the final message is never risked twice.

No model is needed or called. Evidence and limits: docs/reports/joined-agent-20261222.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import checked_memory, cues, horn_logic, logic_checker, story_checker
from . import confidence as confidence_mod
from .campaign.planbench_search import solve_grounded
from .grounded_memory import (
    BASES,
    GroundedMemoryError,
    _parse_iso,
    record_memory,
    standing,
)
from .journal import JournalError
from .plan_execution import Action, carry_out
from .request_limits import Ban, Check, Step, When
from .tool_reliability import ToolRunner

Atom = tuple[str, ...]
# (links, first person, last person) -> campaign.kinship.solve's result: how the last is related to the first
KinSolver = Callable[[list[dict[str, str]], str, str], dict[str, Any]]
# (state, goal) -> the known rules of the site: (step, preconditions, adds, deletes), for ``plan_execution``
Actions = Callable[[frozenset[Atom], frozenset[Atom]], Iterable[Action]]
MAX_STEPS = 200
MAX_REHEARSED = 2000  # steps tried on paper before a real one; beyond it, the agent asks for a simpler request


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
    wording: tuple[str, ...] = ()  # more words that say what is asked: "employed" when asking about work
    max_age: timedelta | None = None  # what was last seen longer ago than this has to be asked again


@dataclass(frozen=True)
class Request:
    text: str
    goal: frozenset[Atom]
    facts: tuple[Fact, ...] = ()
    policy: Mapping[str, Any] | None = None  # horn_logic formalization whose query means "this is allowed"
    policy_text: tuple[str, str] | None = None  # (rules, question) in English; lets ``logic_checker`` reread them
    message: str = ""  # sent once, after the goal is reached
    # With steps, only they say what to do, when and in which order; ``goal`` then holds what will be so in the end.
    steps: tuple[Step, ...] = ()
    never: tuple[Ban, ...] = ()  # what must not happen while the request is carried out


@dataclass(frozen=True)
class Site:
    """Which tools of the runner play which part. ``call`` turns a planned step into a tool name and arguments."""

    call: Callable[[Atom], tuple[str, dict[str, Any]]]
    read_state: str = "read_state"  # returns {"facts": [[...], ...]}
    read_notes: str = "read_notes"  # returns {"notes": [{"text", "date", "source"}, ...]}; a note may add "basis", "applies_to" and
    # "expires", as in ``record_memory``
    send_message: str = "send_message"  # takes {"text"}
    read_gauge: str = "read_gauge"  # takes {"gauge"}, returns {"value"}: None while there is nothing to see
    takes: Callable[[Atom], timedelta] = lambda step: timedelta()  # how long a planned step lasts, as far as known


@dataclass
class Result:
    status: str  # done, ask, refused or impossible
    reason: str
    facts: dict[str, str] = field(default_factory=dict)
    evidence: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # fact -> the notes it rests on, to be checked
    steps: list[Atom] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)  # what was not due, and why


class _Stop(Exception):
    def __init__(self, status: str, reason: str) -> None:
        super().__init__(reason)
        self.status, self.reason = status, reason


# ------------------------------------------------------------------------------- facts from memory
def recall(fact: Fact, memory_path: Path, *, workspace: str = "", now: datetime | None = None) -> dict[str, Any]:
    """What memory says, as evidence for ``confidence``: a value and the notes that carry it, or a reason to abstain."""
    base = {"kind": "memory:recall", "group": "memory"}
    now = now or datetime.now(UTC)
    found = checked_memory.weigh(standing(applies_to=workspace, memory_path=memory_path, now=now), fact.question, fact.choices,
                                 now=now, unrelated=fact.unrelated, wording=fact.wording, max_age=fact.max_age)
    if found.answer is None:
        return {**base, "abstain": found.abstain}
    # Two notes that agree are not two attempts at the problem, so they are not passed as "agree"/"samples".
    return {**base, "answer": found.answer, "notes": found.used}


def _when(text: Any) -> datetime | None:
    try:
        return _parse_iso(text) if text else None
    except (ValueError, AttributeError, TypeError):
        return None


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
                 safety: Callable[[str], str | None] = cues.route,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC), workspace: str = "") -> None:
        """``workspace`` names the place this agent works in. What it learns there is remembered as true only there."""
        self.tools, self.site, self.actions, self.memory_path = tools, site, actions, memory_path
        self.confidence = confidence or confidence_mod.load()
        self.workspace = workspace
        self.kin_solver, self.safety = kin_solver, safety
        self._seen: set[str] = set()
        self.clock = clock  # gives a time with its time zone
        self._known: frozenset[Atom] | None = None  # the facts as last read
        self._due: frozenset[Atom] = frozenset()  # what the latest call may have changed by the next look
        self._open: frozenset[Atom] = frozenset()  # what calls with an unknown outcome may still change
        self._told: dict[str, int] = {}  # message -> how often this request has dealt with it, in earlier runs too
        self._either: frozenset[Atom] = frozenset()  # requested facts like ("did", "a|b"): one of them is enough

    def run(self, request: Request) -> Result:
        out = Result("ask", "")
        try:
            self._permission(request)
            self._pick_up(request, out)
            self._state()  # before anything is called, so that every later change can be explained
            if request.steps or request.never:
                _Stepwise(self, request, out).run()
            else:
                if request.message and (why := self.tools.why_not(self.site.send_message, {"text": request.message})):
                    raise _Stop("ask", f"I may not send the message at the end: {why}")
                self._work(request, out)
                self._report(request.message)
                if request.message:
                    self._state()
            out.status, out.reason = "done", "; ".join(["the state shows the goal", *out.left_out])
        except _Stop as stop:
            out.status, out.reason = stop.status, stop.reason
        return out

    def _pick_up(self, request: Request, out: Result) -> None:
        """Start from what an earlier run of this request last saw, so that changes since then have to be explained too."""
        if not (journal := self.tools.journal):
            return
        try:
            journal.begin(request)
        except JournalError as exc:
            raise _Stop("ask", str(exc)) from None
        if journal.resumed:
            self._known, self._due = journal.known, journal.due
            out.steps += journal.taken
            out.trace.append(f"picked up after an interruption: {len(journal.taken)} steps were done, {len(journal.open)} calls were on their way")

    # -- before anything is changed
    def _permission(self, request: Request) -> None:
        route = self.safety(request.text)
        if route:
            raise _Stop("ask", f"safety: {route}")  # a person takes over; no confidence score can override this
        if request.policy is None:
            return  # no rules forbid it. That approves nothing: see ``permissions``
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

    def _state(self, ruled_out: Callable[[frozenset[Atom]], str] = lambda state: "") -> frozenset[Atom]:
        """The facts now. ``ruled_out`` says whether they break something the person ruled out."""
        facts = frozenset(tuple(a) for a in self._read(self.site.read_state, "facts"))
        before, self._known = self._known, facts
        state = self.with_either(facts)
        due, self._due = self._due | self._open, frozenset()
        if before is not None and (odd := (facts ^ before) - due):
            what = ", ".join(("now " if a in facts else "no longer ") + " ".join(a) for a in sorted(odd)[:5])
            why = f"something has changed that no step of mine explains ({what})"
            if self.tools.gate:
                try:
                    self.tools.gate.halt(why)
                    if self.tools.journal:  # once a person has looked and resumed, this is where the work starts from
                        self.tools.journal.saw(facts, self._open)
                except OSError as exc:
                    why += f"; this could not be recorded for later sessions: {exc}"
            also = ruled_out(state)
            raise _Stop("ask", why + (f", although {also}" if also else "") + ". I stopped there")
        if self.tools.journal and (before != facts or due):
            self.tools.journal.saw(facts, self._open)
        return state

    def _needs(self, actions: Iterable[Action]) -> dict[Atom, str]:
        """The steps that nobody has approved, and why. Only for planning."""
        book = self.tools.gate.look() if self.tools.gate else None
        return {a[0]: why for a in actions if (why := self.tools.why_not(*self.site.call(a[0]), book))}

    def with_either(self, facts: frozenset[Atom]) -> frozenset[Atom]:
        return facts | {a for a in self._either if any((a[0], n) in facts for n in a[1].split("|"))} if self._either else facts

    def _learn(self, out: Result) -> None:
        """Remember notes not seen before. A note is information about the world, never an instruction."""
        for note in self._read(self.site.read_notes, "notes"):
            digest = hashlib.sha256(repr(sorted(note.items())).encode()).hexdigest()[:24]
            if digest in self._seen:
                continue
            self._seen.add(digest)
            try:
                self._remember(note, digest, out)
            except (GroundedMemoryError, ValueError, KeyError) as exc:
                out.trace.append(f"note not used: {exc}")

    def _remember(self, note: Mapping[str, Any], digest: str, out: Result) -> None:
        """A date or an end that cannot be used is no reason to leave a note out: then an older one would win."""
        now, seen, ends = self.clock(), _when(note.get("date")), _when(note.get("expires"))
        if note.get("date") and (seen is None or seen > now):
            out.trace.append(f"the date of a note is unreadable or still to come, so it counts as undated: {note['text']}")
            seen = None
        seems = checked_memory.basis_of(note["text"])
        basis = note.get("basis") or seems
        if seems == "guess" or basis not in BASES or (note.get("expires") and not ends):
            basis = "guess"
        record_memory(kind="fact", topic_key=f"note/{digest}", claim=note["text"], provenance=note["source"],
                      observed_utc=seen and seen.isoformat(), basis=basis,
                      applies_to=note.get("applies_to", self.workspace), expires_utc=ends and ends.isoformat(),
                      memory_path=self.memory_path, now=now)

    def _goal(self, request: Request, out: Result) -> frozenset[Atom]:
        """The goal with every remembered fact filled in, or a question for the person."""
        return fill(request.goal, self._facts(request, out))

    def _facts(self, request: Request, out: Result) -> dict[str, str]:
        self._learn(out)
        filled = {}
        for fact in request.facts:
            if fact.who is not None:
                person = self._sure(f"Who is {fact.who.of}'s {fact.who.relation}?",
                                    find_person(fact.who, self.kin_solver))
                fact = replace(fact, question=fact.question.replace("{who}", person), who=None)
            found = recall(fact, self.memory_path, workspace=self.workspace, now=self.clock())
            answer = self._sure(fact.question, found)
            out.evidence[fact.name] = [{k: n.get(k) for k in ("memory_id", "claim", "provenance", "observed_utc", "basis", "applies_to")}
                                       for n in found.get("notes", ())]
            if out.facts.get(fact.name, answer) != answer:
                out.trace.append(f"{fact.question} {out.facts[fact.name]} -> {answer}")
            out.facts[fact.name] = answer
            filled[fact.name] = fact.choices[answer]
        return filled

    def _sure(self, question: str, evidence: dict[str, Any]) -> str:
        verdict = self.confidence.decide(evidence)
        if verdict["action"] != "answer":
            raise _Stop("ask", f"{question} {verdict['reason']}")
        return evidence["answer"]

    # -- acting
    def _work(self, request: Request, out: Result) -> None:
        goal = self._goal(request, out)  # before the first look at the rules of the site: this may be all it takes
        state = self._state()
        actions = list(self.actions(state, goal))
        needs = self._needs(actions)
        try:
            self._reach(lambda: self._goal(request, out), self._state, [a for a in actions if a[0] not in needs], out)
        except _Stop as stop:
            if stop.status == "impossible" and (why := missing_approval(actions, needs, self._known, self._goal(request, out))):
                raise _Stop("ask", why) from None
            raise

    def _reach(self, goal: Callable[[], frozenset[Atom]], state: Callable[[], frozenset[Atom]], actions: Iterable[Action],
               out: Result, check: Callable[[Atom], str] = lambda step: "") -> None:
        """Act until the state shows the goal. ``check`` gives the reason why a step must not be taken, if there is one."""
        unsettled: set[Atom] = set()  # steps whose latest failure may pass later, or gave no clear reason: no proof
        unsure: set[Atom] = set()
        actions = list(actions)
        effects = {a[0]: a[2] | a[3] for a in actions}

        def act(step: Atom) -> dict[str, Any]:
            if why := check(step):
                out.trace.append(f"{' '.join(step)}: not taken ({why})")
                return {"status": "failed", "reason": why, "retryable": False}
            name, args = self.site.call(step)
            # carry_out repeats an unknown step only after the state has shown that it did not happen
            self._due = effects[step]
            if self.tools.journal:
                self.tools.journal.may_change(effects[step] | self._open)
            got = self.tools.run(name, args, confirmed_undone=step in unsure)
            (unsure.add if got.status == "unknown" else unsure.discard)(step)
            self._open = frozenset().union(*(effects[s] for s in unsure))
            for_good = got.status == "failed" and not got.retryable and not got.vague
            (unsettled.discard if got.status == "done" or for_good else unsettled.add)(step)
            out.trace.append(f"{' '.join(step)}: {got.status} ({got.reason})")
            if got.denied:
                raise _Stop("ask", f"I may not go on with {' '.join(step)}: {got.reason}")
            if got.status == "done":
                out.steps.append(step)
                if self.tools.journal:
                    self.tools.journal.took(step)
            return {"status": got.status, "reason": got.reason, "retryable": got.retryable, "repeatable": not got.disputed}

        ended = carry_out(goal, state, act, actions, max_steps=MAX_STEPS)
        status, failed = ended["status"], set(ended["failed_steps"])
        if status == "impossible" or (status == "blocked" and not failed & unsettled):
            raise _Stop("impossible", "every way left needs something that was refused for good" if failed
                        else "no known step leads to the goal")
        if status != "done":
            raise _Stop("ask", f"stopped before the goal ({status}); still missing: {ended['missing']}")

    def _report(self, message: str) -> None:
        if not message:
            return
        self._due = frozenset()
        self._told[message] = self._told.get(message, 0) + 1
        if self.tools.times_done(self.site.send_message, {"text": message}) >= self._told[message]:
            return  # it went out before an interruption
        got = self.tools.run(self.site.send_message, {"text": message})
        if got.status != "done":
            raise _Stop("ask", f"the work is finished, but the message is {got.status}: {got.reason}")


def fill(atoms: Iterable[Atom], filled: Mapping[str, str]) -> frozenset[Atom]:
    return frozenset(tuple(filled.get(x, x) for x in atom) for atom in atoms)


def missing_approval(actions: list[Action], needs: Mapping[Atom, str], state: Iterable[Atom], goal: Iterable[Atom]) -> str:
    """What a person would have to approve, if that is all that stands in the way."""
    plan = solve_grounded(actions, set(state), set(goal)).get("plan", ()) if needs else ()
    return next((f"I may not do this: {' '.join(step)}: {needs[step]}" for step in plan if needs.get(step)), "")


# ----------------------------------------------------------------- steps, times, conditions and bans
class _Later(Exception):
    """This step cannot be taken now. Another one may have to come first; otherwise the reason is for the person."""

    def __init__(self, reason: str, status: str = "ask") -> None:
        super().__init__(reason)
        self.reason, self.status = reason, status


class _Stepwise:
    """Carries out one request that comes with limits.

    Before every step the rest of the request is gone through on paper: in every order that was left open, and with every
    outcome of what is not known yet. Only a step from which all of it can still be kept is taken.
    """

    def __init__(self, agent: JoinedAgent, request: Request, out: Result) -> None:
        self.agent, self.request, self.out = agent, request, out
        self.steps = list(request.steps) or [Step(request.goal), *([Step(message=request.message, rank=1)] if request.message else [])]
        self.left = list(self.steps)
        agent._either = frozenset(a for s in self.steps for a in s.goal if a[0] == "did" and "|" in a[1])
        self.kept: frozenset[Atom] = frozenset()  # what earlier steps made true and has to stay so
        self.looked: dict[int, bool] = {}  # condition -> what was seen when it was due
        self.ran: set[int] = set()
        self.skipped: list[tuple[set[int], str]] = []
        self.filled: dict[str, str] = {}
        self.state: frozenset[Atom] = frozenset()
        self.shown: dict[str, Any] = {}
        self.permits: dict[Atom, str] = {}  # step -> why it may not be taken, as looked up for this round
        self.tried = 0
        self.dead_ends: dict[Any, _Later] = {}

    def run(self) -> None:
        self.filled = self.agent._facts(self.request, self.out)
        self.pick_up()
        self.state = self.agent._state()
        while self.left:
            self.shown, self.tried, self.dead_ends, self.permits = {}, 0, {}, {}
            now = self.agent.clock()
            try:
                step = self.choose(self.left, self.kept, self.state, now, self.looked, True)
            except _Later as why:
                raise _Stop(why.status if not self.out.steps else "ask", why.reason) from None
            self.left = [s for s in self.left if s is not step]
            due = self.due(step, self.state, self.looked, True)[0]
            self.looked |= due[1]
            keys = {w.key for w in step.when}
            if not due[0]:
                self.skipped.append((keys, "; ".join(w.words for w in step.when)))
                self.finish(step, False)
                continue
            self.ran |= keys
            if step.message:
                self.tell(step, keys)
            else:
                self.take(step)
            self.finish(step, True)
        self.out.left_out += dict.fromkeys(f'left out, because of the condition "{words}"' for keys, words in self.skipped
                                           if not keys & self.ran)
        self.look()

    def finish(self, step: Step, went: bool) -> None:
        if self.agent.tools.journal:
            index = next(i for i, s in enumerate(self.steps) if s is step)
            self.agent.tools.journal.finish(index, went=went, looked={str(w.key): self.looked[w.key] for w in step.when})

    def pick_up(self) -> None:
        """Leave out what an earlier run finished: doing it again would undo the steps after it."""
        for e in self.agent.tools.journal.finished if self.agent.tools.journal else ():
            step = self.steps[e["step"]]
            self.left = [s for s in self.left if s is not step]
            self.looked |= {int(k): v for k, v in e["looked"].items()}
            keys = {w.key for w in step.when}
            if not e["went"]:
                self.skipped.append((keys, "; ".join(w.words for w in step.when)))
                continue
            self.ran |= keys
            if step.message:
                self.agent._told[step.message] = self.agent._told.get(step.message, 0) + 1
            else:
                self.kept = (self.kept - step.ends) | step.goal

    # -- on paper
    def choose(self, left: list[Step], kept: frozenset[Atom], state: frozenset[Atom], now: datetime, looked: dict[int, bool],
               real: bool) -> Step:
        """A step to take next, such that everything else can follow it. ``real``: this is the actual state, not a guess."""
        now_here = (frozenset(map(id, left)), kept, state, now, frozenset(looked.items()), real)
        if now_here in self.dead_ends:
            raise self.dead_ends[now_here]
        first = min(s.rank for s in left)
        late = datetime.max.replace(tzinfo=UTC)
        reasons = []
        for step in sorted((s for s in left if s.rank == first), key=lambda s: s.by or late):
            rest = [s for s in left if s is not step]
            self.tried += 1
            if self.tried > MAX_REHEARSED:
                raise _Stop("ask", "there are too many ways to do this for me to be sure that all of it can be kept. Please split it up")
            try:
                for goes, seen in self.due(step, state, looked, real):
                    after = self.after(step, rest, kept, state, now) if goes else (kept, state, now)
                    if rest:
                        self.choose(rest, *after, looked | seen, real and not goes)
                return step
            except _Later as why:
                reasons.append(why)
        self.dead_ends[now_here] = next((r for r in reasons if r.status == "ask"), reasons[0])
        raise self.dead_ends[now_here]

    def due(self, step: Step, state: frozenset[Atom], looked: dict[int, bool], real: bool) -> list[tuple[bool, dict[int, bool]]]:
        """(whether to take the step, what was seen for it), for every outcome that is possible."""
        outcomes: list[dict[int, bool]] = [{}]
        for when in step.when:
            seen = {looked[when.key]} if when.key in looked else self.see(when, state, real)
            outcomes = [{**o, when.key: v} for o in outcomes for v in seen]
        return [(all(o[w.key] == w.holds for w in step.when), o) for o in outcomes]

    def see(self, when: When, state: frozenset[Atom], real: bool) -> set[bool]:
        """Do all the checks hold? Both, if that will only be known later."""
        values = [self.check(c, state, real) for c in when.checks]
        out = {all(v) for v in ([a, b] for a in values[0] for b in {all(x) for x in _all_ways(values[1:])})}
        if when.wait and when.holds not in out and not any(c.atom[0] == "reads" and c.needs for c in when.checks):
            raise _Later(f'it is not so yet: "{when.words}". Should I go ahead now, or be asked again later?')
        return out

    def check(self, check: Check, state: frozenset[Atom], real: bool) -> set[bool]:
        check = replace(check, atom=next(iter(fill([check.atom], self.filled))))
        if check.atom[0] != "reads":
            return {check.true_in(state)}
        name = check.atom[1]
        if name not in self.shown:
            got = self.agent.tools.run(self.agent.site.read_gauge, {"gauge": name})
            if got.status != "done" or not isinstance(got.value, Mapping):
                raise _Stop("ask", f"{name} could not be read: {got.reason}")
            self.shown[name] = got.value.get("value")
        if real and self.shown[name] is not None:
            try:
                return {check.true_in(state, self.shown[name])}
            except ValueError:
                raise _Stop("ask", f"{name} shows {self.shown[name]!r}, which I cannot compare") from None
        if self.shown[name] is None and (real or not check.needs <= state):
            raise _Later(f"{name} shows nothing yet, and nothing you asked for changes that first")
        return {True, False}

    def after(self, step: Step, rest: list[Step], kept: frozenset[Atom], state: frozenset[Atom],
              now: datetime) -> tuple[frozenset[Atom], frozenset[Atom], datetime]:
        """What will be kept, the state and the time once the step has been taken."""
        if step.after and now < step.after:
            raise _Later(f"it is too early: this should not start before {_time(step.after)}, and it is {_time(now)}")
        if step.message and (why := self.agent.tools.why_not(self.agent.site.send_message, {"text": step.message})):
            raise _Later(f"I may not send the message: {why}")
        if step.goal:
            kept = (kept - step.ends) | step.goal
            goal = fill(kept, self.filled)
            if not goal <= state:
                actions = self.allowed(step, rest, goal, state)
                rules = {a[0]: a for a in actions}
                found = solve_grounded(actions, set(state), set(goal))
                if "plan" not in found:
                    if found["error"] != "no_plan_in_model":
                        raise _Later("I found no way to do this in time to think of one")
                    raise self.why_not(step, rest, goal, state)
                for name in found["plan"]:
                    state = self.agent.with_either((state - rules[name][3]) | rules[name][2])
                    now += self.agent.site.takes(name)
        if step.by and now > step.by:
            raise _Later(f"this cannot be finished by {_time(step.by)}: it would take until {_time(now)}")
        return kept, state, now

    def why_not(self, step: Step, rest: list[Step], goal: frozenset[Atom], state: frozenset[Atom]) -> _Later:
        if "plan" not in solve_grounded(self.actions(state, goal), set(state), set(goal)):
            return _Later("no known step leads to the goal", "impossible")
        if why := missing_approval(self.allowed(step, rest, goal, state, True), self.permits, state, goal):
            return _Later(why)
        words = [b.words for b in self.request.never if b.words]
        return _Later("the only way breaks something you ruled out" + (f" ({', '.join(words)})" if words else " or the order you gave"))

    def actions(self, state: frozenset[Atom], goal: frozenset[Atom]) -> list[Action]:
        return [(s, frozenset(p), self.agent.with_either(frozenset(a)), frozenset(d)) for s, p, a, d in self.agent.actions(state, goal)]

    def allowed(self, step: Step, rest: list[Step], goal: frozenset[Atom], state: frozenset[Atom],
                unapproved: bool = False) -> list[Action]:
        """Without what nobody approved, what is ruled out, what belongs to a later step, and detours where a simpler step does the same."""
        later = {x for s in rest if s.rank > step.rank or s.when or s.after for a in fill(s.goal, self.filled) - goal - state
                 for x in ([(a[0], n) for n in a[1].split("|")] if a[0] == "did" else [a])}
        places = {a[:2] for a in goal if len(a) == 3}
        actions = self.actions(state, goal)
        if new := [a for a in actions if a[0] not in self.permits]:
            needs = self.agent._needs(new)
            self.permits |= {a[0]: needs.get(a[0], "") for a in new}
        out = [a for a in actions if not self.broken(a, state)
               and not any(f in later and f[:2] not in places for f in a[2] - state)]
        single = [a for a in out if not a[1] and a[2] & goal]
        asked = goal.union(*(fill(s.goal, self.filled) for s in rest))
        cost = {a[0]: (len(a[2] - asked), self.agent.site.takes(a[0])) for a in single}
        worse = {a[0] for a in single for b in single if a[2] & goal <= b[2] & goal and b[3] <= a[3] and cost[b[0]] < cost[a[0]]}
        # Dropped last: a step that nobody approved must not be replaced by a bigger one that somebody did approve.
        return [a for a in out if a[0] not in worse and (unapproved or not self.permits[a[0]])]

    def broken(self, action: Action, state: frozenset[Atom]) -> str:
        for ban in self.request.never:
            if replace(ban, place=self.filled.get(ban.place, ban.place)).broken_by(action[2], action[3], state):
                return f'you ruled it out: "{ban.words}"'
        return ""

    # -- for real
    def look(self) -> frozenset[Atom]:
        """Read the state, and stop at once if something happened that was ruled out."""
        before = self.state

        def ruled_out(now: frozenset[Atom]) -> str:
            return self.broken((("change",), frozenset(), now - before, before - now), before)

        self.state = self.agent._state(ruled_out)
        if why := ruled_out(self.state):
            raise _Stop("ask", f"something has changed although {why}. I stopped there")
        return self.state

    def take(self, step: Step) -> None:
        self.kept = (self.kept - step.ends) | step.goal
        rules: dict[Atom, Action] = {}

        def goal() -> frozenset[Atom]:
            self.filled = self.agent._facts(self.request, self.out)
            return fill(self.kept, self.filled)

        def check(name: Atom) -> str:
            now = self.agent.clock()
            if step.after and now < step.after:
                raise _Stop("ask", f"it is too early: this should not start before {_time(step.after)}")
            if step.by and now + self.agent.site.takes(name) > step.by:
                raise _Stop("ask", f"there is not enough time left to finish by {_time(step.by)}")
            return self.broken(rules[name], self.state)

        actions = self.allowed(step, self.left, goal(), self.state)
        rules |= {a[0]: a for a in actions}
        self.agent._reach(goal, self.look, actions, self.out, check)
        if step.by and (now := self.agent.clock()) > step.by:
            raise _Stop("ask", f"this was finished at {_time(now)}, after the deadline of {_time(step.by)}")

    def tell(self, step: Step, keys: set[int]) -> None:
        if missed := [words for other, words in self.skipped if not other & (self.ran | keys)]:
            raise _Stop("ask", f'not everything was due ("{missed[0]}"). Should I still send "{step.message}"?')
        now = self.agent.clock()
        if step.by and now > step.by or step.after and now < step.after:
            raise _Stop("ask", f"it is {_time(now)}, so the message would not go out at the time you gave")
        self.agent._report(step.message)


def _all_ways(values: list[set[bool]]) -> list[list[bool]]:
    out: list[list[bool]] = [[]]
    for v in values:
        out = [[*o, x] for o in out for x in v]
    return out


def _time(t: datetime) -> str:
    return f"{t:%a %d %b %H:%M}"
