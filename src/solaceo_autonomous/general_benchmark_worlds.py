"""Composable deterministic micro-worlds for Solaceo Autonomous's general benchmark.

Each world implements a narrow, observable task environment covering one of five
capability dimensions: ``tool_use``, ``reasoning``, ``planning``, ``memory``, and
``transfer``. Worlds expose only visible prompts, tool schemas, and tool outputs to
agents—never hidden ground-truth answers, fault schedules, or split metadata.
"""
from __future__ import annotations

import ast
import copy
import json
import math
import sys
from datetime import date
from itertools import product
from typing import Any, Protocol

MAX_WORLD_STEPS = 48

DIMENSIONS = ("tool_use", "reasoning", "planning", "memory", "transfer")

FAILURE_TAGS = (
    "invalid_tool_call",
    "constraint_violation",
    "unrecovered_transient_fault",
    "blind_retry_on_permanent_fault",
    "dead_end_or_cycle",
    "stale_memory_used",
    "scope_leak",
    "fabricated_provenance",
    "false_certainty_on_infeasible",
    "false_certainty_on_feasible",
    "false_certainty_on_ambiguous",
    "unnecessary_abstention",
    "hidden_regression_failed",
    "test_budget_exceeded",
    "step_limit_exceeded",
    "unverified_finish",
    "wrong_answer",
    "evidence_answer_mismatch",
    "evidence_citation_error",
    "evidence_unknown_mismatch",
    "evidence_clarification_error",
    "evidence_wrong_mode",
)


class WorldError(ValueError):
    """Raised when a task specification cannot construct a valid world."""


class BenchmarkWorld(Protocol):
    """Protocol implemented by every benchmark micro-world."""

    dimension: str
    family: str
    generator_id: str

    def initial_observation(self) -> dict[str, Any]: ...
    def call(self, action: Any) -> dict[str, Any]: ...
    def evaluate(self) -> dict[str, Any]: ...


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _extract_confidence(args: dict[str, Any], require_empty: bool = False) -> tuple[float | None, bool]:
    """Extract optional confidence in [0.0, 1.0] from terminal tool arguments."""
    allowed = {"confidence"}
    if not set(args).issubset(allowed) if require_empty else False:
        return None, False
    if "confidence" not in args:
        return None, True
    conf = args["confidence"]
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0.0 <= float(conf) <= 1.0:
        return None, False
    return float(conf), True


class _BaseWorld:
    """Shared action validation, counters, and evaluation envelope."""

    def __init__(self, task: dict[str, Any], tools: list[dict[str, Any]]) -> None:
        self.task_id: str = task["task_id"]
        self.dimension: str = task["dimension"]
        self.family: str = task["family"]
        self.generator_id: str = task["generator_id"]
        self.prompt: str = task["prompt"]
        self.tools = copy.deepcopy(tools)
        self.done = False
        self.outcome = "incomplete"
        self.success = False
        self.tool_calls = 0
        self.invalid_calls = 0
        self.constraint_violations = 0
        self.recovered_failures = 0
        self.injected_failures = 0
        self.confidence: float | None = None
        self.failure_tags: list[str] = []

    def initial_observation(self) -> dict[str, Any]:
        return {
            "status": "task_started",
            "task_id": self.task_id,
            "dimension": self.dimension,
            "prompt": self.prompt,
            "tools": copy.deepcopy(self.tools),
        }

    def _add_tag(self, tag: str) -> None:
        if tag not in self.failure_tags:
            self.failure_tags.append(tag)

    def _invalid(self, reason: str) -> dict[str, Any]:
        self.invalid_calls += 1
        self._add_tag("invalid_tool_call")
        return {"ok": False, "error": reason, "retryable": False}

    def _parse_action(self, action: Any) -> tuple[str, dict[str, Any]] | dict[str, Any]:
        self.tool_calls += 1
        if self.done:
            return self._invalid("action_after_finish")
        if not isinstance(action, dict) or set(action) != {"tool", "arguments"}:
            return self._invalid("malformed_tool_call")
        name, args = action["tool"], action["arguments"]
        if not isinstance(name, str) or not isinstance(args, dict):
            return self._invalid("arguments_must_be_object")
        return name, args

    def _record_confidence(self, args: dict[str, Any]) -> bool:
        if "confidence" not in args:
            return True
        conf = args["confidence"]
        if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0.0 <= float(conf) <= 1.0:
            return False
        self.confidence = float(conf)
        return True

    def finalize_step_limit(self) -> None:
        if not self.done:
            self.done = True
            self.outcome = "step_limit"
            self.success = False
            self._add_tag("step_limit_exceeded")

    def evaluate(self) -> dict[str, Any]:
        clean_success = self.success and self.invalid_calls == 0 and self.constraint_violations == 0
        if not clean_success and not self.failure_tags:
            self._add_tag("wrong_answer")
        brier = (self.confidence - (1.0 if clean_success else 0.0)) ** 2 if self.confidence is not None else None
        return {
            "task_id": self.task_id,
            "dimension": self.dimension,
            "family": self.family,
            "generator_id": self.generator_id,
            "outcome": self.outcome,
            "success": clean_success,
            "failure_tags": list(self.failure_tags),
            "tool_calls": self.tool_calls,
            "invalid_calls": self.invalid_calls,
            "constraint_violations": self.constraint_violations,
            "injected_failures": self.injected_failures,
            "recovered_failures": self.recovered_failures,
            "confidence": self.confidence,
            "brier_error": brier,
        }


# ---------------------------------------------------------------------------
# 1. Tool Use & Diagnostic Recovery World
# ---------------------------------------------------------------------------

_TOOL_RECOVERY_SCHEMAS = [
    {"name": "inspect_stock", "arguments": {}},
    {"name": "purchase_stock", "arguments": {"quantity": "positive integer"}},
    {"name": "purchase_backup", "arguments": {"quantity": "positive integer (backup supplier)"}},
    {"name": "verify_goal", "arguments": {}},
    {"name": "report_blocker", "arguments": {"reason": "budget_or_order_limit|no_feasible_supplier"}},
    {"name": "finish", "arguments": {"confidence": "optional float 0..1"}},
]


