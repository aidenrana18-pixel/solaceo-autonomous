import json
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from solaceo_autonomous import helped_lab, helped_sheets, repair_bench, second_look
from solaceo_autonomous.model_help import TEXT, Helper, NoHelp, form
from solaceo_autonomous.permissions import ApprovalBook, sandbox_gate
from solaceo_autonomous.tool_reliability import Tool

SHAPE = form(word=TEXT)
FINE = {"text": json.dumps({"complete_job_shows": "", "sentences": [], "wrong_or_missing": "", "everything_met": True})}  # the second look has nothing against it


def bad(why: str) -> dict[str, str]:
    return {"text": json.dumps({"complete_job_shows": "", "sentences": [], "wrong_or_missing": why, "everything_met": False})}


def test_a_wrong_form_is_asked_once_more_and_then_given_up() -> None:
    said = iter([{"text": "{"}, {"text": '{"word": "yes"}'}, {"text": '{"other": 1}'}, {"error": "503"}])
    helper = Helper(lambda *a: next(said))
    assert helper.ask("language", "one", SHAPE, 10) == {"word": "yes"}
    with pytest.raises(NoHelp, match="503"):
        helper.ask("language", "two", SHAPE, 10)


def test_kept_answers_are_not_asked_again() -> None:
    first = Helper(lambda *a: {"text": '{"word": "yes"}'})
    first.ask("language", "one", SHAPE, 10)

    def away(*a: Any) -> dict[str, str]:
        return {"error": "away"}

    later = Helper(away, first.saved)
    assert later.ask("language", "one", SHAPE, 10) == {"word": "yes"}
    with pytest.raises(NoHelp):
        later.ask("language", "another", SHAPE, 10)


def test_formulas_move_like_in_a_spreadsheet() -> None:
    assert helped_sheets.moved('=SUM($A2:B$3)&"A1"&Sheet2!C4', "C2", "D4") == '=SUM($A4:C$3)&"A1"&Sheet2!D6'
    assert helped_sheets.moved("=LOG10(A1)+'My A1'!B1", "B1", "B2") == "=LOG10(A2)+'My A1'!B2"
    assert helped_sheets.filled([{"range": "C2:C3", "content": "=A2*2"}, {"range": "D1", "content": "4.5"}]) == {"C2": "=A2*2", "C3": "=A3*2", "D1": 4.5}


def test_only_the_request_says_which_cells_may_change() -> None:
    assert helped_sheets.allowed("Do it. The answer belongs in 'Data'!B2:B3.", ["Sheet1", "Data"]) == {"Data": ["B2", "B3"]}
    assert helped_sheets.allowed("Do it. The answer belongs in 'Nowhere'!B2.", ["Sheet1"]) == {}
    assert helped_sheets.allowed("Change B2.", ["Sheet1"]) == {}


class Book:
    """A1:A3 hold numbers. The only formulas this workbook understands are =A<row>*<n>."""

    def __init__(self) -> None:
        self.cells: dict[str, Any] = {"A1": 1, "A2": 2, "A3": 3, "B3": "=A3*9"}
        self.writes: list[dict[str, Any]] = []
        self.reads = 0

    @property
    def rows(self) -> int:
        return max(3, *(int(c[1:]) for c in self.cells))

    def value(self, cell: str) -> Any:
        v = self.cells.get(cell)
        if isinstance(v, str) and v.startswith("="):
            m = re.fullmatch(r"=(A\d)\*(\d+)", v)
            return self.cells[m[1]] * int(m[2]) if m else "#NAME?"
        return v

    def __call__(self, tool: str, **a: Any) -> Any:
        if tool == "sheets":
            return [{"name": "S", "size": f"A1:B{self.rows}"}]
        if tool == "read":
            self.reads += 1
            get = self.cells.get if a["formulas"] else self.value
            return [[get(f"{c}{r}") for c in "AB"] for r in range(1, self.rows + 1)]
        self.writes.append(a["cells"])
        self.cells.update(a["cells"])
        return "saved"


def answers(formula: str, *programs: str) -> Helper:
    left = list(programs)

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        if "open_question" in schema["properties"]:
            return {"text": json.dumps({"request_in_plain_words": "double it", "open_question": ""})}
        if "fills" in schema["properties"]:
            return {"text": json.dumps({"plan": "", "fills": [{"range": "B1:B3", "content": formula}]})}
        return {"text": json.dumps({"plan": "", "program": left.pop(0) if left else "x"})}
    return Helper(door)


GOOD = "def solve(sheets):\n    return {f'B{r}': sheets['S'][f'A{r}'] * 2 for r in (1, 2, 3)}"
WRONG = "def solve(sheets):\n    return {f'B{r}': 7 for r in (1, 2, 3)}"
OUTSIDE = "def solve(sheets):\n    return {'A1': 0}"
REQUEST = "Double column A. The answer belongs in S!B1:B3."


def test_only_write_in_makes_the_place_smaller_and_never_larger() -> None:
    ask = "Average it. Only write formulas in {}. The answer belongs in 'S'!B1:C3."
    assert helped_sheets.allowed(ask.format("B1:B2"), ["S"]) == {"S": ["B1", "B2"]}
    assert len(helped_sheets.allowed(ask.format("B1:D2"), ["S"])["S"]) == 6
    assert len(helped_sheets.allowed("I only see one row in B1. The answer belongs in 'S'!B1:C3.", ["S"])["S"]) == 6


@pytest.mark.parametrize(("typed", "programs", "done"), [
    ([2, 4, 6], (GOOD, GOOD), True),  # worked out without seeing them
    ([2, 4, 7], (GOOD, GOOD), False),  # one example is not what the programs give
    ([2, 4, None], (GOOD, GOOD), False),  # too few to say anything
    ([2, 4, 6], ("def solve(sheets):\n    return {'B1': 2, 'B2': 4, 'B3': 6, 'B4': 8}",) * 2, False),  # repeats what it was shown
    ([2, 4, 6], ("def solve(sheets):\n    s = sheets['S']\n    return {**{f'B{r}': s[f'B{r}'] for r in (1, 2, 3)}, 'B4': s['A4'] * 2}",) * 2, False)])  # copies them
def test_two_programs_count_if_they_work_out_the_examples_that_the_person_typed(typed: list[Any], programs: tuple[str, str], done: bool, tmp_path: Path) -> None:
    book = Book()
    book.cells = {"A1": 1, "A2": 2, "A3": 3, "A4": 4} | {f"B{n + 1}": v for n, v in enumerate(typed) if v is not None}
    before = dict(book.cells)
    programs = tuple(p.replace("(1, 2, 3)}\n", "(1, 2, 3)}").replace("for r in (1, 2, 3)}", "for r in range(1, 5)}") if p is GOOD else p for p in programs)
    end = helped_sheets.carry_out(REQUEST.replace("B1:B3", "B1:B4"), book, answers("=A1*3", *programs), tmp_path)
    assert (end["status"] == "done") is done, end
    assert book.cells.get("B4") == (8 if done else before.get("B4"))


def test_two_ways_that_agree_are_done(tmp_path: Path) -> None:
    book = Book()
    end = helped_sheets.carry_out(REQUEST, book, answers("=A1*2", GOOD), tmp_path)
    assert end["status"] == "done"
    assert [book.value(f"B{r}") for r in (1, 2, 3)] == [2, 4, 6]
    assert book.reads == 8  # the whole book at the start, after each write and once for its formulas, however many cells are asked for


def test_two_programs_that_agree_with_each_other_but_with_no_formula_are_not_enough(tmp_path: Path) -> None:
    """They are the same way twice. In real runs half of such answers were wrong."""
    book = Book()
    before = dict(book.cells)
    assert helped_sheets.carry_out(REQUEST, book, answers("=A1*3", GOOD, GOOD), tmp_path)["status"] == "ask"
    assert [book.cells.get(f"B{r}") for r in (1, 2, 3)] == [before.get(f"B{r}") for r in (1, 2, 3)]


