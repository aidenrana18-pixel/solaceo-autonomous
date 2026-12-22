"""Skills that are checked programs: solving, learning, reuse, combining, storage and refusal."""
import json

import pytest

from solaceo_autonomous import grounded_memory as gm
from solaceo_autonomous import skill_library as sl
from solaceo_autonomous import skill_language as lang

INPUTS = [(3, 1, 4, 1, 5), (9, 2, 6), (5, 3, 5, 8, 9, 7), (2, 7), (1, 8, 2, 8), (4, 4, 6, 1), (7, 0, 3), (6, 5)]
OTHERS = [(8, 1, 1, 3), (2, 9, 4), (0, 5, 7, 7, 2), (3, 6)]


def problem(rule):
    return [(x, tuple(rule(x))) for x in INPUTS], [(x, tuple(rule(x))) for x in OTHERS]


def insert_five(x):
    return (x[0], 5, *x[1:])


def learned(**rules):
    library = sl.Library()
    solved = {}
    for name, rule in rules.items():
        search, check = problem(rule)
        found = sl.solve(search, check, budget=20_000)
        assert found.program is not None, name
        solved[name] = (found.program, search + check)
    sl.learn(library, solved)
    return library


@pytest.fixture(scope="module")
def library():
    return learned(
        insert=insert_five, swap_ends=lambda x: (x[-1], *x[1:]), ascending=sorted,
        descending=lambda x: sorted(x, reverse=True), total=lambda x: [sum(x)], size=lambda x: [len(x)],
        drop_two=lambda x: x[2:], unique=lambda x: dict.fromkeys(x), add_two=lambda x: [v + 2 for v in x],
    )


def test_solves_and_answers_new_input():
    found = sl.solve(*problem(insert_five))
    assert found.answer([20, 30, 40]) == [20, 5, 30, 40]


def test_says_it_cannot_solve():
    found = sl.solve(*problem(lambda x: [sum(v * v * v for v in x) % 97, 13 * len(x) % 7]), budget=500)
    assert found.program is None and found.source == "none" and found.answer([1]) is None


def test_check_examples_reject_a_lucky_program():
    search, check = problem(sorted)
    assert sl.solve(search, [(x, (99, 98, 97)) for x, _ in check], budget=2_000).program is None


def test_check_examples_are_required_and_separate():
    search, check = problem(sorted)
    with pytest.raises(ValueError):
        sl.solve(search, [])
    with pytest.raises(ValueError):
        sl.solve(search, search[:1])


def test_saved_solution_is_reused_with_new_numbers(library):
    search, check = problem(lambda x: (x[0], 8, *x[1:]))
    with_skill = sl.solve(search, check, library)
    without = sl.solve(search, check)
    assert with_skill.source == "recall" and with_skill.tried < without.tried
    assert with_skill.answer([1, 2]) == [1, 8, 2]


def test_two_saved_solutions_are_combined(library):
    def rule(x):
        return insert_five(sorted(x, reverse=True))
    found = sl.solve(*problem(rule), library)
    assert found.source == "recall" and found.found_with[1][0].startswith("solution-")
    assert found.answer([1, 9, 4]) == [9, 5, 4, 1]


def test_learning_more_keeps_old_skills(library):
    old = dict(library.skills)
    bigger = sl.Library(dict(old), dict(library.solved))
    search, check = problem(lambda x: x[::-1])
    sl.learn(bigger, {"reverse": (("reverse", ("x",)), search + check)})
    assert all(bigger.skills[name] == skill for name, skill in old.items()) and len(bigger.skills) > len(old)
    assert sl.solve(*problem(insert_five), bigger).source == "recall"


def test_unchecked_solution_is_refused():
    search, _ = problem(sorted)
    with pytest.raises(ValueError, match="does not fit"):
        sl.learn(sl.Library(), {"bad": (("reverse", ("x",)), search)})
    with pytest.raises(ValueError, match="does not fit"):
        sl.learn(sl.Library(), {"empty": (("sort", ("x",)), [])})


def test_store_round_trip(library, tmp_path):
    path = tmp_path / "skills.jsonl"
    assert library.of_kind("block") and sl.save(library, path) == len(library.skills)
    assert sl.save(library, path) == 0
    loaded, refused = sl.load(path)
    assert not refused and loaded.skills == library.skills
    assert (loaded.uses, loaded.habits) == (library.uses, library.habits)
    # Program skills stay out of the main memory file, whose skills are put into prompts.
    assert sl.DEFAULT_SKILL_PATH != gm.DEFAULT_MEMORY_PATH


