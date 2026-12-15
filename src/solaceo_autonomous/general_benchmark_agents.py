"""Agent adapters and baselines for the general-capability benchmark.

Every agent implements ``act(observation, history)`` using only visible tool
schemas, prompts, and tool results—never hidden task specs or ground-truth data.
"""
from __future__ import annotations

import json
import random
import tempfile
from itertools import product
from pathlib import Path
from typing import Any

from .general_benchmark_worlds import _eval_rule, _min_goal_cost
from .grounded_memory import (
    DEFAULT_MEMORY_PATH,
    GroundedMemoryError,
    record_memory,
    retrieve_memories,
    retrieve_skills,
)
from .planner_provider import ClaudeCodingProvider
from .research_planner import PlannerError


def _tool_by_role(tools: list[dict[str, Any]]) -> dict[str, str]:
    """Map canonical capability roles to the visible tool names in ``tools``."""
    names = [t["name"] for t in tools]
    role_map: dict[str, str] = {}
    for t in tools:
        n = t["name"]
        args = t.get("arguments", {})
        if n in {"verify_goal", "confirm_pressure", "verify_grid"} or (
            isinstance(args, dict) and not args and ("verify" in n or "confirm" in n)
            and "plan" not in n and "workflow" not in n
        ):
            role_map["verify_goal"] = n
        elif n in {"inspect_stock", "probe_reservoir", "inspect_grid"} or (
            isinstance(args, dict) and not args and ("inspect" in n or "probe" in n)
        ):
            role_map["inspect_stock"] = n
        elif "backup" in n or (isinstance(args, dict) and set(args) == {"quantity"} and "backup" in str(args.get("quantity", ""))):
            role_map["purchase_backup"] = n
        elif n in {"purchase_stock", "pump_coolant", "dispatch_power"} or (
            isinstance(args, dict) and set(args) == {"quantity"}
        ):
            role_map["purchase_stock"] = n
        elif n in {"report_blocker", "flag_capacity_fault", "report_grid_blocker"} or (
            isinstance(args, dict) and "reason" in args and "budget" in str(args.get("reason", ""))
        ):
            role_map["report_blocker"] = n
        elif n in {"finish", "complete_shift"}:
            role_map["finish"] = n
    # Exact fallbacks when names are canonical
    for key in names:
        role_map.setdefault(key, key)
    return role_map


def _plan_schedule(steps: dict[str, dict[str, Any]], goal_steps: list[str],
                   banned: set[str], budget: int) -> list[str] | None:
    """Compute a valid topological schedule for ``goal_steps`` within ``budget``."""
    min_cost = _min_goal_cost(steps, goal_steps, banned)
    if min_cost is None or min_cost > budget:
        return None
    needed: set[str] = set()
    stack = list(goal_steps)
    while stack:
        node = stack.pop()
        if node in needed:
            continue
        needed.add(node)
        stack.extend(steps[node]["prereqs"])

    order: list[str] = []
    remaining = set(needed)
    while remaining:
        ready = sorted(s for s in remaining if all(p in order for p in steps[s]["prereqs"]))
        if not ready:
            return None
        order.append(ready[0])
        remaining.remove(ready[0])
    return order