@pytest.mark.parametrize("helper", [answers("=A1*2", WRONG, WRONG.replace("7", "8")), answers("=BAD(A1)", GOOD, WRONG), answers("=BAD(A1)", OUTSIDE)])
def test_without_agreement_it_asks_and_puts_everything_back(helper: Helper, tmp_path: Path) -> None:
    book = Book()
    before = dict(book.cells)
    end = helped_sheets.carry_out(REQUEST, book, helper, tmp_path)
    assert end["status"] == "ask"
    assert {k: v for k, v in book.cells.items() if v is not None} == before


def test_an_outage_halfway_puts_an_array_formula_back(tmp_path: Path) -> None:
    book = Book()
    book.cells["B1"] = "{=SUM(A1:A3*2)}"
    before, helper = dict(book.cells), answers("=A1*2", GOOD)

    def away(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        return {"error": "503"} if "program" in schema["properties"] else helper._door(kind, prompt, schema, tokens)
    with pytest.raises(NoHelp):
        helped_sheets.carry_out(REQUEST, book, Helper(away), tmp_path)
    assert book.writes and {k: v for k, v in book.cells.items() if v is not None} == before


def test_a_cell_that_could_not_be_put_back_is_never_overwritten(tmp_path: Path) -> None:
    book = Book()
    read = book.__call__

    def tools(tool: str, **a: Any) -> Any:  # shows the name of a thing instead of the formula in B3
        table = read(tool, **a)
        if tool == "read" and a["formulas"]:
            table[2][1] = "<ArrayFormula object at 0x7f>"
        return table
    end = helped_sheets.carry_out(REQUEST, tools, answers("=A1*2", GOOD), tmp_path)
    assert end["status"] == "ask" and "B3" in end["reason"] and not book.writes


def test_an_outage_halfway_puts_everything_back(tmp_path: Path) -> None:
    book, before = Book(), dict(Book().cells)
    inner = answers("=A1*2", GOOD)
    asked: list[int] = []

    def door(*a: Any) -> Any:
        asked.append(1)
        return inner._door(*a) if len(asked) < 3 else {"error": "503"}

    with pytest.raises(NoHelp):
        helped_sheets.carry_out(REQUEST, book, Helper(door), tmp_path)
    assert {k: v for k, v in book.cells.items() if v is not None} == before


class House:
    """A hall and a kitchen with a cup. Focusing works on anything."""

    def __init__(self) -> None:
        self.room, self.done = "hall", list[str]()

    def __call__(self, tool: str, action: str = "") -> Any:
        if tool == "look":
            other = {"hall": "kitchen", "kitchen": "hall"}[self.room]
            return f"This room is called the {self.room}. You see:\n\ta red cup\nYou also see:\n\tA door to the {other} (that is closed)"
        if tool == "inventory":
            return "In your inventory, you see:"
        if tool in ("actions", "objects"):
            return ["focus on OBJ"]
        self.done.append(action)
        if action == "pet kitten":  # it has grown up
            return "No known action matches that input."
        if action.startswith("go to "):
            self.room = action[6:]
        return {"focus": f"You focus on the {action[9:]}."}.get(action.split()[0], "The door is now open." if "open" in action else "You move.")


def lab(steps: list[dict[str, Any]], thing: str = "red cup", request: str = "Focus on the red cup.", look: Any = ()) -> tuple[House, dict[str, Any]]:
    house, left, looks = House(), list(steps), list(look)

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        keys = schema["properties"]
        if "everything_met" in keys:
            return looks.pop(0) if looks else FINE
        if "explained" in keys:
            return {"text": json.dumps({"explained": ["the cup in the kitchen"]})}
        if "thing" in keys:
            return {"text": json.dumps({"thought": "", "thing": thing, "known_well_enough": True})}
        return {"text": json.dumps({"thought": "", "actions": [], "finished": True, "evidence": [], **(left.pop(0) if left else {})})}

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        return house, helped_lab.carry_out(request, house, Helper(door), lambda tools: sandbox_gate(Path(tmp) / "a.jsonl", tools))


PROOF = {"evidence": [{"demand": 0, "quote": "You focus on the red cup"}]}


def test_the_lab_is_explored_and_done_needs_the_labs_own_words() -> None:
    house, end = lab([{"actions": ["go to the kitchen", "focus on red cup"], "finished": False}, PROOF])
    assert end["status"] == "done"
    assert "go to kitchen" in house.done


def test_a_thing_that_is_no_longer_there_is_looked_for_again_and_not_asked_for_for_ever() -> None:
    again = {"actions": ["pet kitten"], "finished": False}
    house, end = lab([again, {**again, "actions": ["pet kitten", "wait"]}] * 3)
    assert end["status"] == "ask"
    assert house.done.count("pet kitten") == 2
    house, same = lab([again] * 6)
    assert "keep coming back" in same["reason"]
    assert house.done.count("pet kitten") == 1
    assert "The room as it is now" in " ".join(end["trace"])


def test_the_second_opinion_knows_what_was_focused_on_a_moment_ago(tmp_path: Path) -> None:
    house, seen = House(), list[str]()

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        keys = schema["properties"]
        if "explained" in keys:
            return {"text": json.dumps({"explained": ["the oldest", "the youngest"]})}
        if "thing" in keys:
            seen.append(prompt)
            return {"text": json.dumps({"thought": "", "thing": "young cup" if "in this order: old cup" in prompt else "old cup", "known_well_enough": True})}
        return {"text": json.dumps({"thought": "", "actions": ["focus on old cup", "focus on young cup", "finished"], "finished": False, "evidence": []})}

    request = "Focus on the cup that is the oldest. Focus on the cup that is the youngest."
    helped_lab.carry_out(request, house, Helper(door), lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert [d for d in house.done if d.startswith("focus")][:2] == ["focus on old cup", "focus on young cup"]
    assert "finished" not in house.done
    assert len(seen) > 1


def test_what_stands_in_brackets_is_not_part_of_a_name() -> None:
    house, _ = lab([{"actions": ["pick up tin cup (in the kitchen)"], "finished": False}])
    assert "pick up tin cup" in house.done


def test_claims_without_evidence_are_not_done() -> None:
    assert lab([PROOF])[1]["status"] == "ask"  # quoted, but it never happened
    assert lab([{"actions": ["focus on red cup"], "finished": True}])[1]["status"] == "done"  # it happened, and Solaceo finds the words that show it
    assert lab([{"actions": ["focus on red cup"], "finished": True}], request="Focus on the red cup. Move the red cup to the kitchen.")[1]["status"] == "ask"


def test_true_words_about_something_else_are_no_evidence() -> None:
    record = [("open door to hall", "The door is now open.", "kitchen"), ("focus on red cup", "You focus on the red cup.", "kitchen"),
              ("move red cup to blue box", "You move the red cup to the blue box.", "hall")]
    demands, names = helped_lab.parts("Your task is to find a cup. First, focus on the cup. Then, move it to the blue box in the hall. "
                                      "Boxes are in the hall. The cup can be found in the kitchen."), ["blue box", "hall"]
    assert demands == ["find a cup.", "focus on the cup.", "move it to the blue box in the hall."]

    def left(*quotes: str) -> int:
        return len(helped_lab._unshown(demands, [{"demand": i, "quote": q} for i, q in enumerate(quotes)], record, names))

    assert left("The door is now open", "You focus on the red cup", "You move the red cup to the blue box") == 0
    assert left("The door is now open", "The door is now open", "The door is now open") == 2
    assert left("The door is now open", "You focus on the red cup", "You focus on the red cup") == 1


def test_of_several_cases_one_is_carried_out_and_the_others_are_ruled_out() -> None:
    demands = helped_lab.parts("Measure the heat of the tin, which is located around the kitchen. If the tin is above 50 degrees, focus on the red box. "
                               "If the tin is below 50 degrees, focus on the blue box.")
    record = [("use thermometer on tin", "The tin measures 20 degrees.", "hall"), ("focus on blue box", "You focus on the blue box.", "hall")]
    heat, blue = "The tin measures 20 degrees", "You focus on the blue box"

    def left(*quotes: tuple[int, str]) -> int:
        return len(helped_lab._unshown(demands, [{"demand": i, "quote": q} for i, q in quotes], record, ["tin", "red box", "blue box", "kitchen"]))

    assert left((0, heat), (1, heat), (2, blue)) == 0
    assert left((0, heat), (2, blue)) == 1  # nothing was said about the other case
    assert left((0, heat), (1, heat), (2, heat)) == 2  # no case was carried out
    assert left((0, heat), (1, blue)) == 2  # the wrong box


def test_a_number_of_things_needs_as_many_answers() -> None:
    record = [(f"focus on {s}", f"You focus on the {s}.", "hall") for s in ("wolf pup", "young wolf", "adult wolf")]
    evidence = [{"demand": 0, "quote": told} for _, told, _ in record]
    assert helped_lab._unshown(["focus on the 3 life stages of the wolf."], evidence[:2], record, []) != []
    assert helped_lab._unshown(["focus on the 3 life stages of the wolf."], evidence, record, []) == []


def test_a_final_step_that_the_request_does_not_name_needs_a_second_opinion() -> None:
    house, end = lab([{"actions": ["focus on red cup"], "finished": False}, PROOF], thing="blue plate", request="Focus on the thing to drink from.")
    assert end["status"] == "ask"
    assert not any(a.startswith("focus") for a in house.done)


def test_replay_goes_away_in_the_middle(tmp_path):
    sys.path.insert(0, str(Path(__file__).parents[1] / "evaluation/model_help"))
    import models
    record = tmp_path / "hybrid.jsonl"
    record.write_text(json.dumps({"asked": [{"prompt": "a", "text": "1"}, {"prompt": "b", "text": "2"}, {"prompt": "c", "error": "x"}]}) + "\n")
    faulty = models.Faulty(models.Replay(record), "away-after-1")
    assert faulty.ask("a", {}, 1, 1)["text"] == "1" and "error" in faulty.ask("b", {}, 1, 1)
    assert "error" in models.Replay(record).ask("c", {}, 1, 1)


def test_the_cap_holds_over_several_runs_and_stops_the_run(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).parents[1] / "evaluation/model_help"))
    import models
    from solaceo_autonomous import planner_provider
    sent = []

    class Answer:
        status = 200

        def __enter__(self): return self
        def __exit__(self, *_): return None
        def read(self, _): return json.dumps({"usage": {"input_tokens": 50_000, "output_tokens": 0}, "content": [{"type": "text", "text": "{}"}]}).encode()

    def reply(request, timeout):
        sent.append(request)
        if len(sent) == 1:
            raise planner_provider.urllib.error.HTTPError("", 529, "", None, None)
        return Answer()

    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", reply)
    monkeypatch.setattr(models.time, "sleep", lambda _: None)
    first = models.Claude("k" * 30, 0.02, tmp_path / "spent.txt")
    assert first.ask("a", form(), 1000, 100) == {"text": "{}", "in": 50_000, "out": 0, "usd": 0.005}
    assert len(sent) == 2
    again = models.Claude("k" * 30, 0.02, tmp_path / "spent.txt")
    again.ask("a", form(), 1000, 100)
    with pytest.raises(SystemExit, match="run limit"):
        for _ in range(5):
            again.ask("a", form(), 1000, 100)
    assert float(again.provider.spent_usd) <= 0.02


