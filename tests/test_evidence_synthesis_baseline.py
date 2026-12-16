"""Protocol tests for the visible-evidence symbolic baseline."""
from __future__ import annotations

import copy

from solaceo_autonomous.general_benchmark import BENCHMARK_DIR, load_suite, run_episode
from solaceo_autonomous.general_benchmark_agents import OptimalPolicyBaseline
from solaceo_autonomous.general_benchmark_worlds import build_world


SUITE = BENCHMARK_DIR / "general_suite_evidence_dev_v1.json"


def _action_trace(task: dict) -> list[dict]:
    world = build_world(task)
    observation = world.initial_observation()
    tools = copy.deepcopy(observation["tools"])
    context = {key: observation[key] for key in ("task_id", "dimension", "prompt")}
    history: list[dict] = []
    agent = OptimalPolicyBaseline()
    for _ in range(48):
        action = agent.act(observation, list(history))
        result = world.call(action)
        history.append({"action": action, "result": result})
        if world.done:
            break
        observation = {**context, "last_result": result, "tools": copy.deepcopy(tools)}
    return [entry["action"] for entry in history]


def test_optimal_policy_baseline_solves_all_five_evidence_tasks():
    suite, _, _ = load_suite(SUITE)
    episodes = [run_episode(task, OptimalPolicyBaseline()) for task in suite["tasks"]]
    assert len(episodes) == 5
    failures = [
        {
            "task_id": episode["task_id"],
            "outcome": episode["outcome"],
            "failure_tags": episode["failure_tags"],
            "actions": episode.get("actions", []),
        }
        for episode in episodes if not episode["success"]
    ]
    assert not failures, failures
    assert all(episode["outcome"] == "success" for episode in episodes)
    assert all(episode["invalid_calls"] == 0 for episode in episodes)


def test_evidence_policy_actions_do_not_depend_on_hidden_expected_values():
    suite, _, _ = load_suite(SUITE)
    task = next(task for task in suite["tasks"] if task["task_id"] == "evi-dev-001")
    hidden_variant = copy.deepcopy(task)
    hidden_variant["spec"]["expected_claims"][0]["value"] = "not-visible-ground-truth"
    assert _action_trace(task) == _action_trace(hidden_variant)