@pytest.mark.parametrize("damage", ["hash", "answer", "name", "json"])
def test_damaged_skill_is_refused(library, tmp_path, damage):
    path = tmp_path / "skills.jsonl"
    sl.save(library, path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    row = next(r for r in rows if '"kind":"solution"' in r["claim"])
    claim = json.loads(row["claim"])
    if damage == "name":
        claim["body"] = ["reverse", ["$", 0]]
    else:
        claim["replay"][0][1] = [123]
    row["claim"] = "{" if damage == "json" else json.dumps(claim, separators=(",", ":"))
    if damage != "hash":
        row["provenance"] = "skill-library:sha256:" + sl.hashlib.sha256(row["claim"].encode()).hexdigest()
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    loaded, refused = sl.load(path)
    assert refused == [row["topic_key"]] and len(loaded.skills) == len(library.skills) - 1


def test_verify_needs_examples_for_a_solution():
    skill = sl._skill("solution", ("sort", ("$", 0)), "L", ["t"], ())
    with pytest.raises(lang.SkillRuntimeError, match="saved examples"):
        sl.verify(skill)


@pytest.mark.parametrize("program", [
    (), ("nope", ("x",)), ("sort",), ("sort", ("int", 1)), ("int", True), ("int", 10**9), ("$", 0),
    ("sort", ["x"]), ("__import__", ("x",)),
])
def test_malformed_programs_are_refused(program):
    with pytest.raises(lang.SkillRuntimeError):
        lang.return_type(program)


def test_program_size_is_limited():
    program = ("x",)
    for _ in range(lang.MAX_NODES):
        program = ("sort", program)
    with pytest.raises(lang.SkillRuntimeError):
        lang.return_type(program)


@pytest.mark.parametrize("program", [
    ("first", ("nil",)), ("nth", ("int", 9), ("x",)), ("take", ("int", -1), ("x",)),
    ("repeat", ("int", 1), ("int", 99)), ("range", ("int", 0), ("int", 1000)),
    ("map", ("modulo", ("int", 0)), ("x",)), ("multiply", ("int", 10**6), ("int", 10**6)),
    ("flat_map", ("copies", ("int", 60)), ("x",)), ("flat_map", ("count_up_to",), ("cons", ("int", 500), ("nil",))),
    ("concat", ("repeat", ("int", 1), ("int", 60)), ("repeat", ("int", 1), ("int", 60))),
])
def test_unsafe_steps_stop(program):
    lang.return_type(program)
    with pytest.raises(lang.SkillRuntimeError):
        lang.evaluate(program, (1, 2))


@pytest.mark.parametrize(("program", "answer"), [
    (("map", ("then", ("plus", ("int", 1)), ("times", ("int", 2))), ("x",)), (8, 4, 10)),
    (("map", ("occurrences_in", ("x",)), ("unique", ("x",))), (1, 1, 1)),
    (("map", ("item_of", ("x",)), ("range", ("int", 1), ("int", 2))), (3, 1)),
    (("filter", ("negate", ("is_even",)), ("x",)), (3, 1)),
    (("filter", ("test_after", ("divided_by", ("int", 2)), ("equals", ("int", 1))), ("x",)), (3,)),
    (("filter_position", ("in_list", ("x",)), ("x",)), (3, 4)),
    (("scan", ("g_add",), ("x",)), (3, 4, 8)),
    (("zip_with", ("g_max",), ("x",), ("reverse", ("x",))), (4, 1, 4)),
    (("flat_map", ("followed_by", ("always", ("int", 0))), ("x",)), (3, 0, 1, 0, 4, 0)),
    (("flat_map", ("self_copies",), ("take", ("int", 2), ("x",))), (3, 3, 3, 1)),
    (("if_list", ("less", ("length", ("x",)), ("int", 2)), ("x",), ("nil",)), ()),
])
def test_language(program, answer):
    assert lang.return_type(program) == "L"
    assert lang.evaluate(program, (3, 1, 4)) == answer
    assert lang.from_json(json.loads(json.dumps(lang.to_json(program)))) == program


def test_oversized_answers_are_never_accepted():
    program = ("x",)
    for _ in range(sl.MAX_SOLUTION):
        program = ("sort", program)
    assert not sl._fits(program, [((1, 2), (1, 2))])