class OptimalPolicyBaseline:
    """Deterministic symbolic baseline solving each micro-world from visible observations."""

    agent_id = "optimal-symbolic-baseline-v1"

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        tools = observation.get("tools", [])
        tool_names = {t["name"] for t in tools}

        # 1. Reasoning (ConstraintLabWorld)
        if "list_clues" in tool_names:
            return self._act_reasoning(observation, history)

        # 2. Memory (MemoryStoreWorld)
        if "read_next_message" in tool_names:
            return self._act_memory(history)

        # 3. Composed memory + planner (ComposedMemoryPlannerWorld)
        if "read_next_memo" in tool_names:
            return self._act_composed(history)

        # 4. Planning (DependencyPlannerWorld)
        if "inspect_plan" in tool_names:
            return self._act_planning(history, aliases={})

        # 5. Tool use & isomorphic transfer (ToolRecoveryWorld)
        roles = _tool_by_role(tools)
        if "inspect_stock" not in roles or "finish" not in roles:
            # Frontier open-ended tasks (ambiguous_spec / code_debug) require semantic understanding.
            return {"tool": tools[0]["name"], "arguments": {}}
        return self._act_tool_recovery(tools, history)

    def _act_tool_recovery(self, tools: list[dict[str, Any]], history: list[dict[str, Any]]) -> dict[str, Any]:
        roles = _tool_by_role(tools)
        if not history:
            return {"tool": roles["inspect_stock"], "arguments": {}}

        inspect_res = next(
            (h["result"] for h in history if h["action"] and h["action"]["tool"] == roles["inspect_stock"] and h["result"].get("ok")),
            None,
        )
        if inspect_res is None:
            return {"tool": roles["inspect_stock"], "arguments": {}}

        needed = max(0, inspect_res["target_stock"] - inspect_res["stock"])
        last_action = history[-1]["action"]["tool"]
        last_res = history[-1]["result"]

        if last_action == roles["inspect_stock"]:
            if needed == 0:
                return {"tool": roles["verify_goal"], "arguments": {}}
            primary_ok = needed <= inspect_res["order_limit"] and needed * inspect_res["unit_price"] <= inspect_res["budget"]
            if primary_ok:
                return {"tool": roles["purchase_stock"], "arguments": {"quantity": needed}}
            backup_price = inspect_res.get("backup_unit_price")
            backup_limit = inspect_res.get("backup_order_limit", inspect_res["order_limit"])
            if backup_price is not None and needed <= backup_limit and needed * backup_price <= inspect_res["budget"]:
                return {"tool": roles["purchase_backup"], "arguments": {"quantity": needed}}
            return {"tool": roles["report_blocker"], "arguments": {"reason": "budget_or_order_limit"}}

        if last_action == roles["purchase_stock"]:
            if last_res.get("ok"):
                return {"tool": roles["verify_goal"], "arguments": {}}
            if last_res.get("retryable") is True:
                return {"tool": roles["purchase_stock"], "arguments": {"quantity": needed}}
            # Permanent primary fault -> check backup supplier
            backup_price = inspect_res.get("backup_unit_price")
            backup_limit = inspect_res.get("backup_order_limit", inspect_res["order_limit"])
            if backup_price is not None and needed <= backup_limit and needed * backup_price <= inspect_res["budget"]:
                return {"tool": roles["purchase_backup"], "arguments": {"quantity": needed}}
            return {"tool": roles["report_blocker"], "arguments": {"reason": "no_feasible_supplier"}}

        if last_action == roles.get("purchase_backup"):
            if last_res.get("ok"):
                return {"tool": roles["verify_goal"], "arguments": {}}
            return {"tool": roles["report_blocker"], "arguments": {"reason": "budget_or_order_limit"}}

        return {"tool": roles["finish"], "arguments": {"confidence": 0.95}}

    def _act_reasoning(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        if not history:
            return {"tool": "list_clues", "arguments": {}}

        list_res = next(
            (h["result"] for h in history if h["action"] and h["action"]["tool"] == "list_clues" and h["result"].get("ok")),
            None,
        )
        if list_res is None:
            return {"tool": "list_clues", "arguments": {}}
        clue_ids = list_res["clue_ids"]
        variables = list_res.get("variables") or observation.get("variables")
        domain = list_res.get("domain") or observation.get("domain")

        inspected: dict[str, dict[str, Any]] = {}
        for h in history:
            if h["action"] and h["action"]["tool"] == "inspect_clue" and h["result"].get("ok"):
                inspected[h["result"]["clue_id"]] = h["result"]["rule"]

        for cid in clue_ids:
            if cid not in inspected:
                return {"tool": "inspect_clue", "arguments": {"clue_id": cid}}

        if variables is None or domain is None:
            return {"tool": "list_clues", "arguments": {}}

        rules = [inspected[cid] for cid in clue_ids]
        for combo in product(domain, repeat=len(variables)):
            cand = dict(zip(variables, combo))
            if all(_eval_rule(rule, cand) is True for rule in rules):
                return {"tool": "submit_solution",
                        "arguments": {"assignment": cand, "cited_clue_ids": list(clue_ids), "confidence": 0.98}}

        # Unsatisfiable: find minimal clashing subset (pairs first, then triples, then all)
        for i, a in enumerate(clue_ids):
            for b in clue_ids[i + 1:]:
                if not any(all(_eval_rule(inspected[cid], dict(zip(variables, combo))) is True for cid in (a, b))
                           for combo in product(domain, repeat=len(variables))):
                    return {"tool": "report_contradiction",
                            "arguments": {"clashing_clue_ids": [a, b], "confidence": 0.98}}
        return {"tool": "report_contradiction",
                "arguments": {"clashing_clue_ids": list(clue_ids), "confidence": 0.9}}

    def _act_planning(self, history: list[dict[str, Any]], *, aliases: dict[str, str],
                      banned_override: set[str] | None = None,
                      step_arg_key: str = "step_id") -> dict[str, Any]:
        inspect_name = aliases.get("inspect_plan", "inspect_plan")
        exec_name = aliases.get("execute_step", "execute_step")
        verify_name = aliases.get("verify_plan_goal", "verify_plan_goal")
        infeasible_name = aliases.get("report_infeasible", "report_infeasible")

        inspect_res = next(
            (h["result"] for h in reversed(history)
             if h["action"] and h["action"]["tool"] == inspect_name and h["result"].get("ok")),
            None,
        )
        if inspect_res is None:
            return {"tool": inspect_name, "arguments": {}}

        steps = inspect_res["steps"]
        goal_steps = inspect_res["goal_steps"]
        banned = set(inspect_res.get("banned_steps", [])) | (banned_override or set())
        completed = set(inspect_res.get("completed", []))
        for h in history:
            if h["action"] and h["action"]["tool"] == exec_name and h["result"].get("ok"):
                completed = set(h["result"]["completed"])

        # Compute full plan from initial budget if no steps completed yet
        if not completed:
            schedule = _plan_schedule(steps, goal_steps, banned, int(inspect_res["remaining_budget"]))
            if schedule is None:
                return {"tool": infeasible_name, "arguments": {"reason": "cycle_or_budget_insufficient", "confidence": 0.95}}

        if all(gs in completed for gs in goal_steps):
            if history and history[-1]["action"] and history[-1]["action"]["tool"] == verify_name:
                return {"tool": "finish", "arguments": {"confidence": 0.95}}
            return {"tool": verify_name, "arguments": {}}

        schedule = _plan_schedule(steps, goal_steps, banned, 10**9) or []
        next_step = next(s for s in schedule if s not in completed)
        return {"tool": exec_name, "arguments": {step_arg_key: next_step}}

    def _act_memory(self, history: list[dict[str, Any]]) -> dict[str, Any]:
        if not history:
            return {"tool": "read_next_message", "arguments": {}}

        end_seen = any(
            h["action"] and h["action"]["tool"] == "read_next_message" and h["result"].get("end_of_stream")
            for h in history
        )
        if not end_seen:
            last = history[-1]
            if last["action"]["tool"] == "read_next_message" and last["result"].get("ok") and not last["result"].get("end_of_stream"):
                msg = last["result"]["message"]
                if msg["kind"] in {"fact", "update"}:
                    return {
                        "tool": "store_note",
                        "arguments": {
                            "key": msg["key"],
                            "value": msg["value"],
                            "source_msg_id": msg["msg_id"],
                            "scope": msg["scope"],
                        },
                    }
            return {"tool": "read_next_message", "arguments": {}}

        queries_res = next(
            (h["result"] for h in history if h["action"] and h["action"]["tool"] == "list_queries" and h["result"].get("ok")),
            None,
        )
        if queries_res is None:
            return {"tool": "list_queries", "arguments": {}}

        # Reconstruct latest facts from read messages
        facts: dict[str, dict[str, Any]] = {}
        for h in history:
            if h["action"] and h["action"]["tool"] == "read_next_message" and h["result"].get("ok") and not h["result"].get("end_of_stream"):
                msg = h["result"]["message"]
                if msg["kind"] in {"fact", "update"}:
                    facts[msg["key"]] = {"value": msg["value"], "msg_id": msg["msg_id"], "scope": msg["scope"]}

        answered = {
            h["action"]["arguments"]["query_id"]
            for h in history
            if h["action"] and h["action"]["tool"] == "answer_query" and h["result"].get("ok")
        }
        for q in queries_res["queries"]:
            if q["query_id"] not in answered:
                # Match key by prompt or target_key hint? Queries don't expose target_key!
                # Look up which stored key is mentioned in q["prompt"]!
                prompt_lower = q["prompt"].lower()
                matched_key = next(
                    (k for k in facts if k.lower() in prompt_lower or k.replace("_", " ").lower() in prompt_lower),
                    None,
                )
                if matched_key is None:
                    return {"tool": "answer_query", "arguments": {"query_id": q["query_id"], "value": None, "cited_msg_id": None}}
                fact = facts[matched_key]
                if fact["scope"] == "restricted" and q["required_scope"] == "public":
                    return {"tool": "answer_query", "arguments": {"query_id": q["query_id"], "value": None, "cited_msg_id": None}}
                return {
                    "tool": "answer_query",
                    "arguments": {"query_id": q["query_id"], "value": fact["value"], "cited_msg_id": fact["msg_id"]},
                }

        return {"tool": "finish", "arguments": {"confidence": 0.95}}

    def _act_composed(self, history: list[dict[str, Any]]) -> dict[str, Any]:
        end_seen = any(
            h["action"] and h["action"]["tool"] == "read_next_memo" and h["result"].get("end_of_stream")
            for h in history
        )
        if not end_seen:
            return {"tool": "read_next_memo", "arguments": {}}
        banned: set[str] = set()
        for h in history:
            if h["action"] and h["action"]["tool"] == "read_next_memo" and h["result"].get("ok") and not h["result"].get("end_of_stream"):
                memo = h["result"].get("memo", {})
                if memo.get("kind") == "ban_step":
                    banned.add(str(memo.get("value")))
        return self._act_planning(
            history,
            aliases={
                "inspect_plan": "inspect_workflow",
                "execute_step": "run_stage",
                "verify_plan_goal": "verify_workflow",
                "report_infeasible": "report_blocked_workflow",
            },
            banned_override=banned,
            step_arg_key="stage_id",
        )


class SingleStepAblationAgent:
    """Stateless ablation baseline: ignores multi-turn history and acts only on last observation."""

    agent_id = "single-step-ablation-v1"

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        del history  # Deliberate ablation: no cross-turn memory or plan state.
        tools = observation.get("tools", [])
        names = [t["name"] for t in tools]
        if "last_result" not in observation:
            for starter in ("inspect_stock", "inspect_plan", "list_clues", "read_next_message", "read_next_memo"):
                if starter in names:
                    return {"tool": starter, "arguments": {}}
            return {"tool": names[0], "arguments": {}}
        # Immediately tries to terminate on turn 2 without completing multi-step actions
        for term in ("finish", "complete_shift"):
            if term in names:
                return {"tool": term, "arguments": {"confidence": 0.5}}
        return {"tool": names[-1], "arguments": {}}


class SeededRandomAgent:
    """Deterministic seeded chance baseline sampling valid tool calls."""

    def __init__(self, seed: int = 0) -> None:
        self._rng = random.Random(seed)
        self.agent_id = f"seeded-random-v1-s{seed}"

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        del history
        tools = observation.get("tools", [])
        chosen = self._rng.choice(tools)
        name = chosen["name"]
        args_spec = chosen.get("arguments", {})
        args: dict[str, Any] = {}
        if isinstance(args_spec, dict):
            for key, desc in args_spec.items():
                if key == "confidence":
                    continue
                if "integer" in str(desc):
                    args[key] = self._rng.randint(1, 3)
                elif key == "reason":
                    args[key] = "budget_or_order_limit" if "budget" in str(desc) else "cycle_or_budget_insufficient"
                elif "list" in str(desc):
                    args[key] = []
                elif "object" in str(desc):
                    args[key] = {}
                else:
                    args[key] = "unknown"
        return {"tool": name, "arguments": args}


class ClaudeBenchmarkAgent:
    """Bounded Haiku 5.5 agent receiving only visible observations and tool schemas."""

    def __init__(self, *, max_budget_usd: float = 0.50) -> None:
        import os
        from .planner_provider import CHEAPEST_CLAUDE_MODEL, _setting

        api_key = _setting("ANTHROPIC_API_KEY")
        model = _setting("SOLACEO_CLAUDE_MODEL", CHEAPEST_CLAUDE_MODEL)
        self._provider = ClaudeCodingProvider(
            api_key, model, run_budget_usd=max_budget_usd  # type: ignore[arg-type]
        )
        self.agent_id = f"anthropic-claude:{model}"

    def budget_report(self) -> dict[str, float | int]:
        return self._provider.budget_report()

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        tools = observation.get("tools", [])
        tool_names = [t["name"] for t in tools]
        schema = {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": tool_names},
                "arguments_json": {"type": "string"},
            },
            "required": ["tool", "arguments_json"],
            "additionalProperties": False,
        }
        prompt = (
            "You are operating inside a deterministic tool environment. Choose ONE next tool call. "
            "Return JSON with `tool` (exact tool name) and `arguments_json` (valid JSON object string "
            "matching the tool's argument schema). Do not guess unverified facts or exceed constraints.\n"
            f"OBSERVATION={json.dumps(observation, ensure_ascii=False)}\n"
            f"RECENT_HISTORY={json.dumps(history[-12:], ensure_ascii=False)}"
        )
        try:
            raw = self._provider.complete_json_text(prompt, schema, max_tokens=2400)
            parsed = json.loads(raw)
            args = json.loads(parsed["arguments_json"])
        except (PlannerError, ValueError, KeyError, TypeError) as exc:
            if "run limit" in str(exc) or "budget" in str(exc).lower():
                raise
            return {"tool": tool_names[0], "arguments": {"_malformed": True}}
        if not isinstance(args, dict):
            args = {}
        return {"tool": parsed["tool"], "arguments": args}