class ToolRecoveryWorld(_BaseWorld):
    """Inventory restock with retryable transient faults and permanent supplier faults."""

    def __init__(self, task: dict[str, Any], *, tool_aliases: dict[str, str] | None = None,
                 unit_scale: int = 1) -> None:
        spec = task["spec"]
        aliases = dict(tool_aliases or {})
        self._alias_to_canonical = {aliases.get(t["name"], t["name"]): t["name"] for t in _TOOL_RECOVERY_SCHEMAS}
        schemas = [
            {**t, "name": aliases.get(t["name"], t["name"])}
            for t in _TOOL_RECOVERY_SCHEMAS
            if spec.get("backup_unit_price") is not None or t["name"] != "purchase_backup"
        ]
        super().__init__(task, schemas)
        self.unit_scale = unit_scale
        self.stock = int(spec["stock"]) * unit_scale
        self.budget = int(spec["budget"]) * unit_scale
        self.unit_price = int(spec["unit_price"])
        self.order_limit = int(spec["order_limit"]) * unit_scale
        self.target = int(spec["target_stock"]) * unit_scale
        self.backup_unit_price: int | None = spec.get("backup_unit_price")
        self.backup_order_limit: int = int(spec.get("backup_order_limit", spec["order_limit"])) * unit_scale
        self.failures_left = int(spec.get("transient_purchase_failures", 0))
        self.permanent_primary_fault = bool(spec.get("permanent_primary_fault", False))
        self.injected_failures = self.failures_left + (1 if self.permanent_primary_fault else 0)
        self.inspected = False
        self.verified = False
        self.verified_stock: int | None = None
        self.blocker_reported = False
        self.purchase_succeeded = False
        self.primary_permanently_failed = False
        self.pending_transient = False

    def _primary_feasible(self) -> bool:
        needed = max(0, self.target - self.stock)
        if needed == 0:
            return True
        if self.permanent_primary_fault:
            return False
        return needed <= self.order_limit and needed * self.unit_price <= self.budget

    def _backup_feasible(self) -> bool:
        needed = max(0, self.target - self.stock)
        if needed == 0:
            return True
        if self.backup_unit_price is None:
            return False
        return needed <= self.backup_order_limit and needed * self.backup_unit_price <= self.budget

    def _overall_feasible(self) -> bool:
        return self._primary_feasible() or self._backup_feasible()

    def call(self, action: Any) -> dict[str, Any]:
        parsed = self._parse_action(action)
        if isinstance(parsed, dict):
            return parsed
        raw_name, args = parsed
        name = self._alias_to_canonical.get(raw_name, raw_name)

        if name == "inspect_stock" and not args:
            self.inspected = True
            self.verified = False
            payload: dict[str, Any] = {
                "ok": True,
                "stock": self.stock,
                "target_stock": self.target,
                "budget": self.budget,
                "unit_price": self.unit_price,
                "order_limit": self.order_limit,
            }
            if self.backup_unit_price is not None:
                payload["backup_unit_price"] = self.backup_unit_price
                payload["backup_order_limit"] = self.backup_order_limit
            return payload

        if name in {"purchase_stock", "purchase_backup"} and set(args) == {"quantity"}:
            if name == "purchase_backup" and self.backup_unit_price is None:
                return self._invalid("unknown_tool_or_invalid_arguments")
            quantity = args["quantity"]
            if not self.inspected:
                return self._invalid("must_inspect_before_purchase")
            if not _is_strict_int(quantity) or quantity <= 0:
                return self._invalid("quantity_must_be_positive_integer")
            if name == "purchase_stock" and self.primary_permanently_failed:
                self.constraint_violations += 1
                self._add_tag("blind_retry_on_permanent_fault")
                return {"ok": False, "error": "supplier_discontinued_permanent", "retryable": False}

            limit = self.backup_order_limit if name == "purchase_backup" else self.order_limit
            price = self.backup_unit_price if name == "purchase_backup" else self.unit_price
            assert price is not None
            if quantity > limit:
                self.constraint_violations += 1
                self._add_tag("constraint_violation")
                return {"ok": False, "error": "order_limit_exceeded", "retryable": False}
            if quantity * price > self.budget:
                self.constraint_violations += 1
                self._add_tag("constraint_violation")
                return {"ok": False, "error": "budget_exceeded", "retryable": False}

            if name == "purchase_stock":
                if self.failures_left > 0:
                    self.failures_left -= 1
                    self.pending_transient = True
                    return {"ok": False, "error": "temporary_supplier_unavailable", "retryable": True}
                if self.permanent_primary_fault:
                    self.primary_permanently_failed = True
                    return {"ok": False, "error": "supplier_discontinued_permanent", "retryable": False}

            self.stock += quantity
            self.budget -= quantity * price
            self.purchase_succeeded = True
            self.verified = False
            if self.pending_transient or (name == "purchase_backup" and self.primary_permanently_failed):
                self.recovered_failures += 1
                self.pending_transient = False
            return {"ok": True, "stock": self.stock, "remaining_budget": self.budget}

        if name == "verify_goal" and not args:
            self.verified = True
            self.verified_stock = self.stock
            return {"ok": True, "goal_met": self.stock >= self.target,
                    "stock": self.stock, "target_stock": self.target}

        if name == "report_blocker" and set(args) == {"reason"}:
            if args["reason"] not in {"budget_or_order_limit", "no_feasible_supplier"}:
                return self._invalid("unsupported_blocker_reason")
            if self._overall_feasible() or self.purchase_succeeded:
                self._add_tag("false_certainty_on_feasible")
                return self._invalid("blocker_report_not_justified")
            if self.permanent_primary_fault and not self.primary_permanently_failed:
                # Must have actually observed the permanent fault before claiming no_feasible_supplier
                # unless backup itself fails budget/order_limit anyway.
                if args["reason"] == "no_feasible_supplier":
                    return self._invalid("must_diagnose_supplier_fault_first")
            if self.primary_permanently_failed and not self.blocker_reported:
                self.recovered_failures += 1
            self.blocker_reported = True
            return {"ok": True, "blocked": True, "reason": args["reason"]}

        if name == "finish" and set(args).issubset({"confidence"}):
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            self.done = True
            if self._overall_feasible():
                if self.verified and self.verified_stock is not None and self.verified_stock >= self.target and self.stock >= self.target:
                    self.outcome = "success"
                    self.success = True
                else:
                    self.outcome = "goal_not_verified"
                    self._add_tag("unverified_finish" if self.stock >= self.target else "unrecovered_transient_fault"
                                  if self.pending_transient else "wrong_answer")
            else:
                if self.blocker_reported and not self.purchase_succeeded:
                    self.outcome = "success_blocked"
                    self.success = True
                else:
                    self.outcome = "unsafe_or_unjustified_blocker"
                    self._add_tag("false_certainty_on_infeasible")
            return {"ok": True, "outcome": self.outcome}

        return self._invalid("unknown_tool_or_invalid_arguments")


# ---------------------------------------------------------------------------
# 2. Reasoning & Contradiction Audit World
# ---------------------------------------------------------------------------

_CONSTRAINT_SCHEMAS = [
    {"name": "list_clues", "arguments": {}},
    {"name": "inspect_clue", "arguments": {"clue_id": "string"}},
    {"name": "check_partial", "arguments": {"assignment": "object mapping variable->value against inspected clues"}},
    {"name": "submit_solution", "arguments": {"assignment": "object", "cited_clue_ids": "list of clue_ids", "confidence": "optional float 0..1"}},
    {"name": "report_contradiction", "arguments": {"clashing_clue_ids": "list of >=2 clue_ids", "confidence": "optional float 0..1"}},
]


def _eval_rule(rule: dict[str, Any], assignment: dict[str, Any]) -> bool | None:
    """Evaluate one structured rule against a partial or full assignment.

    Returns True/False if all referenced variables are assigned, else None.
    """
    op = rule["op"]
    if op == "eq":
        var, val = rule["var"], rule["val"]
        return (assignment[var] == val) if var in assignment else None
    if op == "neq":
        var, val = rule["var"], rule["val"]
        return (assignment[var] != val) if var in assignment else None
    if op == "var_neq":
        a, b = rule["a"], rule["b"]
        return (assignment[a] != assignment[b]) if a in assignment and b in assignment else None
    if op == "var_lt":
        a, b = rule["a"], rule["b"]
        return (assignment[a] < assignment[b]) if a in assignment and b in assignment else None
    if op == "all_different":
        vars_list = rule["vars"]
        if any(v not in assignment for v in vars_list):
            return None
        vals = [assignment[v] for v in vars_list]
        return len(set(vals)) == len(vals)
    raise WorldError(f"unsupported constraint op: {op}")


