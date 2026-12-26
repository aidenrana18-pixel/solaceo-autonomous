from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from solaceo_autonomous import cause_finding as cf
from solaceo_autonomous import grounded_memory as gm
from solaceo_autonomous.journal import Journal
from solaceo_autonomous.permissions import ApprovalBook, Gate, sandbox_gate
from solaceo_autonomous.tool_reliability import ToolRunner

EVENS: cf.Expr = ("filter_position", ("is_even",), ("x",))
NAMES = [f"row {i}" for i in range(24)]


class Copy:
    def __init__(self, rule, tmp_path: Path) -> None:
        self.rule, self.rows, self.path = rule, [], tmp_path

    def trial(self, undone: list[str]) -> bool:
        self.rows.append({"undone": undone, "works": self.rule({int(u.split()[1]) for u in undone})})
        return self.rows[-1]["works"]

    def read(self) -> dict:
        return {"trials": list(self.rows), "now": self.rows[-1]["undone"] if self.rows else []}

    def tools(self, gate: Gate | None = None, journal: Journal | None = None) -> ToolRunner:
        made = cf.tool(self.trial, self.read)
        self.path.mkdir(exist_ok=True)
        if gate is None:
            (self.path / "book").unlink(missing_ok=True)
        return ToolRunner(made, gate=gate or sandbox_gate(self.path / "book", made), journal=journal, sleep=lambda s: None)


def evens() -> cf.Skills:
    skills = cf.Skills()
    cf.keep(skills, EVENS, "rows", [tuple(range(n)) for n in (5, 12)], {"trials": 9})
    return skills


@pytest.mark.parametrize("blame", [{0}, {23}, {3, 4}, {1, 9, 17}, set(range(24))])
@pytest.mark.parametrize("expr", [cf.ONE_BY_ONE, EVENS])
def test_isolate_finds_all_that_is_needed(blame, expr) -> None:
    assert cf.isolate(24, lambda u: blame <= u, cf.program(expr)) == blame


def test_isolate_with_changes_that_hide_each_other_still_gives_a_set_without_a_spare_one() -> None:
    rng = random.Random(1)
    for _ in range(40):
        table: dict[frozenset[int], bool] = {frozenset(): False, frozenset(range(9)): True}
        got = cf.isolate(9, lambda u, t=table: t.setdefault(u, rng.random() < 0.4), cf.program(EVENS))
        assert table[got] and not any(table[got - {k}] for k in got)


@pytest.mark.parametrize("bad", [lambda s: s, lambda s: (), lambda s: (99,)])
def test_a_program_that_names_nothing_useful_is_stopped(bad) -> None:
    with pytest.raises(cf.Stuck):
        cf.isolate(8, lambda u: 3 in u, bad)


def test_repair_leaves_the_copy_with_only_the_cause_put_back(tmp_path) -> None:
    copy = Copy(lambda u: {5, 20} <= u, tmp_path)
    got = cf.repair(NAMES, copy.tools(), evens())
    assert (got.status, got.blame) == ("done", ("row 5", "row 20"))
    assert copy.read()["now"] == ["row 5", "row 20"]
    assert got.trials == len(copy.rows) <= 30 and len(got.used) == 1 and got.used[0].startswith("solution-")


def test_the_skill_needs_fewer_trials_and_without_one_the_agent_goes_one_by_one(tmp_path) -> None:
    with_skill = cf.repair(NAMES, Copy(lambda u: 19 in u, tmp_path).tools(), evens())
    without = cf.repair(NAMES, Copy(lambda u: 19 in u, tmp_path).tools())
    assert with_skill.blame == without.blame == ("row 19",)
    assert with_skill.trials < 10 and without.trials > 20 and without.used == ["one_by_one"]


def test_the_budget_holds_and_nothing_is_claimed(tmp_path) -> None:
    copy = Copy(lambda u: 19 in u, tmp_path)
    got = cf.repair(NAMES, copy.tools(), budget=12)
    assert (got.status, got.blame, len(copy.rows)) == ("ask", (), 12) and "budget" in got.reason


def test_a_skill_that_gets_stuck_is_replaced_by_the_own_way(tmp_path) -> None:
    skills = cf.Skills()
    cf.keep(skills, ("reverse", ("x",)), "nowhere", [(0, 1, 2)], {})  # names every suspect: of no use
    got = cf.repair(NAMES, Copy(lambda u: 2 in u, tmp_path).tools(), skills)
    assert (got.status, got.blame) == ("done", ("row 2",)) and got.used[-1] == "one_by_one" and len(got.used) == 2


@pytest.mark.parametrize("rule", [lambda u: True, lambda u: False])
def test_it_asks_if_there_is_nothing_to_find(rule, tmp_path) -> None:
    copy = Copy(rule, tmp_path)
    got = cf.repair(NAMES, copy.tools(), evens())
    assert got.status == "ask" and not got.used and len(copy.rows) <= 6