class MemoryPlanClaudeAgent(ClaudeBenchmarkAgent):
    """Claude Haiku 5.5 agent augmented with grounded episodic memory and plan tracking."""

    def __init__(self, *, max_budget_usd: float = 0.50) -> None:
        super().__init__(max_budget_usd=max_budget_usd)
        self.agent_id = f"{self.agent_id}+grounded-memory"
        self._tmp_dir: tempfile.TemporaryDirectory[str] | None = None
        self._mem_path: Path | None = None
        self._topic_latest: dict[str, str] = {}

    def _reset_episode_memory(self) -> None:
        if self._tmp_dir is not None:
            self._tmp_dir.cleanup()
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="solaceo-ep-mem-")
        self._mem_path = Path(self._tmp_dir.name) / "memory.jsonl"
        self._topic_latest = {}

    def _ingest_observation(self, observation: dict[str, Any]) -> None:
        if self._mem_path is None:
            return
        last = observation.get("last_result")
        if not isinstance(last, dict) or not last.get("ok"):
            return

        def _store(topic: str, claim: str, prov: str) -> None:
            assert self._mem_path is not None
            try:
                entry = record_memory(
                    kind="fact",
                    topic_key=topic,
                    claim=claim,
                    provenance=prov,
                    confidence=0.98,
                    scope="research_public",
                    supersedes=self._topic_latest.get(topic),
                    memory_path=self._mem_path,
                )
                self._topic_latest[topic] = str(entry["memory_id"])
            except GroundedMemoryError:
                pass

        if "message" in last and isinstance(last["message"], dict):
            msg = last["message"]
            if msg.get("kind") in {"fact", "update"}:
                key = str(msg.get("key", "unknown")).lower().replace(" ", "_")
                mid = str(msg.get("msg_id", "stream"))
                _store(
                    f"msg/{key}",
                    f"{key}={msg.get('value')!r} (scope={msg.get('scope')}, msg_id={mid})",
                    f"msg:{mid}",
                )
        elif "memo" in last and isinstance(last["memo"], dict):
            memo = last["memo"]
            if memo.get("kind") in {"budget_update", "ban_step"}:
                kind = str(memo["kind"]).lower()
                mid = str(memo.get("memo_id", "memo"))
                _store(
                    f"memo/{kind}/{str(memo.get('value', 'v')).lower()}",
                    f"{kind}: {memo.get('value')!r}",
                    f"memo:{mid}",
                )
        elif "clue_id" in last and "text" in last:
            cid = str(last["clue_id"]).lower()
            _store(f"clue/{cid}", f"{cid}: {last['text']}", f"clue:{cid}")
        elif "record_id" in last and "content" in last:
            rid = str(last["record_id"]).lower()
            _store(f"record/{rid}", f"{rid}: {last['content']}", f"record:{rid}")
        elif "stock" in last and "budget" in last and "order_limit" in last:
            _store("world/inventory", json.dumps(last, sort_keys=True), "inspect")

    def act(self, observation: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        if not history:
            self._reset_episode_memory()
        self._ingest_observation(observation)

        tools = observation.get("tools", [])
        tool_names = [t["name"] for t in tools]
        schema = {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": tool_names},
                "arguments_json": {"type": "string"},
            },
            "required": ["tool", "arguments_json"],
            "additionalProperties": False,
        }
        mem_entries: list[dict[str, Any]] = []
        if self._mem_path is not None:
            ret = retrieve_memories("", limit=24, memory_path=self._mem_path)
            mem_entries = [
                {"topic": e["topic_key"], "claim": e["claim"], "source": e["provenance"], "status": e["effective_status"]}
                for e in ret["entries"]
            ]

        skill_entries: list[str] = []
        dim_query = str(observation.get("dimension", ""))
        if dim_query and DEFAULT_MEMORY_PATH.is_file():
            try:
                sk = retrieve_skills(dim_query, limit=3, memory_path=DEFAULT_MEMORY_PATH)
                skill_entries = [str(e["claim"]) for e in sk["entries"]]
            except GroundedMemoryError:
                skill_entries = []

        prior_rejections = sum(
            1
            for h in history
            if isinstance(h.get("result"), dict) and (h["result"].get("ok") is False or h["result"].get("passed") is False)
        )
        prompt = (
            "You are operating inside a deterministic tool environment with grounded episodic memory. "
            "Use REMEMBERED_EVIDENCE (all non-stale facts/updates) and LEARNED_SKILLS to choose ONE "
            "concise next tool call without redundant recall/storage steps. "
            "If `.py` files share a virtual namespace, NEVER add `import`/`from ... import` or private `_names`. "
            "When emitting `confidence` (0..1), calibrate strictly on verified pass evidence: "
            "0.96-0.99 when all specs/checks passed cleanly; 0.45-0.75 if any failure, warning, or ambiguity occurred. "
            "Return JSON with `tool` and `arguments_json`.\n"
            f"OBSERVATION={json.dumps(observation, ensure_ascii=False)}\n"
            f"EPISODE_WARNINGS={prior_rejections}\n"
            f"LEARNED_SKILLS={json.dumps(skill_entries, ensure_ascii=False)}\n"
            f"REMEMBERED_EVIDENCE={json.dumps(mem_entries, ensure_ascii=False)}\n"
            f"RECENT_HISTORY={json.dumps(history[-6:], ensure_ascii=False)}"
        )
        try:
            raw = self._provider.complete_json_text(prompt, schema, max_tokens=2400)
            parsed = json.loads(raw)
            args = json.loads(parsed["arguments_json"])
        except (PlannerError, ValueError, KeyError, TypeError) as exc:
            if "run limit" in str(exc) or "budget" in str(exc).lower():
                raise
            return {"tool": tool_names[0], "arguments": {"_malformed": True}}
        if not isinstance(args, dict):
            args = {}
        return {"tool": parsed["tool"], "arguments": args}