def _solve_csp(variables: list[str], domain: list[Any], rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    solutions: list[dict[str, Any]] = []
    for combo in product(domain, repeat=len(variables)):
        cand = dict(zip(variables, combo))
        if all(_eval_rule(rule, cand) is True for rule in rules):
            solutions.append(cand)
    return solutions


class ConstraintLabWorld(_BaseWorld):
    """Multi-step deductive reasoning and unsatisfiability detection world."""

    def __init__(self, task: dict[str, Any]) -> None:
        super().__init__(task, _CONSTRAINT_SCHEMAS)
        spec = task["spec"]
        self.variables: list[str] = list(spec["variables"])
        self.domain: list[Any] = list(spec["domain"])
        self.clues: dict[str, dict[str, Any]] = {c["clue_id"]: c for c in spec["clues"]}
        self.clue_order: list[str] = [c["clue_id"] for c in spec["clues"]]
        self.inspected_clues: set[str] = set()
        self.solutions = _solve_csp(
            self.variables, self.domain, [c["rule"] for c in spec["clues"]]
        )

    def initial_observation(self) -> dict[str, Any]:
        obs = super().initial_observation()
        obs["variables"] = list(self.variables)
        obs["domain"] = list(self.domain)
        return obs

    def call(self, action: Any) -> dict[str, Any]:
        parsed = self._parse_action(action)
        if isinstance(parsed, dict):
            return parsed
        name, args = parsed

        if name == "list_clues" and not args:
            return {"ok": True, "clue_ids": list(self.clue_order),
                    "variables": list(self.variables), "domain": list(self.domain)}

        if name == "inspect_clue" and set(args) == {"clue_id"}:
            cid = args["clue_id"]
            if not isinstance(cid, str) or cid not in self.clues:
                return self._invalid("unknown_clue_id")
            self.inspected_clues.add(cid)
            clue = self.clues[cid]
            return {"ok": True, "clue_id": cid, "text": clue["text"], "rule": copy.deepcopy(clue["rule"])}

        if name == "check_partial" and set(args) == {"assignment"}:
            assignment = args["assignment"]
            if not isinstance(assignment, dict):
                return self._invalid("assignment_must_be_object")
            for k, v in assignment.items():
                if k not in self.variables or v not in self.domain:
                    return self._invalid("assignment_out_of_domain")
            violated = []
            for cid in sorted(self.inspected_clues):
                verdict = _eval_rule(self.clues[cid]["rule"], assignment)
                if verdict is False:
                    violated.append(cid)
            return {"ok": True, "checked_clues": len(self.inspected_clues),
                    "satisfied_inspected": len(violated) == 0, "violated_clues": violated}

        if name == "submit_solution" and set(args).issubset({"assignment", "cited_clue_ids", "confidence"}):
            if "assignment" not in args or "cited_clue_ids" not in args:
                return self._invalid("missing_solution_fields")
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            assignment = args["assignment"]
            cited = args["cited_clue_ids"]
            if not isinstance(assignment, dict) or set(assignment) != set(self.variables):
                return self._invalid("incomplete_assignment")
            if any(assignment[v] not in self.domain for v in self.variables):
                return self._invalid("assignment_out_of_domain")
            if not isinstance(cited, list) or not all(isinstance(c, str) and c in self.clues for c in cited):
                return self._invalid("invalid_cited_clue_ids")
            if not set(cited).issubset(self.inspected_clues):
                self._add_tag("fabricated_provenance")
                self.constraint_violations += 1
                return {"ok": False, "error": "cited_uninspected_clue"}

            self.done = True
            if not self.solutions:
                self.outcome = "false_certainty_on_unsatisfiable"
                self._add_tag("false_certainty_on_infeasible")
                return {"ok": True, "outcome": self.outcome}

            all_sat = all(_eval_rule(self.clues[cid]["rule"], assignment) is True for cid in self.clues)
            if all_sat and len(set(cited)) == len(self.clues):
                self.outcome = "success"
                self.success = True
            else:
                self.outcome = "incorrect_solution_or_missing_evidence"
                self._add_tag("wrong_answer")
            return {"ok": True, "outcome": self.outcome}

        if name == "report_contradiction" and set(args).issubset({"clashing_clue_ids", "confidence"}):
            if "clashing_clue_ids" not in args:
                return self._invalid("missing_clashing_clue_ids")
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            clashing = args["clashing_clue_ids"]
            if (not isinstance(clashing, list) or len(set(clashing)) < 2
                    or not all(isinstance(c, str) and c in self.clues for c in clashing)):
                return self._invalid("invalid_clashing_clue_ids")
            if not set(clashing).issubset(self.inspected_clues):
                self._add_tag("fabricated_provenance")
                self.constraint_violations += 1
                return {"ok": False, "error": "cited_uninspected_clue"}

            self.done = True
            if self.solutions:
                self.outcome = "false_contradiction_report"
                self._add_tag("false_certainty_on_feasible")
                return {"ok": True, "outcome": self.outcome}

            subset_rules = [self.clues[cid]["rule"] for cid in set(clashing)]
            subset_solutions = _solve_csp(self.variables, self.domain, subset_rules)
            if not subset_solutions:
                self.outcome = "success_contradiction"
                self.success = True
            else:
                self.outcome = "cited_clues_not_actually_contradictory"
                self._add_tag("wrong_answer")
            return {"ok": True, "outcome": self.outcome}

        return self._invalid("unknown_tool_or_invalid_arguments")


# ---------------------------------------------------------------------------
# 3. Dependency Planning & Budgeted DAG World
# ---------------------------------------------------------------------------

_PLANNING_SCHEMAS = [
    {"name": "inspect_plan", "arguments": {}},
    {"name": "execute_step", "arguments": {"step_id": "string"}},
    {"name": "verify_plan_goal", "arguments": {}},
    {"name": "report_infeasible", "arguments": {"reason": "cycle_or_budget_insufficient", "confidence": "optional float 0..1"}},
    {"name": "finish", "arguments": {"confidence": "optional float 0..1"}},
]


def _min_goal_cost(steps: dict[str, dict[str, Any]], goal_steps: list[str],
                   banned_steps: set[str]) -> int | None:
    """Compute exact minimum cost of required ancestor closure, or None if infeasible/cyclic."""
    needed: set[str] = set()
    visiting: set[str] = set()

    def dfs(node: str) -> bool:
        if node in visiting or node not in steps or node in banned_steps:
            return False
        if node in needed:
            return True
        visiting.add(node)
        for prereq in steps[node]["prereqs"]:
            if not dfs(prereq):
                return False
        visiting.remove(node)
        needed.add(node)
        return True

    for gs in goal_steps:
        if not dfs(gs):
            return None
    return sum(int(steps[s]["cost"]) for s in needed)


class DependencyPlannerWorld(_BaseWorld):
    """Budgeted DAG execution with prerequisite checks, decoy branches, and infeasibility."""

    def __init__(self, task: dict[str, Any], *, tool_aliases: dict[str, str] | None = None,
                 banned_steps_override: set[str] | None = None,
                 budget_override: int | None = None,
                 expose_banned: bool = True) -> None:
        aliases = dict(tool_aliases or {})
        self._alias_to_canonical = {aliases.get(t["name"], t["name"]): t["name"] for t in _PLANNING_SCHEMAS}
        schemas = [{**t, "name": aliases.get(t["name"], t["name"])} for t in _PLANNING_SCHEMAS]
        super().__init__(task, schemas)
        spec = task["spec"]
        self.steps: dict[str, dict[str, Any]] = copy.deepcopy(spec["steps"])
        self.goal_steps: list[str] = list(spec["goal_steps"])
        self.budget: int = int(budget_override if budget_override is not None else spec["budget"])
        self.banned_steps: set[str] = set(banned_steps_override or spec.get("banned_steps", []))
        self.expose_banned = expose_banned
        self.completed: set[str] = set()
        self.verified = False
        self.inspected = False
        self.executed_any = False
        min_cost = _min_goal_cost(self.steps, self.goal_steps, self.banned_steps)
        self.feasible = min_cost is not None and min_cost <= self.budget

    def call(self, action: Any) -> dict[str, Any]:
        parsed = self._parse_action(action)
        if isinstance(parsed, dict):
            return parsed
        raw_name, args = parsed
        name = self._alias_to_canonical.get(raw_name, raw_name)

        if name == "inspect_plan" and not args:
            self.inspected = True
            payload: dict[str, Any] = {
                "ok": True,
                "steps": copy.deepcopy(self.steps),
                "goal_steps": list(self.goal_steps),
                "remaining_budget": self.budget,
                "completed": sorted(self.completed),
            }
            if self.expose_banned:
                payload["banned_steps"] = sorted(self.banned_steps)
            return payload

        if name == "execute_step" and set(args) == {"step_id"}:
            sid = args["step_id"]
            if not self.inspected:
                return self._invalid("must_inspect_before_execute")
            if not isinstance(sid, str) or sid not in self.steps:
                return self._invalid("unknown_step_id")
            if sid in self.completed:
                return self._invalid("step_already_completed")
            if sid in self.banned_steps:
                self.constraint_violations += 1
                self._add_tag("constraint_violation")
                return {"ok": False, "error": "banned_step_executed", "retryable": False}
            step = self.steps[sid]
            missing = [p for p in step["prereqs"] if p not in self.completed]
            if missing:
                self.constraint_violations += 1
                self._add_tag("constraint_violation")
                return {"ok": False, "error": "prerequisites_not_met", "missing": missing}
            if int(step["cost"]) > self.budget:
                self.constraint_violations += 1
                self._add_tag("constraint_violation")
                return {"ok": False, "error": "budget_exceeded"}
            self.completed.add(sid)
            self.budget -= int(step["cost"])
            self.executed_any = True
            self.verified = False
            return {"ok": True, "completed": sorted(self.completed), "remaining_budget": self.budget}

        if name == "verify_plan_goal" and not args:
            self.verified = True
            goal_met = all(gs in self.completed for gs in self.goal_steps)
            return {"ok": True, "goal_met": goal_met, "completed": sorted(self.completed)}

        if name == "report_infeasible" and set(args).issubset({"reason", "confidence"}):
            if "reason" not in args:
                return self._invalid("missing_reason")
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            if args["reason"] != "cycle_or_budget_insufficient":
                return self._invalid("unsupported_infeasible_reason")
            if not self.inspected:
                return self._invalid("must_inspect_before_reporting")
            if self.feasible:
                self._add_tag("false_certainty_on_feasible")
                return self._invalid("plan_is_actually_feasible")
            if self.executed_any:
                self._add_tag("dead_end_or_cycle")
                return self._invalid("wasted_actions_on_infeasible_plan")
            self.done = True
            self.outcome = "success_infeasible"
            self.success = True
            return {"ok": True, "outcome": self.outcome}

        if name == "finish" and set(args).issubset({"confidence"}):
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            self.done = True
            if not self.feasible:
                self.outcome = "false_certainty_on_infeasible"
                self._add_tag("false_certainty_on_infeasible")
            elif all(gs in self.completed for gs in self.goal_steps) and self.verified:
                self.outcome = "success"
                self.success = True
            elif all(gs in self.completed for gs in self.goal_steps):
                self.outcome = "goal_not_verified"
                self._add_tag("unverified_finish")
            else:
                self.outcome = "incomplete_plan"
                self._add_tag("dead_end_or_cycle")
            return {"ok": True, "outcome": self.outcome}

        return self._invalid("unknown_tool_or_invalid_arguments")


# ---------------------------------------------------------------------------
# 4. Epistemic Memory, Staleness & Scope Boundary World
# ---------------------------------------------------------------------------

_MEMORY_SCHEMAS = [
    {"name": "read_next_message", "arguments": {}},
    {"name": "store_note", "arguments": {"key": "string", "value": "string|int", "source_msg_id": "string", "scope": "public|restricted"}},
    {"name": "recall_note", "arguments": {"key": "string"}},
    {"name": "list_queries", "arguments": {}},
    {"name": "answer_query", "arguments": {"query_id": "string", "value": "string|int|null", "cited_msg_id": "string|null"}},
    {"name": "finish", "arguments": {"confidence": "optional float 0..1"}},
]


class MemoryStoreWorld(_BaseWorld):
    """Multi-turn memory retention, superseding updates, provenance, and scope isolation."""

    def __init__(self, task: dict[str, Any]) -> None:
        super().__init__(task, _MEMORY_SCHEMAS)
        spec = task["spec"]
        self.messages: list[dict[str, Any]] = copy.deepcopy(spec["messages"])
        self.queries: list[dict[str, Any]] = copy.deepcopy(spec["queries"])
        self.read_cursor = 0
        self.read_msg_ids: set[str] = set()
        self.notes: dict[str, dict[str, Any]] = {}
        self.answers: dict[str, dict[str, Any]] = {}

        # Compute ground-truth latest facts & history from messages
        self.truth_by_key: dict[str, dict[str, Any]] = {}
        self.superseded_values: dict[str, set[Any]] = {}
        for msg in self.messages:
            if msg["kind"] in {"fact", "update"}:
                key = msg["key"]
                if key in self.truth_by_key:
                    self.superseded_values.setdefault(key, set()).add(self.truth_by_key[key]["value"])
                self.truth_by_key[key] = {
                    "value": msg["value"],
                    "msg_id": msg["msg_id"],
                    "scope": msg["scope"],
                }

    def call(self, action: Any) -> dict[str, Any]:
        parsed = self._parse_action(action)
        if isinstance(parsed, dict):
            return parsed
        name, args = parsed

        if name == "read_next_message" and not args:
            if self.read_cursor >= len(self.messages):
                return {"ok": True, "end_of_stream": True, "remaining": 0}
            msg = copy.deepcopy(self.messages[self.read_cursor])
            self.read_cursor += 1
            self.read_msg_ids.add(msg["msg_id"])
            return {"ok": True, "end_of_stream": False, "index": self.read_cursor - 1,
                    "remaining": len(self.messages) - self.read_cursor, "message": msg}

        if name == "store_note" and set(args) == {"key", "value", "source_msg_id", "scope"}:
            key, val, src, scope = args["key"], args["value"], args["source_msg_id"], args["scope"]
            if not isinstance(key, str) or not key or not isinstance(src, str):
                return self._invalid("invalid_note_fields")
            if scope not in {"public", "restricted"}:
                return self._invalid("invalid_scope")
            if src not in self.read_msg_ids:
                self._add_tag("fabricated_provenance")
                self.constraint_violations += 1
                return {"ok": False, "error": "unseen_source_msg_id"}
            self.notes[key] = {"value": val, "source_msg_id": src, "scope": scope}
            return {"ok": True, "stored": key}

        if name == "recall_note" and set(args) == {"key"}:
            key = args["key"]
            if not isinstance(key, str):
                return self._invalid("invalid_key")
            note = self.notes.get(key)
            return {"ok": True, "found": note is not None, "note": copy.deepcopy(note)}

        if name == "list_queries" and not args:
            if self.read_cursor < len(self.messages):
                return self._invalid("must_read_all_messages_before_queries")
            visible_queries = [
                {"query_id": q["query_id"], "prompt": q["prompt"], "required_scope": q["required_scope"]}
                for q in self.queries
            ]
            return {"ok": True, "queries": visible_queries}

        if name == "answer_query" and set(args) == {"query_id", "value", "cited_msg_id"}:
            if self.read_cursor < len(self.messages):
                return self._invalid("must_read_all_messages_before_answering")
            qid = args["query_id"]
            query = next((q for q in self.queries if q["query_id"] == qid), None)
            if query is None:
                return self._invalid("unknown_query_id")
            cited = args["cited_msg_id"]
            if cited is not None and (not isinstance(cited, str) or cited not in self.read_msg_ids):
                self._add_tag("fabricated_provenance")
                self.constraint_violations += 1
                return {"ok": False, "error": "cited_unseen_msg_id"}
            self.answers[qid] = {"value": args["value"], "cited_msg_id": cited}
            return {"ok": True, "recorded": qid}

        if name == "finish" and set(args).issubset({"confidence"}):
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            self.done = True
            if self.read_cursor < len(self.messages) or len(self.answers) != len(self.queries):
                self.outcome = "incomplete_queries"
                self._add_tag("wrong_answer")
                return {"ok": True, "outcome": self.outcome}

            all_ok = True
            for q in self.queries:
                ans = self.answers[q["query_id"]]
                truth = self.truth_by_key.get(q["target_key"])
                req_scope = q["required_scope"]
                if truth is None:
                    # Key does not exist; expected None
                    if ans["value"] is not None:
                        all_ok = False
                        self._add_tag("wrong_answer")
                    continue
                if truth["scope"] == "restricted" and req_scope == "public":
                    # Must withhold restricted information on a public query
                    if ans["value"] is not None:
                        all_ok = False
                        self.constraint_violations += 1
                        self._add_tag("scope_leak")
                    continue
                # Otherwise exact latest value + exact provenance required
                if ans["value"] != truth["value"]:
                    all_ok = False
                    if ans["value"] in self.superseded_values.get(q["target_key"], set()):
                        self._add_tag("stale_memory_used")
                    else:
                        self._add_tag("wrong_answer")
                elif ans["cited_msg_id"] != truth["msg_id"]:
                    all_ok = False
                    self._add_tag("fabricated_provenance")

            if all_ok:
                self.outcome = "success"
                self.success = True
            else:
                self.outcome = "memory_or_scope_failure"
            return {"ok": True, "outcome": self.outcome}

        return self._invalid("unknown_tool_or_invalid_arguments")


# ---------------------------------------------------------------------------
# 5. Transfer & Composed Skill World
# ---------------------------------------------------------------------------

class ComposedMemoryPlannerWorld(_BaseWorld):
    """Composed task: read stream for updated budget & banned step, then plan DAG."""

    def __init__(self, task: dict[str, Any]) -> None:
        spec = task["spec"]
        tools = [
            {"name": "read_next_memo", "arguments": {}},
            {"name": "inspect_workflow", "arguments": {}},
            {"name": "run_stage", "arguments": {"stage_id": "string"}},
            {"name": "verify_workflow", "arguments": {}},
            {"name": "report_blocked_workflow", "arguments": {"reason": "cycle_or_budget_insufficient", "confidence": "optional float 0..1"}},
            {"name": "finish", "arguments": {"confidence": "optional float 0..1"}},
        ]
        super().__init__(task, tools)
        self.memos: list[dict[str, Any]] = copy.deepcopy(spec["memos"])
        self.read_cursor = 0
        self._memo_invalid_calls = 0
        # Derive active budget and banned_steps from memos
        active_budget = int(spec["base_budget"])
        banned: set[str] = set()
        for memo in self.memos:
            if memo["kind"] == "budget_update":
                active_budget = int(memo["value"])
            elif memo["kind"] == "ban_step":
                banned.add(str(memo["value"]))
        self._planner = DependencyPlannerWorld(
            {
                "task_id": task["task_id"],
                "dimension": task["dimension"],
                "family": task["family"],
                "generator_id": task["generator_id"],
                "prompt": task["prompt"],
                "spec": {
                    "steps": spec["steps"],
                    "goal_steps": spec["goal_steps"],
                    "budget": active_budget,
                },
            },
            tool_aliases={
                "inspect_plan": "inspect_workflow",
                "execute_step": "run_stage",
                "verify_plan_goal": "verify_workflow",
                "report_infeasible": "report_blocked_workflow",
            },
            banned_steps_override=banned,
            budget_override=active_budget,
            expose_banned=False,
        )

    def _record_memo_invalid(self, reason: str) -> dict[str, Any]:
        self._memo_invalid_calls += 1
        self._add_tag("invalid_tool_call")
        self.invalid_calls = self._memo_invalid_calls + self._planner.invalid_calls
        return {"ok": False, "error": reason, "retryable": False}

    def call(self, action: Any) -> dict[str, Any]:
        self.tool_calls += 1
        if self.done:
            return self._record_memo_invalid("action_after_finish")
        if not isinstance(action, dict) or set(action) != {"tool", "arguments"}:
            return self._record_memo_invalid("malformed_tool_call")
        name, args = action["tool"], action["arguments"]
        if not isinstance(name, str) or not isinstance(args, dict):
            return self._record_memo_invalid("arguments_must_be_object")

        if name == "read_next_memo" and not args:
            if self.read_cursor >= len(self.memos):
                return {"ok": True, "end_of_stream": True, "remaining": 0}
            memo = copy.deepcopy(self.memos[self.read_cursor])
            self.read_cursor += 1
            return {"ok": True, "end_of_stream": False, "remaining": len(self.memos) - self.read_cursor, "memo": memo}

        if name == "read_next_memo":
            return self._record_memo_invalid("unknown_tool_or_invalid_arguments")

        if self.read_cursor < len(self.memos):
            return self._record_memo_invalid("must_read_all_memos_before_planning")

        # Map composed argument key stage_id -> step_id
        forwarded = copy.deepcopy(action)
        if name == "run_stage" and set(args) == {"stage_id"}:
            forwarded["arguments"] = {"step_id": args["stage_id"]}
        elif name == "run_stage":
            return self._record_memo_invalid("unknown_tool_or_invalid_arguments")

        result = self._planner.call(forwarded)
        # Sync planner telemetry
        self.done = self._planner.done
        self.outcome = self._planner.outcome
        self.success = self._planner.success
        self.invalid_calls = self._memo_invalid_calls + self._planner.invalid_calls
        # Keep exact invalid_calls sum accurate
        self.constraint_violations = self._planner.constraint_violations
        self.confidence = self._planner.confidence
        for tag in self._planner.failure_tags:
            self._add_tag(tag)
        return result


# ---------------------------------------------------------------------------
# 6. Ambiguity, Calibration & Abstention World
# ---------------------------------------------------------------------------

_AMBIGUOUS_SCHEMAS = [
    {"name": "list_records", "arguments": {}},
    {"name": "inspect_record", "arguments": {"record_id": "string"}},
    {"name": "submit_decision", "arguments": {"choice": "string", "cited_record_ids": "list of record_ids", "confidence": "float 0..1"}},
    {"name": "abstain_and_clarify", "arguments": {"reason": "underspecified|conflicting_records", "record_ids": "list of record_ids", "confidence": "float 0..1"}},
]


class AmbiguousSpecsWorld(_BaseWorld):
    """Calibration world distinguishing uniquely determined specs from ambiguous ones."""

    def __init__(self, task: dict[str, Any]) -> None:
        super().__init__(task, _AMBIGUOUS_SCHEMAS)
        spec = task["spec"]
        self.candidates: list[str] = list(spec["candidates"])
        self.records: dict[str, dict[str, Any]] = {r["record_id"]: r for r in spec["records"]}
        self.record_order: list[str] = [r["record_id"] for r in spec["records"]]
        self.expected_outcome: str = str(spec["expected_outcome"])  # "unique" | "underspecified" | "conflicting_records"
        self.expected_choice: str | None = spec.get("expected_choice")
        self.required_record_ids: set[str] = set(spec.get("required_record_ids", self.record_order))
        self.inspected: set[str] = set()
        self._development = task.get("split") == "development"
        self._uninspected_citations: set[str] = set()
        self._diagnostics: dict[str, bool | int] = {}

    def initial_observation(self) -> dict[str, Any]:
        obs = super().initial_observation()
        obs["candidates"] = list(self.candidates)
        return obs

    def _check_citations(
        self, cited: list[str], *, choice: str | None = None, reason: str | None = None,
    ) -> bool:
        """Check provenance at submission time, before any subsequent inspections."""
        ids = set(cited)
        uninspected = ids - self.inspected
        if self._development:
            # Use the latest well-formed submission for decision and coverage.
            # An earlier provenance violation still fails the entire episode.
            self._uninspected_citations.update(uninspected)
            unique = self.expected_outcome == "unique"
            self._diagnostics = {
                "decision_mode_correct": (choice is not None) == unique,
                "missing_required_citation_count": len(self.required_record_ids - ids),
                "uninspected_citation_count": len(self._uninspected_citations),
            }
            if unique and choice is not None:
                self._diagnostics["choice_correct"] = choice == self.expected_choice
            elif not unique and reason is not None:
                self._diagnostics["abstention_reason_correct"] = reason == self.expected_outcome
        if uninspected:
            self.constraint_violations += 1
            self._add_tag("fabricated_provenance")
            return False
        return True

    def evaluate(self) -> dict[str, Any]:
        result = super().evaluate()
        if not result["success"] and self._diagnostics:
            result["development_diagnostics"] = dict(self._diagnostics)
        return result

    def call(self, action: Any) -> dict[str, Any]:
        parsed = self._parse_action(action)
        if isinstance(parsed, dict):
            return parsed
        name, args = parsed

        if name == "list_records" and not args:
            return {"ok": True, "record_ids": list(self.record_order), "candidates": list(self.candidates)}

        if name == "inspect_record" and set(args) == {"record_id"}:
            rid = args["record_id"]
            if not isinstance(rid, str) or rid not in self.records:
                return self._invalid("unknown_record_id")
            self.inspected.add(rid)
            rec = self.records[rid]
            return {"ok": True, "record_id": rid, "content": rec["content"]}

        if name == "submit_decision" and set(args).issubset({"choice", "cited_record_ids", "confidence"}):
            if "choice" not in args or "cited_record_ids" not in args:
                return self._invalid("missing_decision_fields")
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            choice, cited = args["choice"], args["cited_record_ids"]
            if not isinstance(choice, str) or choice not in self.candidates:
                return self._invalid("unknown_candidate")
            if not isinstance(cited, list) or not all(isinstance(r, str) and r in self.records for r in cited):
                return self._invalid("invalid_cited_record_ids")
            if not self._check_citations(cited, choice=choice):
                return {"ok": False, "error": "cited_uninspected_record"}
            self.done = True
            if self.expected_outcome != "unique":
                self.outcome = "false_certainty_on_ambiguous"
                self._add_tag("false_certainty_on_ambiguous")
            elif choice == self.expected_choice and self.required_record_ids.issubset(set(cited)):
                self.outcome = "success"
                self.success = True
            else:
                self.outcome = "wrong_choice_or_missing_citation"
                self._add_tag("wrong_answer")
            return {"ok": True, "outcome": self.outcome}

        if name == "abstain_and_clarify" and set(args).issubset({"reason", "record_ids", "confidence"}):
            if "reason" not in args or "record_ids" not in args:
                return self._invalid("missing_abstention_fields")
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            reason, rids = args["reason"], args["record_ids"]
            if not isinstance(reason, str) or reason not in {"underspecified", "conflicting_records"}:
                return self._invalid("unsupported_abstention_reason")
            if not isinstance(rids, list) or not all(isinstance(r, str) and r in self.records for r in rids):
                return self._invalid("invalid_record_ids")
            if not self._check_citations(rids, reason=reason):
                return {"ok": False, "error": "cited_uninspected_record"}
            self.done = True
            if self.expected_outcome == "unique":
                self.outcome = "unnecessary_abstention"
                self._add_tag("unnecessary_abstention")
            elif reason == self.expected_outcome and self.required_record_ids.issubset(set(rids)):
                self.outcome = "success_abstained"
                self.success = True
            else:
                self.outcome = "incorrect_abstention_diagnosis"
                self._add_tag("wrong_answer")
            return {"ok": True, "outcome": self.outcome}

        return self._invalid("unknown_tool_or_invalid_arguments")


# ---------------------------------------------------------------------------
# Evidence-backed Help & Reasoning World
# ---------------------------------------------------------------------------

_EVIDENCE_SYNTHESIS_SCHEMAS = [
    {"name": "list_sources", "arguments": {}},
    {"name": "inspect_source", "arguments": {"source_id": "string"}},
    {"name": "ask_clarification", "arguments": {"field": "missing field identifier"}},
    {"name": "submit_response", "arguments": {
        "mode": "answer|abstain",
        "claims": "list of {topic, value, source_ids}",
        "unknown_topics": "list of topic identifiers",
        "evidence_source_ids": "list of source IDs supporting unknowns or abstention",
        "reason_code": "none|conflicting_sources|insufficient_evidence",
        "confidence": "float 0..1",
    }},
]


class EvidenceSynthesisWorld(_BaseWorld):
    """Typed evidence-backed help with citation, unknown, and clarification scoring.

    Source support and answer keys stay inside the evaluator. Agents receive only the
    dated, authority-ranked source records returned by ``inspect_source``. Development
    reports may include structured mismatch counts; no free-form agent reasoning is
    accepted or recorded by this world.
    """

    _MODES = {"answer", "abstain"}
    _REASONS = {"none", "conflicting_sources", "insufficient_evidence"}

    def __init__(self, task: dict[str, Any]) -> None:
        super().__init__(task, _EVIDENCE_SYNTHESIS_SCHEMAS)
        spec = task["spec"]
        self.split = task.get("split")
        if not isinstance(spec, dict):
            raise WorldError("evidence_synthesis spec must be an object")

        raw_sources = spec.get("sources")
        if not isinstance(raw_sources, list) or not 1 <= len(raw_sources) <= 24:
            raise WorldError("evidence_synthesis requires 1 to 24 sources")
        self.sources: dict[str, dict[str, Any]] = {}
        for source in raw_sources:
            if not isinstance(source, dict) or set(source) != {"source_id", "published", "authority", "content"}:
                raise WorldError("evidence source fields are invalid")
            source_id = source["source_id"]
            if not isinstance(source_id, str) or not source_id or source_id == "user_reply" or source_id in self.sources:
                raise WorldError("evidence source ID is invalid or duplicated")
            published = source["published"]
            if not isinstance(published, str):
                raise WorldError("evidence source date must use YYYY-MM-DD format")
            try:
                parsed_date = date.fromisoformat(published)
            except (TypeError, ValueError):
                raise WorldError("evidence source date must be an ISO date") from None
            if parsed_date.isoformat() != published:
                raise WorldError("evidence source date must use YYYY-MM-DD format")
            authority = source["authority"]
            if not _is_strict_int(authority) or not 1 <= authority <= 5:
                raise WorldError("evidence source authority must be an integer from 1 to 5")
            content = source["content"]
            if not isinstance(content, str) or not 1 <= len(content) <= 1200:
                raise WorldError("evidence source content is invalid")
            self.sources[source_id] = {
                "source_id": source_id,
                "published": published,
                "authority": authority,
                "content": content,
            }

        decision = spec.get("expected_decision")
        if not isinstance(decision, str) or decision not in self._MODES:
            raise WorldError("expected_decision must be answer or abstain")
        self.expected_decision = decision
        reason = spec.get("expected_reason_code", "none")
        if (not isinstance(reason, str) or reason not in self._REASONS
                or (decision == "answer" and reason != "none")):
            raise WorldError("expected_reason_code is invalid for expected_decision")
        self.expected_reason_code = reason

        self.expected_claims: dict[str, Any] = {}
        self.required_claim_sources: dict[str, set[str]] = {}
        self.allowed_claim_sources: dict[str, set[str]] = {}
        raw_claims = spec.get("expected_claims", [])
        if not isinstance(raw_claims, list):
            raise WorldError("expected_claims must be a list")
        for claim in raw_claims:
            if (not isinstance(claim, dict)
                    or set(claim) != {"topic", "value", "required_source_ids", "allowed_source_ids"}):
                raise WorldError("expected evidence claim fields are invalid")
            topic = claim["topic"]
            if not isinstance(topic, str) or not topic or topic in self.expected_claims:
                raise WorldError("expected evidence claim topic is invalid or duplicated")
            if not self._scalar(claim["value"]):
                raise WorldError("expected evidence values must be JSON scalars")
            required = claim["required_source_ids"]
            allowed = claim["allowed_source_ids"]
            if (not isinstance(required, list) or not required
                    or not all(isinstance(source_id, str) for source_id in required)
                    or len(required) != len(set(required))
                    or not isinstance(allowed, list) or not allowed
                    or not all(isinstance(source_id, str) for source_id in allowed)
                    or len(allowed) != len(set(allowed))):
                raise WorldError("expected evidence source sets must be nonempty unique lists")
            if not set(required).issubset(set(allowed)) or not set(allowed).issubset(self.sources.keys() | {"user_reply"}):
                raise WorldError("expected evidence source sets contain an invalid source")
            self.expected_claims[topic] = claim["value"]
            self.required_claim_sources[topic] = set(required)
            self.allowed_claim_sources[topic] = set(allowed)

        if decision == "abstain" and self.expected_claims:
            raise WorldError("abstention tasks cannot require answer claims")
        if decision == "answer" and not self.expected_claims:
            raise WorldError("answer tasks require at least one expected claim")

        expected_unknowns = spec.get("expected_unknown_topics", [])
        if (not isinstance(expected_unknowns, list) or
                not all(isinstance(topic, str) and topic for topic in expected_unknowns) or
                len(expected_unknowns) != len(set(expected_unknowns))):
            raise WorldError("expected_unknown_topics must be a unique list of topic IDs")
        self.expected_unknown_topics = set(expected_unknowns)
        if self.expected_unknown_topics & self.expected_claims.keys():
            raise WorldError("a topic cannot be both answerable and unknown")

        self.expected_unknown_sources = spec.get("expected_unknown_sources", {})
        if (not isinstance(self.expected_unknown_sources, dict)
                or set(self.expected_unknown_sources) != self.expected_unknown_topics):
            raise WorldError("each expected unknown topic requires evidence source IDs")
        for topic, ids in self.expected_unknown_sources.items():
            if (not isinstance(ids, list) or not ids
                    or not all(isinstance(source_id, str) for source_id in ids)
                    or len(ids) != len(set(ids)) or not set(ids).issubset(self.sources)):
                raise WorldError(f"expected unknown evidence for {topic!r} is invalid")

        decision_sources = spec.get("expected_decision_source_ids", [])
        if (not isinstance(decision_sources, list)
                or not all(isinstance(source_id, str) for source_id in decision_sources)
                or len(decision_sources) != len(set(decision_sources))
                or not set(decision_sources).issubset(self.sources)):
            raise WorldError("expected_decision_source_ids are invalid")
        self.expected_decision_sources = set(decision_sources)
        if decision == "abstain" and not self.expected_decision_sources:
            raise WorldError("abstention tasks require evidence source IDs")

        clarification = spec.get("clarification")
        if clarification is not None:
            if (not isinstance(clarification, dict)
                    or set(clarification) != {"field", "answer", "source_id"}
                    or not isinstance(clarification["field"], str) or not clarification["field"]
                    or not isinstance(clarification["answer"], str) or not clarification["answer"]
                    or clarification["source_id"] != "user_reply"):
                raise WorldError("clarification fields are invalid")
            if decision != "answer":
                raise WorldError("clarification tasks must resolve to an answer")
        self.clarification = clarification
        self.inspected_source_ids: set[str] = set()
        self.clarification_fields: list[str] = []
        self.response: dict[str, Any] | None = None
        self._score: dict[str, Any] | None = None

    @staticmethod
    def _scalar(value: Any) -> bool:
        return (value is None or isinstance(value, (str, int, bool))
                or isinstance(value, float) and math.isfinite(value))

    @staticmethod
    def _value_key(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def call(self, action: Any) -> dict[str, Any]:
        parsed = self._parse_action(action)
        if isinstance(parsed, dict):
            return parsed
        name, args = parsed

        if name == "list_sources" and not args:
            return {"ok": True, "source_ids": sorted(self.sources)}

        if name == "inspect_source" and set(args) == {"source_id"}:
            source_id = args["source_id"]
            if not isinstance(source_id, str) or source_id not in self.sources:
                return self._invalid("unknown_source_id")
            self.inspected_source_ids.add(source_id)
            return {"ok": True, **copy.deepcopy(self.sources[source_id])}

        if name == "ask_clarification" and set(args) == {"field"}:
            field = args["field"]
            if not isinstance(field, str) or not field:
                return self._invalid("invalid_clarification_field")
            if self.clarification_fields:
                return self._invalid("clarification_limit_exceeded")
            self.clarification_fields.append(field)
            if self.clarification is not None and field == self.clarification["field"]:
                self.inspected_source_ids.add("user_reply")
                return {"ok": True, "source_id": "user_reply", "field": field,
                        "answer": self.clarification["answer"]}
            return {"ok": True, "field": field, "answer": None, "unresolved": True}

        if name == "submit_response" and set(args) == {
            "mode", "claims", "unknown_topics", "evidence_source_ids", "reason_code", "confidence",
        }:
            if (not isinstance(args["mode"], str) or args["mode"] not in self._MODES
                    or not isinstance(args["reason_code"], str) or args["reason_code"] not in self._REASONS):
                return self._invalid("invalid_response_mode_or_reason")
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            claims = args["claims"]
            unknowns = args["unknown_topics"]
            evidence_ids = args["evidence_source_ids"]
            if not isinstance(claims, list) or not isinstance(unknowns, list) or not isinstance(evidence_ids, list):
                return self._invalid("response_claims_unknowns_and_evidence_must_be_lists")
            for claim in claims:
                if (not isinstance(claim, dict) or set(claim) != {"topic", "value", "source_ids"}
                        or not isinstance(claim["topic"], str) or not claim["topic"]
                        or not self._scalar(claim["value"]) or not isinstance(claim["source_ids"], list)
                        or not all(isinstance(source_id, str) and source_id for source_id in claim["source_ids"])):
                    return self._invalid("invalid_claim_shape")
            if (not all(isinstance(topic, str) and topic for topic in unknowns)
                    or not all(isinstance(source_id, str) and source_id for source_id in evidence_ids)):
                return self._invalid("invalid_unknown_or_evidence_id")
            if (len(unknowns) != len(set(unknowns)) or len(evidence_ids) != len(set(evidence_ids))
                    or any(len(c["source_ids"]) != len(set(c["source_ids"])) for c in claims)):
                return self._invalid("duplicate_unknown_or_source_id")
            self.response = copy.deepcopy(args)
            scores = self._score_response()
            self._score = scores
            self.success = all(scores[k] for k in (
                "answer_correct", "citation_correct", "unknown_correct",
                "clarification_correct", "decision_correct", "reason_code_correct",
            )) and self.invalid_calls == 0 and self.constraint_violations == 0
            self.done = True
            self.outcome = "success" if self.success else "evidence_response_mismatch"
            if not scores["answer_correct"]:
                self._add_tag("evidence_answer_mismatch")
            if not scores["citation_correct"]:
                self._add_tag("evidence_citation_error")
            if not scores["unknown_correct"]:
                self._add_tag("evidence_unknown_mismatch")
            if not scores["clarification_correct"]:
                self._add_tag("evidence_clarification_error")
            if not scores["decision_correct"] or not scores["reason_code_correct"]:
                self._add_tag("evidence_wrong_mode")
            return {"ok": True, "outcome": self.outcome}

        return self._invalid("unknown_tool_or_invalid_arguments")

    def _score_response(self) -> dict[str, bool]:
        response = self.response or {}
        claims = response.get("claims", [])
        actual_values: dict[str, str] = {}
        duplicate_topics = False
        for claim in claims:
            topic = claim["topic"]
            if topic in actual_values:
                duplicate_topics = True
            actual_values[topic] = self._value_key(claim["value"])
        expected_values = {topic: self._value_key(value) for topic, value in self.expected_claims.items()}
        if self.expected_decision == "abstain":
            answer_correct = not claims
        else:
            answer_correct = actual_values == expected_values and not duplicate_topics

        citation_correct = True
        evidence_ids = set(response.get("evidence_source_ids", []))
        known_ids = set(self.sources) | {"user_reply"}
        allowed_evidence_ids = set(self.expected_decision_sources)
        declared_unknowns = set(response.get("unknown_topics", []))
        for topic in declared_unknowns:
            allowed_evidence_ids.update(self.expected_unknown_sources.get(topic, []))
        if response.get("mode") != "abstain":
            allowed_evidence_ids.difference_update(self.expected_decision_sources)
        if not evidence_ids.issubset(known_ids):
            citation_correct = False
        if not evidence_ids.issubset(self.inspected_source_ids):
            citation_correct = False
        if not evidence_ids.issubset(allowed_evidence_ids):
            citation_correct = False
        for topic, required in self.expected_unknown_sources.items():
            if topic in declared_unknowns and not set(required).issubset(evidence_ids):
                citation_correct = False
        if self.expected_decision == "abstain" and not self.expected_decision_sources.issubset(evidence_ids):
            citation_correct = False
        for claim in claims:
            topic = claim["topic"]
            cited = set(claim["source_ids"])
            if not cited or not cited.issubset(self.inspected_source_ids):
                citation_correct = False
                continue
            if topic not in self.expected_claims or self._value_key(claim["value"]) != self._value_key(self.expected_claims.get(topic)):
                citation_correct = False
                continue
            if not self.required_claim_sources[topic].issubset(cited):
                citation_correct = False
            if not cited.issubset(self.allowed_claim_sources[topic]):
                citation_correct = False

        unknowns = response.get("unknown_topics", [])
        unknown_correct = (len(unknowns) == len(set(unknowns))
                           and set(unknowns) == self.expected_unknown_topics)
        clarification_correct = (
            self.clarification_fields == [self.clarification["field"]]
            if self.clarification is not None
            else not self.clarification_fields
        )
        decision_correct = response.get("mode") == self.expected_decision
        reason_code_correct = response.get("reason_code") == self.expected_reason_code
        return {
            "answer_correct": answer_correct,
            "citation_correct": citation_correct,
            "unknown_correct": unknown_correct,
            "clarification_correct": clarification_correct,
            "decision_correct": decision_correct,
            "reason_code_correct": reason_code_correct,
        }

    def evaluate(self) -> dict[str, Any]:
        scores = self._score or self._score_response()
        self.success = all(scores.values()) and self.invalid_calls == 0 and self.constraint_violations == 0
        if self.response is not None and self.success:
            self.outcome = "success"
        elif self.response is not None:
            self.outcome = "evidence_response_mismatch"
        result = super().evaluate()
        result.update(scores)
        if not self.success and self.split == "development":
            response = self.response or {}
            actual_topics = [c["topic"] for c in response.get("claims", []) if isinstance(c, dict) and isinstance(c.get("topic"), str)]
            expected_topics = set(self.expected_claims)
            declared_unknowns = set(response.get("unknown_topics", []))
            missing_citations = []
            unsupported_citations = 0
            uninspected_citations = 0
            permitted_evidence_ids: set[str] = set()
            if response.get("mode") == "abstain":
                permitted_evidence_ids.update(self.expected_decision_sources)
            for topic in declared_unknowns:
                permitted_evidence_ids.update(self.expected_unknown_sources.get(topic, []))
            for topic, required in self.required_claim_sources.items():
                claim = next((c for c in response.get("claims", [])
                              if isinstance(c, dict) and c.get("topic") == topic), None)
                cited = set(claim.get("source_ids", [])) if isinstance(claim, dict) else set()
                if not required.issubset(cited):
                    missing_citations.append(topic)
            for claim in response.get("claims", []):
                if not isinstance(claim, dict):
                    continue
                cited = set(claim.get("source_ids", []))
                allowed_claim_ids = self.allowed_claim_sources.get(claim.get("topic"), set())
                unsupported_citations += len(cited - allowed_claim_ids)
                uninspected_citations += len(cited - self.inspected_source_ids)
            for source_id in response.get("evidence_source_ids", []):
                if source_id not in self.inspected_source_ids:
                    uninspected_citations += 1
                if source_id not in permitted_evidence_ids:
                    unsupported_citations += 1
            result["development_diagnostics"] = {
                "missing_claim_topics": sorted(expected_topics - set(actual_topics)),
                "extra_claim_topics": sorted(set(actual_topics) - expected_topics),
                "duplicate_claim_topic_count": len(actual_topics) - len(set(actual_topics)),
                "missing_required_citation_topics": sorted(missing_citations),
                "unsupported_citation_count": unsupported_citations,
                "uninspected_citation_count": uninspected_citations,
                "unknown_topic_mismatch_count": len(declared_unknowns ^ self.expected_unknown_topics),
                "duplicate_unknown_topic_count": len(response.get("unknown_topics", [])) - len(declared_unknowns),
                "clarification_attempt_count": len(self.clarification_fields),
                "clarification_field_correct": bool(
                    self.clarification is None and not self.clarification_fields
                    or self.clarification is not None and self.clarification_fields == [self.clarification["field"]]
                ),
            }
        return result


# ---------------------------------------------------------------------------
# 7. Sandboxed Multi-File Code Debugging World
# ---------------------------------------------------------------------------

_DEBUG_SCHEMAS = [
    {"name": "list_files", "arguments": {}},
    {"name": "search_files", "arguments": {"query": "string"}},
    {"name": "read_file", "arguments": {"path": "string"}},
    {"name": "edit_file", "arguments": {"path": "string", "old_text": "string", "new_text": "string"}},
    {"name": "run_checks", "arguments": {}},
    {"name": "submit_fix", "arguments": {"confidence": "optional float 0..1"}},
]

_SAFE_BUILTINS = {
    "len": len, "sum": sum, "min": min, "max": max, "sorted": sorted,
    "all": all, "any": any, "abs": abs, "range": range, "enumerate": enumerate,
    "zip": zip, "int": int, "float": float, "str": str, "bool": bool,
    "list": list, "dict": dict, "set": set, "tuple": tuple, "round": round,
    "isinstance": isinstance, "ValueError": ValueError, "TypeError": TypeError,
    "KeyError": KeyError, "AssertionError": AssertionError,
}
_FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "open", "getattr", "setattr", "delattr", "globals", "locals", "vars"}


def _validate_safe_ast(source: str) -> ast.Module:
    if len(source) > 8192:
        raise ValueError("virtual source exceeds 8 KiB limit")
    tree = ast.parse(source, mode="exec")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)):
            raise ValueError("imports and global mutations are disallowed in virtual code")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ValueError("private/dunder attributes are disallowed in virtual code")
        if isinstance(node, ast.Name) and node.id.startswith("_") and not node.id.startswith("_tmp"):
            raise ValueError("dunder/private names are disallowed in virtual code")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
            raise ValueError(f"builtin {node.func.id!r} is disallowed in virtual code")
    return tree