def test_what_comes_again_is_read_from_the_cache_and_counted_at_its_own_price(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).parents[1] / "evaluation/model_help"))
    import models
    from solaceo_autonomous import planner_provider
    sent, usage = [], {"input_tokens": 1000, "output_tokens": 100, "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 10_000}

    class Answer:
        status = 200

        def __enter__(self): return self
        def __exit__(self, *_): return None
        def read(self, _): return json.dumps({"usage": usage, "content": [{"type": "text", "text": "{}"}]}).encode()

    def reply(request, timeout):
        sent.append(json.loads(request.data)["messages"][0]["content"])
        return Answer()

    monkeypatch.setattr(planner_provider.urllib.request, "urlopen", reply)
    model = models.Claude("k" * 30, 0.4, tmp_path / "spent.txt")
    begin, turn = "The lab. " * 400, "\nYou are in the hall. What next?"
    prompts = [begin + turn, begin + "news " * 200 + turn, "A bug. " * 500 + "one", "A bug. " * 500 + "two", "short"]
    got = [model.ask(p, form(), 1000, 100) for p in prompts]
    assert got[0]["usd"] == pytest.approx((1000 + 2000 * 1.25 + 10_000 * 0.1) * 0.1e-6 + 100 * 0.5e-6)
    assert got[0]["in"] == 13_000
    assert ["".join(b["text"] for b in c) if isinstance(c, list) else c for c in sent] == prompts  # the model reads the very same words
    assert [b["text"] for b in sent[0]] == [begin, turn]
    assert [b["text"] for b in sent[1]] == [begin, "news " * 200, turn]  # begins with the piece that was kept
    assert [["cache_control" in b for b in c] for c in sent[:2]] == [[True, False], [False, True, False]]
    assert isinstance(sent[2], str)  # not known yet to come again
    assert len(sent[3]) == 2
    assert isinstance(sent[4], str)
    usage["cache_read_input_tokens"] = 100_000  # what is kept counts toward the dearer class of long prompts
    assert model.ask("x", form(), 1000, 100)["usd"] == pytest.approx((1000 + 2000 * 1.25 + 10_000) * 0.5e-6 + 100 * 2.5e-6)


def test_the_request_itself_decides_which_named_thing_is_next() -> None:
    demands = helped_lab.parts("Measure the heat of the tin. First, focus on the thermometer. Next, focus on the tin. If it is hot, focus on the red box.")
    assert helped_lab.named_next(demands, []) == "thermometer" == helped_lab._words("the thermometer in inventory")
    assert helped_lab.named_next(demands, ["thermometer"]) == "tin"
    assert helped_lab.named_next(demands, ["thermometer", "tin"]) == ""  # behind an "if": a second question decides


def test_a_thing_named_in_the_request_needs_no_second_opinion() -> None:
    _, end = lab([{"actions": ["go to the kitchen", "focus on red cup"], "finished": False}, PROOF], thing="blue plate")
    assert end["status"] == "done"


def test_a_quote_that_fits_several_answers_leaves_the_only_one_to_another() -> None:
    record = [("look in pot no 8", "a pot no 8 (containing a tree)", "hall"), ("move pot no 8 to box", "You move the pot no 8 to the box.", "hall")]

    def left(*quotes: str) -> int:
        return len(helped_lab._unshown(["find a tree.", "move it to the box."], [{"demand": i, "quote": q} for i, q in enumerate(quotes)], record, ["box"]))

    assert left("pot no 8", "You move the pot no 8 to the box") == 0
    assert left("You move the pot no 8", "You move the pot no 8 to the box") == 1  # one answer can't stand for two demands


def test_nothing_is_changed_before_a_first_focus() -> None:
    steps = [{"actions": ["wait"], "finished": False}, {"actions": ["go to the kitchen", "focus on red cup", "wait"], "finished": False}, PROOF]
    house, end = lab(steps, request="First, focus on the red cup.")
    assert end["status"] == "done"
    assert house.done.count("wait") == 1
    assert house.done.index("focus on red cup") < house.done.index("wait")


class Unclear(House):
    """Asks which cup is meant and takes the next words for the answer, as the real lab does."""

    asking = ""

    def __call__(self, tool: str, action: str = "") -> Any:
        if tool == "do" and self.asking:
            asked, self.asking = self.asking, ""
            self.done.append(action)
            return "You focus on the wrong cup." if action.isdigit() and "focus" in asked else "You move the cup." if action.isdigit() else "Unknown action."
        if tool == "do" and action in ("focus on red cup", "pick up red cup"):
            self.asking = action
            return "Ambiguous request: Please enter the number for the action you intended (or blank to cancel):\n0: one\n1: other"
        return super().__call__(tool, action)


def test_an_unclear_focus_is_never_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys.modules[__name__], "House", Unclear)
    house, _ = lab([{"actions": ["focus on red cup"], "finished": False}])
    assert not any(a.isdigit() for a in house.done)
    house, _ = lab([{"actions": ["pick up red cup"], "finished": False}, {"actions": ["1", "wait"], "finished": False}])
    assert house.done[-2:] == ["1", "wait"]  # the model answers, and nothing else is sent in between