def test_two_answers_to_the_same_trial_stop_the_work(tmp_path) -> None:
    copy = Copy(lambda u: 3 in u, tmp_path)
    copy.rows = [{"undone": ["row 1"], "works": True}, {"undone": ["row 1"], "works": False}]
    got = cf.repair(NAMES, copy.tools(), evens())
    assert got.status == "ask" and "two different answers" in got.reason and len(copy.rows) == 2


def test_without_an_approval_nothing_is_tried_and_a_withdrawn_one_stops_the_work(tmp_path) -> None:
    copy = Copy(lambda u: 19 in u, tmp_path)
    got = cf.repair(NAMES, copy.tools(Gate(tmp_path / "empty", "sandbox")), evens())
    assert got.status == "ask" and "nobody has approved" in got.reason and not copy.rows

    tools = copy.tools()
    trial = copy.trial

    def then_revoke(undone: list[str]) -> bool:
        if len(copy.rows) == 3:
            ApprovalBook(tmp_path / "book").revoke("sandbox-try_without")
        return trial(undone)

    copy.trial = then_revoke
    made = cf.tool(copy.trial, copy.read)
    got = cf.repair(NAMES, ToolRunner(made, gate=tools.gate, sleep=lambda s: None), evens())
    assert got.status == "ask" and "revoked" in got.reason and len(copy.rows) == 4


@pytest.mark.parametrize("stop", range(1, 12))
def test_after_a_stop_at_any_trial_nothing_is_tried_twice(stop, tmp_path) -> None:
    class Killed(BaseException):
        pass

    whole = Copy(lambda u: {5, 20} <= u, tmp_path)
    cf.repair(NAMES, whole.tools(), evens())
    copy = Copy(whole.rule, tmp_path)
    trial = copy.trial

    def killed(undone: list[str]) -> bool:
        trial(undone)
        if len(copy.rows) == stop:
            raise Killed
        return copy.rows[-1]["works"]

    made = cf.tool(killed, copy.read)
    with pytest.raises(Killed), Journal(tmp_path / f"j{stop}") as journal:
        cf.repair(NAMES, ToolRunner(made, gate=copy.tools().gate, journal=journal, sleep=lambda s: None), evens())
    with Journal(tmp_path / f"j{stop}") as journal:
        got = cf.repair(NAMES, copy.tools(journal=journal), evens())
    assert got.status == "done" and copy.rows == whole.rows


def test_learning_keeps_a_program_only_if_it_is_better_for_real() -> None:
    rng = random.Random(0)
    solved = [(n, frozenset(rng.sample(range(n), rng.choice((1, 2))))) for n in (14, 25, 33, 40, 52, 60)]

    def measure(choose: cf.Choose) -> float:
        return sum(cf.trials_needed(s, choose) for s in solved) / len(solved)

    skills = cf.Skills()
    made = cf.learn(skills, "rows", solved, measure)
    assert made and made.evidence["trials"] < made.evidence["trials_one_by_one"] / 2
    assert cf.learn(cf.Skills(), "rows", solved, lambda choose: 7.0) is None


def test_every_program_that_is_offered_names_some_suspects_but_not_all() -> None:
    offered = cf.programs(5)
    assert EVENS in offered and cf.ONE_BY_ONE in offered
    for e in offered:
        for n in (2, 3, 8, 64):
            assert 0 < len(set(cf.program(e)(tuple(range(n))))) < n


def test_a_saved_procedure_comes_back_and_a_changed_one_is_refused(tmp_path) -> None:
    path = tmp_path / "skills.jsonl"
    skills = evens()
    cf.save(skills, path)
    again, refused = cf.load(path)
    assert not refused and again.procedures == skills.procedures and again.program(again.procedures[0]) == EVENS

    claim = json.dumps({**json.loads(json.dumps({"skill": skills.procedures[0].skill, "learned_in": "rows"})), "before": ["nothing"]})
    gm.record_memory(kind="skill", topic_key=f"{cf.TOPIC}other", claim=claim, confidence=1.0, provenance=f"cause-finding:sha256:{cf._digest(claim)}", memory_path=path)
    gm.record_memory(kind="skill", topic_key=f"{cf.TOPIC}forged", claim=claim, confidence=1.0, provenance="cause-finding:sha256:0", memory_path=path)
    again, refused = cf.load(path)
    assert len(again.procedures) == 1 and sorted(refused) == [f"{cf.TOPIC}forged", f"{cf.TOPIC}other"]


def test_changes_need_different_names_and_there_must_not_be_too_many(tmp_path) -> None:
    for names in (["a", "a"], ["a"], [str(i) for i in range(65)]):
        assert cf.repair(names, Copy(lambda u: True, tmp_path).tools()).status == "ask"