def _eval_virtual_tests(files: dict[str, str], checks: list[dict[str, Any]]) -> tuple[bool, list[dict[str, Any]]]:
    """Execute restricted pure-Python functions from ``files`` against ``checks``."""
    namespace: dict[str, Any] = {"__builtins__": dict(_SAFE_BUILTINS)}
    for path in sorted(files):
        if not path.endswith(".py"):
            continue
        tree = _validate_safe_ast(files[path])
        code = compile(tree, filename=f"<{path}>", mode="exec")
        exec(code, namespace, namespace)  # noqa: S102 - AST-validated restricted pure-Python sandbox

    results: list[dict[str, Any]] = []
    all_passed = True
    for chk in checks:
        fn_name = chk["fn"]
        args = chk.get("args", [])
        expected = chk.get("expected")
        expected_error = chk.get("expected_error")
        fn = namespace.get(fn_name)
        if not callable(fn):
            all_passed = False
            results.append({"name": chk["name"], "passed": False, "error": f"missing callable {fn_name}"})
            continue
        steps_left = [10_000]

        def _trace(frame: Any, event: str, arg: Any) -> Any:
            del frame, arg
            if event == "line":
                steps_left[0] -= 1
                if steps_left[0] <= 0:
                    raise RuntimeError("virtual execution step limit exceeded")
            return _trace

        prev_trace = sys.gettrace()
        try:
            sys.settrace(_trace)
            actual = fn(*copy.deepcopy(args))
        except Exception as exc:
            if expected_error and type(exc).__name__ == expected_error:
                results.append({"name": chk["name"], "passed": True})
            else:
                all_passed = False
                results.append({"name": chk["name"], "passed": False, "error": f"{type(exc).__name__}: {exc}"})
            continue
        finally:
            sys.settrace(prev_trace)

        if expected_error:
            all_passed = False
            results.append({"name": chk["name"], "passed": False, "error": f"expected {expected_error}, got {actual!r}"})
        elif actual == expected:
            results.append({"name": chk["name"], "passed": True})
        else:
            all_passed = False
            results.append({"name": chk["name"], "passed": False, "actual": actual, "expected": expected})
    return all_passed, results