def test_a_whole_short_answer_counts_and_a_find_is_shown_by_its_focus() -> None:
    record = [("look at axe", "an axe", "yard"), ("focus on axe", "You focus on the axe.", "yard"), ("move axe to box", "You move the axe to the box.", "hall")]

    def left(demands: list[str], *quotes: tuple[int, str]) -> int:
        return len(helped_lab._unshown(demands, [{"demand": i, "quote": q} for i, q in quotes], record, []))

    three = ["find a thing.", "focus on the thing.", "move it to the box."]
    assert left(three, (0, "an axe"), (1, "You focus on the axe"), (2, "You move the axe to the box")) == 0
    assert left(three, (0, "an ax"), (1, "You focus on the axe")) == 1  # the move is not shown
    assert left(["find the oldest animal.", "Focus on the oldest animal."], (0, "You focus on the axe"), (1, "You focus on the axe")) == 0
    assert left(["find the oldest animal.", "Focus on the oldest animal."], (0, "an axe")) == 1
    assert left(["determine if the axe conducts.", "focus on the axe."], (0, "You focus on the axe"), (1, "You focus on the axe")) == 2  # a measurement is still needed, and the axe was in no circuit


def test_an_unusable_answer_is_asked_for_again_in_other_words_and_an_outage_in_the_same() -> None:
    for first, other in (({"error": "the answer went in circles", "unusable": True}, True), ({"text": "{"}, True), ({"error": "503"}, False)):
        heard: list[str] = []

        def door(kind: str, prompt: str, schema: Any, most: int, first: Any = first, heard: list[str] = heard) -> dict[str, Any]:
            heard.append(prompt)
            return dict(first) if len(heard) == 1 else {"text": '{"a": "x"}'}

        helper = Helper(door)
        assert helper.ask("reasoning", "What?", form(a=TEXT), 9) == {"a": "x"} == helper.ask("reasoning", "What?", form(a=TEXT), 9)
        assert len(heard) == 2 and heard[0] == "What?" and (heard[1] != "What?") is other


def test_a_sheet_longer_than_one_read_is_read_to_its_end() -> None:
    reads = []

    def call(tool: str, **a: Any) -> Any:
        if tool == "sheets":
            return [{"name": "S", "size": "A1:AO1288"}]
        reads.append(a["range"])
        first, last = (int(n) for n in re.findall(r"\d+", a["range"]))
        assert (last - first + 1) * 41 <= 20_000  # more than that is refused
        return [[r, *[None] * 40] for r in range(first, last + 1)]

    values = helped_sheets.read_all(call)["S"]["values"]
    assert values == {f"A{r}": r for r in range(1, 1289)}
    assert reads[::2] == ["A1:AO487", "A488:AO974", "A975:AO1288"]


def test_a_workbook_too_large_to_read_in_full_leads_to_a_question(tmp_path: Path) -> None:
    end = helped_sheets.carry_out(REQUEST, lambda tool, **a: [{"name": "S", "size": "A1:Z900000"}], answers("=A1*2", GOOD), tmp_path)
    assert end["status"] == "ask" and "900000 rows" in end["reason"]


@pytest.mark.parametrize(("words", "place", "done"), [
    ("Delete all rows above the total.", "S!B2:B3", False),  # they start at row 1, which may not be changed
    ("Remove the empty rows.", "S!B1:B3", False),  # column A would have to move too
    ("Remove the empty rows.", "S!A1:B3", True),  # everything that moves may be changed
    ("Remove the empty columns.", "S!B1:B3", True),
    ("Insert a new column.", "S!A1:A3", False)])
def test_moving_rows_or_columns_needs_all_that_moves_to_be_changeable(words: str, place: str, done: bool, tmp_path: Path) -> None:
    book = Book()
    end = helped_sheets.carry_out(f"{words} The answer belongs in {place}.", book, answers("=A1*2", GOOD), tmp_path)
    assert (end["status"] == "done") is done, end
    assert done or not book.writes


@pytest.mark.parametrize("words", ["Insert the share in column B.", "Remove duplicates from column A.", "Double it for each row."])
def test_words_about_what_goes_into_a_column_do_not_count_as_moving_it(words: str, tmp_path: Path) -> None:
    assert helped_sheets.carry_out(f"{words} The answer belongs in S!B1:B3.", Book(), answers("=A1*2", GOOD), tmp_path)["status"] == "done"


def test_a_series_without_a_number_is_never_shown_to_be_complete() -> None:
    record = [("focus on banana tree", "You focus on the banana tree.", "outside")]
    said = [{"demand": 0, "quote": "You focus on the banana tree."}]
    assert helped_lab._unshown(["focus on the life stages of the banana plant, starting from earliest to latest."], said, record, [])
    assert not helped_lab._unshown(["focus on the banana tree."], said, record, [])


def test_a_final_full_stop_does_not_make_a_quote_untrue() -> None:
    record = [("look in red box", "Inside the red box is: \n\tnothing", "hall")]
    assert not helped_lab._unshown(["look in the red box."], [{"demand": 0, "quote": "Inside the red box is: nothing."}], record, ["red box"])


def test_a_restart_finds_the_approvals_as_they_were(tmp_path: Path) -> None:
    house = Tool("do", dict, "Do it.", {"properties": {}})
    path = tmp_path / "a.jsonl"
    assert not sandbox_gate(path, [house]).why_not("do", {})
    assert not sandbox_gate(path, [house]).why_not("do", {})
    ApprovalBook(path).revoke("sandbox-do")
    assert sandbox_gate(path, [house]).why_not("do", {})  # what was taken back stays so


