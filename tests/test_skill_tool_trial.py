import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("skill_tool_trial", ROOT / "scripts" / "skill_tool_trial.py")
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


def _exact_formal(task):
    if task["family"] == "prerequisite-budget":
        return {"budget": task["budget"], "items": [
            {k: r[k] for k in ("id", "cost", "value", "requires")} for r in task["rows"]]}
    return {"windows": task["windows"], "services": [{k: r[k] for k in ("id", "cost", "windows")} for r in task["rows"]]}


def test_prose_states_every_number_and_a_faithful_formalization_solves_exactly():
    tasks = trial.freeze(5, per_family=2, choices=10)
    assert len(tasks) == 4 and all(set(t["order"]) == set(trial.ARMS) for t in tasks)
    for task in tasks:
        assert "{" not in task["prose"]  # nothing to copy as JSON
        for row in task["rows"]:
            assert f"{row['id']} costs {row['cost']}" in task["prose"]
        assert trial.solve_formal(task, _exact_formal(task)) == trial.optimum(task)


def test_score_compares_all_three_arms():
    tasks = trial.freeze(5, per_family=1, choices=9)
    right = {t["id"]: trial.optimum(t) for t in tasks}
    pairs = [{"id": t["id"], "answers": {"control": {"selected": []}, "advice": {"error": "output_limit"},
                                          "tool": {"selected": right[t["id"]]}}} for t in tasks]
    report = trial.score(tasks, {"model": "m", "spend_usd": 0, "pairs": pairs})
    assert report["correct"]["tool"] == 2 and report["errors"]["advice"] == {"output_limit": 2}
    assert report["pairs"]["tool_vs_control"]["only_tool"] >= 1