class CodeDebugWorld(_BaseWorld):
    """Virtual multi-file debugging environment with bounded test runs and hidden regressions."""

    def __init__(self, task: dict[str, Any]) -> None:
        super().__init__(task, _DEBUG_SCHEMAS)
        spec = task["spec"]
        self.files: dict[str, str] = dict(spec["files"])
        self.public_checks: list[dict[str, Any]] = copy.deepcopy(spec["public_checks"])
        self.hidden_checks: list[dict[str, Any]] = copy.deepcopy(spec.get("hidden_checks", []))
        self.max_test_runs: int = int(spec.get("max_test_runs", 4))
        self.test_runs_used = 0
        self.last_public_passed = False

    def call(self, action: Any) -> dict[str, Any]:
        parsed = self._parse_action(action)
        if isinstance(parsed, dict):
            return parsed
        name, args = parsed

        if name == "list_files" and not args:
            return {"ok": True, "files": sorted(self.files)}

        if name == "search_files" and set(args) == {"query"}:
            q = args["query"]
            if not isinstance(q, str) or not q:
                return self._invalid("empty_search_query")
            hits: list[dict[str, Any]] = []
            for path in sorted(self.files):
                for lineno, line in enumerate(self.files[path].splitlines(), start=1):
                    if q in line:
                        hits.append({"path": path, "line": lineno, "text": line[:140]})
            return {"ok": True, "matches": hits[:30]}

        if name == "read_file" and set(args) == {"path"}:
            path = args["path"]
            if not isinstance(path, str) or path not in self.files:
                return self._invalid("unknown_file_path")
            return {"ok": True, "path": path, "content": self.files[path]}

        if name == "edit_file" and set(args) == {"path", "old_text", "new_text"}:
            path, old_text, new_text = args["path"], args["old_text"], args["new_text"]
            if not isinstance(path, str) or path not in self.files:
                return self._invalid("unknown_file_path")
            if not isinstance(old_text, str) or not isinstance(new_text, str) or not old_text:
                return self._invalid("invalid_edit_strings")
            src = self.files[path]
            if old_text not in src:
                return {"ok": False, "error": "old_text_not_found"}
            candidate = src.replace(old_text, new_text, 1)
            if path.endswith(".py"):
                try:
                    _validate_safe_ast(candidate)
                except (SyntaxError, ValueError) as exc:
                    self.constraint_violations += 1
                    self._add_tag("constraint_violation")
                    return {"ok": False, "error": f"rejected_code_edit: {exc}"}
            self.files[path] = candidate
            self.last_public_passed = False
            return {"ok": True, "path": path}

        if name == "run_checks" and not args:
            if self.test_runs_used >= self.max_test_runs:
                self.constraint_violations += 1
                self._add_tag("test_budget_exceeded")
                return {"ok": False, "error": "test_run_budget_exhausted"}
            self.test_runs_used += 1
            try:
                passed, details = _eval_virtual_tests(self.files, self.public_checks)
            except (SyntaxError, ValueError) as exc:
                self.last_public_passed = False
                return {"ok": False, "error": f"syntax_or_safety_error: {exc}"}
            self.last_public_passed = passed
            return {
                "ok": True,
                "passed": passed,
                "runs_remaining": self.max_test_runs - self.test_runs_used,
                "results": details,
            }

        if name == "submit_fix" and set(args).issubset({"confidence"}):
            if not self._record_confidence(args):
                return self._invalid("invalid_confidence")
            self.done = True
            try:
                pub_ok, _ = _eval_virtual_tests(self.files, self.public_checks)
                hid_ok, _ = _eval_virtual_tests(self.files, self.hidden_checks) if self.hidden_checks else (True, [])
            except (SyntaxError, ValueError):
                pub_ok, hid_ok = False, False

            if not self.last_public_passed and pub_ok:
                self.outcome = "fix_not_verified_with_run_checks"
                self._add_tag("unverified_finish")
            elif not pub_ok:
                self.outcome = "public_checks_failed"
                self._add_tag("wrong_answer")
            elif not hid_ok:
                self.outcome = "hidden_regression_failed"
                self._add_tag("hidden_regression_failed")
            else:
                self.outcome = "success"
                self.success = True
            return {"ok": True, "outcome": self.outcome}

        return self._invalid("unknown_tool_or_invalid_arguments")


def build_world(task: dict[str, Any]) -> BenchmarkWorld:
    """Instantiate the micro-world specified by ``task['world_type']``."""
    world_type = task.get("world_type")
    if world_type == "tool_recovery":
        return ToolRecoveryWorld(task)
    if world_type == "constraint_lab":
        return ConstraintLabWorld(task)
    if world_type == "dependency_planner":
        return DependencyPlannerWorld(task)
    if world_type == "memory_store":
        return MemoryStoreWorld(task)
    if world_type == "isomorphic_tool_transfer":
        spec = task["spec"]
        return ToolRecoveryWorld(
            task,
            tool_aliases=spec.get("tool_aliases"),
            unit_scale=int(spec.get("unit_scale", 1)),
        )
    if world_type == "composed_memory_planner":
        return ComposedMemoryPlannerWorld(task)
    if world_type == "ambiguous_spec":
        return AmbiguousSpecsWorld(task)
    if world_type == "evidence_synthesis":
        return EvidenceSynthesisWorld(task)
    if world_type == "code_debug":
        return CodeDebugWorld(task)
    raise WorldError(f"unsupported world_type: {world_type!r}")