@pytest.mark.parametrize(("request_", "focused"), [("Focus on the thing that lives.", False), ("Focus on the flower pot.", True)])
def test_what_only_holds_the_thing_is_not_focused_on(request_: str, focused: bool, tmp_path: Path) -> None:
    class Greenhouse(House):
        def __call__(self, tool: str, action: str = "") -> Any:
            return str(super().__call__(tool, action)).replace("a red cup", "a flower pot (containing a cherry tree, soil)") if tool == "look" else super().__call__(tool, action)

    house = Greenhouse()

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        if "everything_met" in schema["properties"]:
            return FINE
        said = {"explained": ["it"]} if "explained" in schema["properties"] else {"thought": "", "thing": "flower pot", "known_well_enough": True} if "thing" in schema["properties"] else \
            {"thought": "", "actions": ["focus on flower pot"], "finished": False, "evidence": []}
        return {"text": json.dumps(said)}
    helped_lab.carry_out(request_, house, Helper(door), lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert ("focus on flower pot" in house.done) is focused


def test_a_second_look_can_only_take_a_done_away() -> None:
    begin = {"actions": ["go to the kitchen", "focus on red cup"], "finished": False}
    more = {"actions": ["pet dog"], "finished": False}
    assert lab([begin, PROOF, more, PROOF], look=[bad("a cup is missing")])[1]["status"] == "done"  # something was done about it, and it is looked at again
    assert lab([begin, PROOF, PROOF], look=[bad("a cup is missing")])[1]["status"] == "ask"  # nothing was done about it
    assert lab([begin, PROOF, PROOF], look=[bad("a cup is missing")] * 2)[1]["status"] == "ask"
    assert lab([{"actions": ["go to the kitchen"], "finished": False}, {"evidence": []}, {"evidence": []}])[1]["status"] == "ask"  # its yes is no evidence


def test_a_yes_with_an_unmet_sentence_is_a_no() -> None:
    said = {"complete_job_shows": "", "sentences": [{"sentence": "all three", "shown_by": "", "met": False}], "wrong_or_missing": "", "everything_met": True}
    assert second_look.objection(Helper(lambda *a: {"text": json.dumps(said)}), "x", "y", "z") == "all three"


@pytest.mark.parametrize(("got", "empty"), [({"A1": ""}, True), ({"A1": 0}, True), ({"A1": 0, "A2": None, "A3": 0.0}, True), ({"A1": "no", "A2": "no", "A3": "no"}, True), ({"A1": 7}, False),
                                            ({"A1": 1, "A2": 0, "A3": 0}, False)])
def test_two_ways_that_find_nothing_do_not_agree_on_anything(got: dict[str, Any], empty: bool) -> None:
    assert bool(helped_sheets.empty_answer(got)) is empty


def test_a_change_of_state_has_to_be_seen() -> None:
    boil = ["boil water.", "focus on the substance.", "take actions that will cause it to change its state of matter."]
    begin = [("focus on water", "You focus on the water.", "kitchen"), ("look in pot", "Inside the pot is: a substance called water", "kitchen")]
    said = [{"demand": 0, "quote": "Inside the pot is: a substance called water"}, {"demand": 1, "quote": "You focus on the water."}, {"demand": 2, "quote": "the stove is now activated"}]
    begin.append(("activate stove", "The stove is now activated.", "kitchen"))
    assert len(helped_lab._unshown(boil, said, begin, ["water"])) == 2
    end = [*begin, ("examine pot", "a pot (containing a substance called steam)", "kitchen")]
    assert not helped_lab._unshown(boil, [*said[1:], {"demand": 0, "quote": "a substance called steam"}], end, ["water"])
    juice = [("look in cup", "orange juice", "x"), ("look in cup", "solid orange juice", "x")]
    assert helped_lab.unchanged(["melt orange juice."], juice)
    assert not helped_lab.unchanged(["melt orange juice."], [*juice, ("look in cup", "orange juice", "x")])
    assert not helped_lab.unchanged(["boil orange juice."], [juice[0], ("use thermometer on gaseous orange juice", "it measures 126 degrees", "x")])


@pytest.mark.parametrize(("demands", "told", "shown"), [
    (["use chemistry to create the substance 'salt water'.", "When you are done, focus on the salt water."], "salt water", True),
    (["use chemistry to create the substance 'salt water'.", "When you are done, focus on the salt water."], "sink", False),
    (["boil tin.", "focus on the substance."], "stove", False),
    (["grow a pea plant from seed.", "focus on a seed."], "pea seed", True),
    (["grow a pea plant from seed.", "focus on a seed."], "axe", False)])
def test_a_focus_has_to_bear_the_name_that_the_request_gives(demands: list[str], told: str, shown: bool) -> None:
    record = [(f"focus on {told}", f"You focus on the {told}.", "kitchen")]
    missing = helped_lab._unshown(demands, [{"demand": 1, "quote": record[0][1]}], record, ["pea seed", "axe", "sink", "stove"])
    assert any(demands[1] in m for m in missing) is not shown


class Cups:
    """A room with three wood cups that the lab tells apart only by asking, and a pot that boils after three waits."""

    def __init__(self, holds: list[str]) -> None:
        self.holds, self.carried, self.asked, self.waited, self.done = holds, set[int](), "", 0, list[str]()

    def __call__(self, tool: str, action: str = "") -> Any:
        if tool in ("look", "inventory"):
            mine = tool == "inventory"
            return ("Your inventory:" if mine else "This room is called the studio. You see:\n\ta pot of " + ("steam" if self.waited >= 3 else "water")) + "".join(
                f"\n\ta wood cup (containing {h})" for n, h in enumerate(self.holds) if (n in self.carried) == mine)
        if tool in ("objects", "actions"):
            return []
        if action == "wait":
            self.waited += 1
            return "You wait."
        order = sorted(range(len(self.holds)), key=lambda n: n not in self.carried)
        if self.asked:
            asked, self.asked = self.asked, ""
            if not action.isdigit():
                return "Cancelled."
            n = order[int(action)]
            if asked.startswith("look in"):
                return f"Inside the wood cup is: {self.holds[n]}"
            self.done.append(f"{asked.split()[0]} {self.holds[n]}")
            self.carried |= {n} if asked.startswith("pick") else set()
            return "You did it."
        if "containing" in action or "wood cup" not in action:
            return "No known action matches that input."
        self.asked = action
        return "Ambiguous request: Please enter the number:\n" + "\n".join(f"{k}:\t{action} (in {'inventory, in agent' if n in self.carried else 'studio'})" for k, n in enumerate(order))


def cups(tmp_path: Path, *holds: str) -> tuple[Cups, Any]:
    room = Cups(list(holds))
    return room, helped_lab._Lab(room, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))


def test_things_that_are_alike_are_not_asked_about(tmp_path: Path) -> None:
    room, l = cups(tmp_path, "nothing", "nothing", "nothing")
    assert l.act("pick up wood cup")[0] == "You did it."
    assert l.act("pick up wood cup")[0] == "You did it."
    assert len(room.carried) == 2  # not the one that is in the hands already
    assert not l.open_question
    assert [r[0] for r in l.record if r[0] != "(look)"] == ["pick up wood cup"] * 2


def test_things_of_one_name_are_told_apart_by_what_they_hold(tmp_path: Path) -> None:
    room, l = cups(tmp_path, "red paint", "blue paint", "yellow paint")
    assert l.act("pick up wood cup containing blue paint")[0] == "You did it."
    assert room.done == ["pick blue paint"]
    told, remark = l.act("pick up wood cup")
    assert "red paint" in remark
    assert "yellow paint" in remark
    assert "Ambiguous" in told
    assert room.done == ["pick blue paint"]
    assert "pour" in l.act("pour wood cup")[1] or room.done[-1] == "pour blue paint"  # what was picked up is meant


def test_waiting_ends_when_the_thing_changes(tmp_path: Path) -> None:
    room, l = cups(tmp_path, "red paint")
    assert l.wait_until("pot").startswith("after waiting 3 times: a pot of steam")
    assert room.waited == 3
    l.news()
    assert l.news() == ""
    assert "10 times" in l.wait_until("wood cup")


def test_when_the_labs_time_runs_out_what_was_done_can_still_be_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(helped_lab, "STEPS", 8)
    focus = {"actions": ["focus on red cup", *["wait"] * 9], "finished": False}
    claim = {"actions": ["wait"], "finished": True, "evidence": [{"demand": 0, "quote": "You focus on the red cup"}]}
    house, end = lab([{"actions": ["go to kitchen"], "finished": False}, focus, claim])
    assert end["status"] == "done"
    assert len(house.done) <= 8
    _, end = lab([{"actions": ["wait"] * 9, "finished": False}, *[{"actions": ["wait"], "finished": False}] * 9])
    assert end["status"] == "ask"


@pytest.mark.parametrize(("thing", "good"), [("green-blue paint", True), ("green paint", True), ("blue paint", False), ("yellow-green paint", False)])
def test_a_shorter_name_for_the_thing_that_was_to_be_made_means_that_thing(thing: str, good: bool) -> None:
    said = f"You focus on the {thing}."
    left = helped_lab._unshown(["When you are completely done, focus on the green paint.", "create green-blue paint."], [{"demand": 0, "quote": said}], [(f"focus on {thing}", said, "studio")],
                               ["green paint", "green-blue paint", "blue paint"])
    assert (not any("completely done" in x for x in left)) is good


def test_nothing_is_done_if_something_was_focused_on_that_nobody_asked_for() -> None:
    demands = ["use chemistry to create green paint.", "When you are done, focus on the green paint."]
    cup, paint = ("focus on glass cup", "You focus on the glass cup.", "studio"), ("focus on green paint", "You focus on the green paint.", "studio")
    mixed = ("mix glass cup", "Blue and yellow paint mix to produce green paint.", "studio")
    evidence = [{"demand": 0, "quote": mixed[1]}, {"demand": 1, "quote": paint[1]}]
    names = ["glass cup", "green paint", "blue paint"]
    assert helped_lab._unshown(demands, evidence, [mixed, paint], names) == []
    assert "glass cup" in helped_lab._unshown(demands, evidence, [mixed, cup, paint], names)[0]


@pytest.mark.parametrize(("request_", "things"), [
    ("Your task is to boil orange juice. First, focus on the substance.", ["orange juice"]), ("Your task is to grow a apple. To complete the task, focus on the grown apple.", []),
    ("Your task is to find a(n) living thing. First, focus on the thing.", []), ("Your task is to use chemistry to create orange paint. When you are done, focus on the orange paint.", []),
    ("Your task is to determine if metal fork is electrically conductive. First, focus on the metal fork.", ["metal fork"])])
def test_only_things_with_a_name_of_their_own_are_searched_for(request_: str, things: list[str]) -> None:
    assert helped_lab.wanted(helped_lab.parts(request_), set()) == things


def test_what_is_shut_away_is_found_and_shut_again(tmp_path: Path) -> None:
    done, opened = list[str](), [False]

    def room(tool: str, action: str = "") -> Any:
        if tool != "do":
            return "This room is called the kitchen. You see:\n\ta fridge. The fridge door is " + ("open. In the fridge is: a cup (containing orange juice)." if opened[0] else "closed.") if tool == "look" else []
        done.append(action)
        opened[0] = action.startswith("open")
        return "ok"

    l = helped_lab._Lab(room, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    l.search(["orange juice"])
    assert done == ["open fridge", "close fridge"]
    assert "orange juice" in l.inside["kitchen"]
    l.search(["orange juice"])
    assert len(done) == 2


def test_a_circuit_is_closed_the_right_way_round(tmp_path: Path) -> None:
    joined = list[tuple[str, str]]()

    def bench(tool: str, action: str = "") -> Any:
        lit = {("battery anode", "red wire terminal 1"), ("red wire terminal 2", "lamp cathode"), ("lamp anode", "blue wire terminal 1"), ("blue wire terminal 2", "battery cathode")} <= set(joined)
        if tool != "do":
            return "This room is called the workshop. You see:\n\ta lamp, which is " + ("on" if lit else "off") if tool == "look" else [] if tool == "objects" else ""
        if not action.startswith("connect "):
            return "ok"
        one, other = action[8:].split(" to ")
        if ("wire" in other) != ("terminal" in other):
            return "No known action matches that input."
        joined.append((one, other))
        return f"{one} is now connected to {other}"

    l = helped_lab._Lab(bench, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert "a lamp, which is on" in l.circuit(["battery", "red wire", "lamp", "blue wire"])
    assert helped_lab._LOOP.match("circuit battery, red wire, lamp, blue wire")
    assert not any(a.startswith("disconnect") for a, _, _ in l.record)
    l.circuit(["battery", "red wire", "lamp", "blue wire"])
    assert sum(a.startswith("disconnect") for a, _, _ in l.record) == 4


def test_a_cup_is_not_what_it_holds() -> None:
    demands = ["boil orange juice.", "focus on the substance."]
    cup, juice = ("focus on wood cup containing orange juice", "You focus on the wood cup.", "kitchen"), ("focus on orange juice", "You focus on the orange juice.", "kitchen")
    names = ["wood cup", "orange juice"]
    for record in ([cup], [cup, juice]):
        assert any("focus" in x for x in helped_lab._unshown(demands, [{"demand": 1, "quote": record[-1][1]}], record, names))
    assert not any("focus" in x for x in helped_lab._unshown(demands, [{"demand": 1, "quote": juice[1]}], [juice], names))
    house, _ = lab([{"actions": ["focus on tin cup containing red paint"], "finished": False}], request="Focus on the red paint.")
    assert [a for a in house.done if a.startswith("focus")] == ["focus on red paint"]


def test_the_same_plan_again_is_pointed_out_and_things_are_not_walked_to(tmp_path: Path) -> None:
    prompts = list[str]()
    house = House()

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        prompts.append(prompt)
        return {"text": json.dumps({"explained": []} if "explained" in schema["properties"] else {"thought": "", "actions": ["wave"], "finished": False, "evidence": []})}

    helped_lab.carry_out("Focus on the red cup.", house, Helper(door), lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert "same actions as in the last turn" not in prompts[2]
    assert "same actions as in the last turn" in prompts[3]


def test_the_same_thing_is_not_focused_on_twice() -> None:
    again = {"actions": ["focus on red cup"], "finished": False}
    house, _ = lab([{"actions": ["go to kitchen"], "finished": False}, again, again, again])
    assert house.done.count("focus on red cup") == 1


def test_a_recipe_is_read_before_anything_is_planned(tmp_path: Path) -> None:
    def room(tool: str, action: str = "") -> Any:
        if tool == "look":
            return "This room is called the kitchen. You see:\n\tA recipe titled how to make punch"
        return ("The recipe reads:\nMix juice, tea." if action == "read recipe" else "ok") if tool == "do" else []

    l = helped_lab._Lab(room, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    l.read_recipes()
    assert "The recipe reads: Mix juice, tea." in l.inside["kitchen"]


def test_what_was_to_be_made_is_named_by_the_request() -> None:
    demands = helped_lab.parts("Your task is to use chemistry to create the substance 'mixed nuts'. When you are done, focus on the mixed nuts.")
    assert helped_lab.named_next(demands, []) == "mixed nuts"
    demands = helped_lab.parts("Your task is to use chemistry to create green-blue paint. When you are part-way done, focus on the intermediate paint you created. When you are completely done, focus on the green-blue paint.")
    assert helped_lab.named_next(demands, []) == ""
    assert helped_lab.named_next(demands, ["green paint"]) == "green-blue paint"


@pytest.mark.parametrize(("said", "known"), [("put down wood cup containing tea in oven", "move wood cup containing tea to oven"), ("place the fork on the table", "move fork to table"), ("put down cup", "put down cup"),
                                             ("pour cup in jug", "pour cup in jug")])
def test_putting_is_moving(said: str, known: str) -> None:
    assert helped_lab._PUT.sub(r"move \1 to \2", said) == known


def test_a_circuit_takes_each_thing_once_by_the_labs_name_with_switches_last(tmp_path: Path) -> None:
    def bench(tool: str, action: str = "") -> Any:
        if tool != "do":
            return "This room is called the workshop. You see:\n\ta electric buzzer, which is off\n\ta red wire, a blue wire, a switch, a battery" if tool == "look" else [] if tool == "objects" else ""
        if not action.startswith("connect "):
            return "ok"
        one, other = action[8:].split(" to ")
        if ("wire" in other) != ("terminal" in other) or "buzzer" in other and "electric" not in other:
            return "No known action matches that input."
        return f"{one} is now connected to {other}"

    l = helped_lab._Lab(bench, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    told = l.circuit(["battery", "red wire", "buzzer", "red wire"])
    assert "nothing was connected" in told and "blue wire" in told and not any(a.startswith("connect") for a, _, _ in l.record)
    assert "battery, blue wire, electric buzzer, red wire, switch" in l.circuit(["battery", "switch", "red wire", "buzzer", "blue wire"])
    assert "now connected" in l.act("connect red wire terminal 2 to buzzer cathode")[0]
    assert helped_lab._APART.sub(r"disconnect \1", "disconnect red wire terminal 1 from battery anode") == "disconnect red wire"
    assert helped_lab._APART.sub(r"disconnect \1", "disconnect battery") == "disconnect battery"


def test_who_only_repeats_what_was_done_is_checked_as_finished() -> None:
    same = {"actions": ["go to the kitchen", "focus on red cup"], "finished": False}
    _, end = lab([same, {**same, **PROOF}])
    assert end["status"] == "done"
    _, end = lab([{**same, "actions": ["go to the kitchen", "open cupboard"]}, {**same, **PROOF, "actions": ["go to the kitchen", "open cupboard"]}] + [{**same, **PROOF, "actions": ["look around"]}] * 9)
    assert end["status"] == "ask"


@pytest.mark.parametrize("good", [True, False])
def test_whether_a_thing_conducts_is_tried_with_and_without_it(tmp_path: Path, good: bool) -> None:
    joined = set[str]()

    def bench(tool: str, action: str = "") -> Any:
        lit = len(joined) > 2 and (good or "fork" not in " ".join(joined))
        if tool != "do":
            return f"This room is called the workshop. You see:\n\ta metal fork\n\ta battery, a red wire, a blue wireits terminal 1 is connected to: nothing.\n\ta green light bulb, which is {'on' if lit else 'off'}" if tool == "look" else [] if tool == "objects" else ""
        if action.startswith("disconnect"):
            joined.clear()
        if not action.startswith("connect "):
            return "ok"
        one, other = action[8:].split(" to ")
        if ("wire" in other or "fork" in other) != ("terminal" in other):
            return "No known action matches that input."
        joined.add(action)
        return f"{one} is now connected to {other}"

    l = helped_lab._Lab(bench, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert l.conducts("metal fork").startswith("metal fork conducts" if good else "metal fork does not conduct")
    assert l.work(0).count("> ") == 1 and l.work(0).startswith("> test whether metal fork conducts")
    n = len(l.record)
    assert l.conducts("metal fork").startswith("tested already: metal fork") and not any(a.startswith("connect") for a, _, _ in l.record[n:])
    demands = helped_lab.parts("Your task is to determine if metal fork is electrically conductive. First, focus on the metal fork. If it is electrically conductive, place it in the red box. "
                               "If it is electrically nonconductive, place it in the green box.")
    put = [(f"move metal fork to {box} box", f"You move the metal fork to the {box} box.", "workshop") for box in ("red", "green")]
    assert helped_lab._tested(demands, l.record + [put[not good]]) == ({0, 2, 3}, [])
    met, against = helped_lab._tested(demands, l.record + [put[good]])
    assert met == {0} and "does not belong" in against[0]
    assert "never part" in helped_lab._tested(demands, [("circuit battery, red wire, lamp", "All are connected in one loop: battery, red wire, lamp", "workshop")])[1][0]


def test_nothing_more_is_focused_on_than_the_request_wants() -> None:
    house, end = lab([{"actions": ["go to the kitchen", "focus on red cup", "focus on cupboard"], "finished": False}, PROOF])
    assert end["status"] == "done"
    assert "focus on cupboard" not in house.done


def test_what_was_seen_in_another_room_is_gone_to(tmp_path: Path) -> None:
    class Two(House):
        def __call__(self, tool: str, action: str = "") -> Any:
            told = super().__call__(tool, action)
            return told.replace("a red cup", "a saw" if self.room == "hall" else "a thermometer, a saw") if tool == "look" else told

    house = Two()
    l = helped_lab._Lab(house, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    l.explore()
    assert "seen in the kitchen" in l.fetch("pick up the thermometer") and l.room == "kitchen"
    assert [l.fetch(a) for a in ("focus on thermometer", "pick up saw", "focus on unicorn", "wait")] == [""] * 4


def test_the_cup_in_the_hand_is_meant_and_animals_grow_up(tmp_path: Path) -> None:
    question = ("Ambiguous request: Please enter the number for the action you intended (or blank to cancel):\n0:\tpour jar (in inventory, in agent) in cup (in table, in kitchen)\n"
                "1:\tpour jar (in inventory, in agent) in cup (in inventory, in agent)\n")

    def room(tool: str, action: str = "") -> Any:
        if tool != "do":
            return "This room is called the kitchen. You see:\n\ta table" if tool == "look" else ""
        return {"pour jar in cup": question, "1": "You pour it.", "move dove to box": "You move the dove to the box.", "mix bowl": "It mixes."}.get(action, "No known action matches that input.")

    l = helped_lab._Lab(room, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert l.act("pour jar in cup")[0] == "You pour it."
    assert l.act("move hatchling dove to box")[0] == "You move the dove to the box."
    assert {l.act(f"mix {x}")[0] for x in ("the contents of the bowl", "contents of bowl", "blue and red paint in the bowl", "everything in the bowl")} == {"It mixes."}


def test_the_right_words_for_the_sentence_beside_it_count() -> None:
    ask = "Your task is to find the oldest cup. Focus on the oldest cup."
    begin = {"actions": ["go to the kitchen", "focus on red cup"], "finished": False}
    assert lab([begin, PROOF], request=ask)[1]["status"] == "done"
    assert lab([{"actions": ["go to the kitchen"], "finished": False}, {"evidence": []}, {"evidence": []}], request=ask)[1]["status"] == "ask"


def test_what_the_request_names_next_is_focused_on_and_nothing_else() -> None:
    house, end = lab([{"actions": ["go to the kitchen", "focus on purple box", "focus on red cup"], "finished": False}, {"actions": ["focus on red cup"], "finished": False}, PROOF], thing="purple box")
    assert end["status"] == "done"
    assert "focus on purple box" not in house.done
    house, end = lab([{"actions": ["go to the kitchen", "focus on red cup"], "finished": False}, PROOF], request="Focus on the substance.")
    assert "focus on red cup" in house.done


def test_water_elsewhere_is_not_the_ice_that_melted() -> None:
    demands = helped_lab.parts("Your task is to change the state of matter of ice. First, focus on the substance.")
    record = [("(look)", "a toilet. In the toilet is: a substance called water", "bathroom"), ("(look)", "a freezer. In the freezer is: a substance called ice", "kitchen"),
              ("focus on ice", "You focus on the ice.", "kitchen")]
    assert "nothing was done" in helped_lab.unchanged(demands, record)
    record += [("move ice to metal pot", "You move the ice to the metal pot.", "kitchen"), ("(look)", "a metal pot (containing a substance called ice)", "kitchen")]
    assert helped_lab.unchanged(demands, record)
    assert not helped_lab.unchanged(demands, [*record, ("(look)", "a metal pot (containing a substance called water)", "kitchen")])


@pytest.mark.parametrize(("content", "kept"), [
    ('=IFERROR(MAXIFS(A1:A2,B1:B2,"IFS("),0)', '=IFERROR(_xlfn.MAXIFS(A1:A2,B1:B2,"IFS("),0)'), ("=_xlfn.IFS(A1,1)+COUNTIFS(A1,1)", "=_xlfn.IFS(A1,1)+COUNTIFS(A1,1)"),
    ("=STDEV.S(A1:A3)+STDEV(A1:A3)+'DAYS('!A1", "=_xlfn.STDEV.S(A1:A3)+STDEV(A1:A3)+'DAYS('!A1"), ('=WEBSERVICE("x")', '=WEBSERVICE("x")'), ("IFS(a) as text", "IFS(a) as text")])
def test_newer_functions_get_the_name_that_a_workbook_file_needs(content: str, kept: str) -> None:
    assert helped_sheets.filled([{"range": "C1", "content": content}]) == {"C1": kept}


@pytest.mark.parametrize(("words", "status"), [("", "done"), (" Please no array formulas.", "ask")])
def test_a_formula_that_needs_whole_ranges_is_tried_as_an_array_formula(words: str, status: str, tmp_path: Path) -> None:
    class Ranges(Book):
        def value(self, cell: str) -> Any:
            v = str(self.cells.get(cell))
            return self.cells[v[2:4]] * 2 if v.startswith("{=") else "#VALUE!" if v.startswith("=") else self.cells.get(cell)

    end = helped_sheets.carry_out(words + REQUEST, Ranges(), answers("=A1*2", GOOD), tmp_path)
    assert end["status"] == status, end


@pytest.mark.parametrize(("program", "seen"), [
    ("x = [1, 2]\nassert len(x) == 3", "len(x) = 2"), ("def f(a):\n    assert a and sum(a) == 9, 'no'\nf([1, 2])", "sum(a) = 3"),
    ("x = [4]\nassert all(v == 1 for v in x)", "x = [4]"), ("raise AssertionError('no')", "")])
def test_a_failed_assert_tells_what_the_values_were(program: str, seen: str, tmp_path: Path) -> None:
    run, source, out = (tmp_path / n for n in ("run.py", "example.py", "end.json"))
    run.write_text(repair_bench.RUNNER)
    source.write_text(program)
    subprocess.run([sys.executable, str(run), "/nowhere", str(source), str(out), ""], check=True)
    end = json.loads(out.read_text())
    assert end["kind"] == "AssertionError" and seen in end.get("values", "")


@pytest.mark.parametrize(("content", "focus"), [("green paint", ["focus on green paint"]), ("a substance called soap", ["focus on soap"]), ("green paint, soap", [])])
def test_a_focus_on_what_holds_one_thing_only_means_that_thing(content: str, focus: list[str], tmp_path: Path) -> None:
    class Studio(House):
        def __call__(self, tool: str, action: str = "") -> Any:
            got = super().__call__(tool, action)
            return str(got).replace("a red cup", f"a bowl (containing {content})") if tool == "look" else got

    house = Studio()

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        keys = schema["properties"]
        if "everything_met" in keys:
            return FINE
        return {"text": json.dumps({"explained": ["it"]} if "explained" in keys else {"thought": "", "thing": focus[0][9:] if focus else "bowl", "known_well_enough": True} if "thing" in keys else
                                   {"thought": "", "actions": ["focus on bowl"], "finished": False, "evidence": []})}

    helped_lab.carry_out("Focus on the product you made.", house, Helper(door), lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert [a for a in house.done if a.startswith("focus")] == focus


def test_right_work_counts_also_if_the_model_quotes_the_wrong_line_or_goes_on_for_ever() -> None:
    begin = {"actions": ["go to the kitchen", "focus on red cup"], "finished": False}
    assert lab([begin, {"evidence": [{"demand": 0, "quote": "The door is now open."}]}])[1]["status"] == "done"
    onwards = [{"actions": [f"look at red cup {n}"], "finished": False} for n in range(helped_lab.ROUNDS)]
    assert lab([{"evidence": []}, begin, *onwards])[1]["status"] == "done"
    assert lab([begin, *onwards])[1]["status"] == "ask"  # the model never thought it was done
    assert lab([{"evidence": []}, begin, *onwards], look=[bad("The cup is blue.")])[1]["status"] == "ask"
    assert lab([{"actions": ["go to the kitchen"], "finished": False}, *onwards])[1]["status"] == "ask"  # nothing was focused on


def test_what_changed_its_name_in_the_hand_is_still_known(tmp_path: Path) -> None:
    hands = ["an orange", "a butterfly pupa"]

    def room(tool: str, action: str = "") -> Any:
        if tool != "do":
            return {"look": "This room is called the kitchen. You see:\n\ta table", "inventory": "In your inventory, you see:\n\t" + "\n\t".join(hands)}.get(tool, "")
        return {"pick up caterpillar": "You move the butterfly to the inventory.", "move butterfly pupa to box": "You move the butterfly to the box."}.get(action, "No known action matches that input.")

    l = helped_lab._Lab(room, lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert "No known" in l.act("move caterpillar to box")[0]  # it was never picked up
    l.act("pick up caterpillar")
    assert l.act("move caterpillar to box")[0] == "You move the butterfly to the box."
    hands.append("a butterfly egg")
    assert "No known" in l.act("move caterpillar to box")[0]  # two could be meant


@pytest.mark.parametrize(("told", "missing"), [(["a green light bulb, which is on"], 0), (["a green light bulb, which is on", "a green light bulb, which is off"], 1), (["The switch is now activated."], 1)])
def test_what_should_be_on_has_to_be_on(told: list[str], missing: int) -> None:
    demands = ["turn on the green light bulb by powering it using a renewable power source.", "focus on the green light bulb."]
    record = [("focus on green light bulb", "You focus on the green light bulb.", "workshop"), *(("look at green light bulb", t, "workshop") for t in told)]
    proof = [{"demand": d, "quote": t} for d in (0, 1) for _, t, _ in record]
    assert len([m for m in helped_lab._unshown(demands, proof, record, ["green light bulb"]) if " off, as" in m or "not shown yet" in m]) == missing


def test_what_the_lab_refuses_twice_is_left_out_and_the_rest_goes_on() -> None:
    again = [{"actions": ["pet kitten", f"look at red cup {n}"], "finished": False} for n in range(4)]
    house, end = lab([*again, {"actions": ["go to the kitchen", "focus on red cup"], "finished": False}, PROOF])
    assert end["status"] == "done"
    assert house.done.count("pet kitten") == 2


class Slopes(House):
    """Two slopes. The block goes down one quicker than the other."""

    speed = {"b": 9, "h": 4}

    def __init__(self) -> None:
        super().__init__()
        self.on, self.far = "", 0

    def __call__(self, tool: str, action: str = "") -> Any:
        if tool == "look":
            at = f", with:\n\ta brick approximately {self.far}% down the plane"
            return "This room is called the hall. You see:\n" + "".join(f"\tan inclined plane {n.upper()}{at if self.on == n else ''}\n" for n in self.speed) + ("" if self.on else "\ta brick\n")
        if tool == "do" and action.startswith("move brick to inclined plane "):
            self.on, self.far = action[-1], 0
        if tool == "do" and action == "wait1":
            self.far = min(99, self.far + self.speed[self.on])
        return super().__call__(tool, action)


def slopes(wish: str, first: str, monkeypatch: Any) -> tuple[House, dict[str, Any]]:
    monkeypatch.setattr(sys.modules[__name__], "House", Slopes)
    steps = [{"actions": [f"focus on inclined plane {n}"], "finished": False} for n in (first, "b" if first == "h" else "h")]
    return lab([*steps, {}], request=f"Determine which of the two inclined planes (B, H) has the {wish}. After completing your experiment, focus on the inclined plane with the {wish}.", thing="something else")


def test_slopes_are_compared_by_solaceo_and_not_guessed(monkeypatch: Any) -> None:
    for wish, right, wrong in (("steepest angle", "b", "h"), ("least friction", "b", "h"), ("most friction", "h", "b"), ("shallowest angle", "h", "b")):
        for first in (right, wrong):
            house, end = slopes(wish, first, monkeypatch)
            assert [d for d in house.done if d.startswith("focus")] == [f"focus on inclined plane {right}"], (wish, first)
            assert end["status"] == "done", end


def test_slopes_that_do_not_differ_are_not_told_apart(monkeypatch: Any) -> None:
    monkeypatch.setattr(Slopes, "speed", {"b": 5, "h": 5})
    house, end = slopes("steepest angle", "b", monkeypatch)
    assert not [d for d in house.done if d.startswith("focus")]
    assert end["status"] == "ask"


def test_if_the_second_look_names_what_is_done_already_it_is_asked_for_the_next(tmp_path: Path) -> None:
    house = House()

    def door(kind: str, prompt: str, schema: Any, tokens: int) -> dict[str, str]:
        keys = schema["properties"]
        if "explained" in keys:
            return {"text": json.dumps({"explained": []})}
        if "thing" in keys:
            return {"text": json.dumps({"thought": "", "thing": "young cup" if "It is not old cup" in prompt else "old cup", "known_well_enough": True})}
        return {"text": json.dumps({"thought": "", "actions": ["focus on old cup", "focus on young cup"], "finished": False, "evidence": []})}

    helped_lab.carry_out("Focus on the cup that is the oldest. Focus on the cup that is the youngest.", house, Helper(door), lambda tools: sandbox_gate(tmp_path / "a.jsonl", tools))
    assert [d for d in house.done if d.startswith("focus")] == ["focus on old cup", "focus on young cup"]


def test_a_measured_temperature_is_not_taken_for_the_melting_point(monkeypatch: Any) -> None:
    class Warm(House):
        def __call__(self, tool: str, action: str = "") -> Any:
            told = super().__call__(tool, action)
            return "the thermometer measures a temperature of 10 degrees celsius" if action.startswith("use thermometer") else told

    monkeypatch.setattr(sys.modules[__name__], "House", Warm)
    steps = [{"actions": ["use thermometer on red cup"], "finished": False}]
    assert "only how warm it is now" in " ".join(lab(steps, request="Measure the melting point of the red cup.")[1]["trace"])
    assert "only how warm it is now" not in " ".join(lab(steps, request="Measure the temperature of the red cup.")[1]["trace"])


def test_the_lab_is_not_asked_for_its_names_again_when_nothing_was_done(tmp_path: Path) -> None:
    asked: dict[str, int] = {}

    class Counting(House):
        def __call__(self, tool: str, action: str = "") -> Any:
            asked[tool] = asked.get(tool, 0) + 1
            return super().__call__(tool, action)

    place = helped_lab._Lab(Counting(), lambda tools: sandbox_gate(tmp_path / "names.jsonl", tools))
    assert [place.names() for _ in range(3)] == [["focus on OBJ"]] * 3
    assert asked["objects"] == 1
    place.do("wait")
    place.names()
    assert asked["objects"] == 2
    place.do("wait")
    place.asked = helped_lab.CALLS
    assert place.names() == ["focus on OBJ"]
    assert asked["objects"] == 2


def test_the_free_model_is_called_what_is_really_loaded() -> None:
    sys.path.insert(0, str(Path(__file__).parents[1] / "evaluation/model_help"))
    import models

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data": [{"id": "/models/other-7b.gguf"}]}')

        def log_message(self, *_: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Answer) as server:
        threading.Thread(target=server.handle_request, daemon=True).start()
        assert models.Local(f"http://127.0.0.1:{server.server_port}").name.startswith("other-7b.gguf")
    assert models.Local("http://127.0.0.1:9").name == "a free offline model, not known which"
