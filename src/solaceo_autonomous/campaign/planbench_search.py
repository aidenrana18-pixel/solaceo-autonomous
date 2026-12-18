"""Deterministic planning over a learned STRIPS action model (Phases 5 and 6).

The action model is the one the Solaceo arm learns in ``planbench_world.learn_model`` (preconditions,
add and delete lists over PlanBench's rendered predicates). Parameter kinds are not in the
description's predicates, so they are learned from the published actions seen in development-train
instances: a parameter may only take objects of a kind that was observed in that position.
"""
from __future__ import annotations

import heapq
import re
from itertools import count
from typing import Any

from .planbench_world import Renderer, _atom

Atom = tuple[str, ...]


def object_kind(domain: str, name: str) -> str:
    if domain == "blocksworld":
        return "block"
    if domain == "logistics":
        return name[0]
    return re.match(r"[a-z]+", name).group(0)


def observed_kinds(domain: str, render: Renderer, rows: list[dict[str, Any]]) -> dict[str, list[list[str]]]:
    """Per action, the object kinds seen in each parameter position of published actions."""
    seen: dict[str, list[set[str]]] = {}
    for row in rows:
        texts = list(row.get("prefix", [])) + list(row.get("sequence", []))
        if row.get("kind") == "transition" or (row.get("kind") == "legal" and row.get("label", {}).get("legal")):
            texts.append(row["action"])
        for text in texts:
            step = render.parse_action(text, row["objects"])
            if step is None:
                continue
            slots = seen.setdefault(step[0], [set() for _ in step[1:]])
            for slot, obj in zip(slots, step[1:], strict=False):
                slot.add(object_kind(domain, obj))
    return {name: [sorted(s) for s in slots] for name, slots in sorted(seen.items())}


def ground(model: dict[str, Any], kinds: dict[str, list[list[str]]], objects: list[str], domain: str,
           facts: set[Atom]) -> list[tuple[Atom, frozenset, frozenset, frozenset]]:
    """Every typed grounding whose preconditions all hold in ``facts`` (a relaxed reachable set)."""
    by_kind: dict[str, list[str]] = {}
    for obj in objects:
        by_kind.setdefault(object_kind(domain, obj), []).append(obj)
    by_pred: dict[str, list[Atom]] = {}
    for fact in facts:
        by_pred.setdefault(fact[0], []).append(fact)
    out = []
    for action in model["actions"]:
        params = [p.lower() for p in action["parameters"]]
        allowed = kinds.get(action["name"].lower())
        if allowed is None or len(allowed) != len(params):
            continue
        domains = {p: set(by_kind_list(by_kind, allowed[i])) for i, p in enumerate(params)}
        pre = [_template(a) for a in action["preconditions"]]

        def extend(i: int, binding: dict[str, str]):
            if i == len(pre):
                yield binding
                return
            pred, args = pre[i]
            for fact in by_pred.get(pred, []):
                if len(fact) != len(args) + 1:
                    continue
                new = dict(binding)
                ok = True
                for var, obj in zip(args, fact[1:], strict=True):
                    if var not in domains or obj not in domains[var] or new.setdefault(var, obj) != obj:
                        ok = False
                        break
                if ok:
                    yield from extend(i + 1, new)

        for binding in extend(0, {}):
            free = [p for p in params if p not in binding]
            for combo in _product([sorted(domains[p]) for p in free]):
                full = {**binding, **dict(zip(free, combo, strict=True))}
                step = (action["name"].lower(), *[full[p] for p in params])
                pre_atoms = frozenset(_atom(a, full) for a in action["preconditions"])
                adds = frozenset(_atom(a, full) for a in action["add"])
                dels = frozenset(_atom(a, full) for a in action["delete"])
                out.append((step, pre_atoms, adds, dels))
    return out


def by_kind_list(by_kind: dict[str, list[str]], kinds: list[str]) -> list[str]:
    return [o for k in kinds for o in by_kind.get(k, [])]


def _template(text: str) -> tuple[str, list[str]]:
    m = re.fullmatch(r"\s*([a-z][a-z0-9_-]*)\s*\(\s*([^)]*)\)\s*", text.strip().lower())
    if not m:
        raise ValueError(f"bad atom {text!r}")
    return m.group(1), [a.strip() for a in m.group(2).split(",") if a.strip()]


def _product(lists: list[list[str]]):
    if not lists:
        yield ()
        return
    for head in lists[0]:
        for tail in _product(lists[1:]):
            yield (head, *tail)


def reachable_actions(model, kinds, objects, domain, init: set[Atom]):
    """Relaxed reachability: ground repeatedly until no new fact appears."""
    facts = set(init)
    while True:
        actions = ground(model, kinds, objects, domain, facts)
        new = set().union(*(a[2] for a in actions)) - facts if actions else set()
        if not new:
            return actions
        facts |= new


def h_add(actions, state: frozenset, goal: frozenset) -> float:
    cost = dict.fromkeys(state, 0)
    changed = True
    while changed:
        changed = False
        for _, pre, adds, _ in actions:
            if all(p in cost for p in pre):
                c = 1 + sum(cost[p] for p in pre)
                for a in adds:
                    if cost.get(a, float("inf")) > c:
                        cost[a] = c
                        changed = True
    total = 0
    for g in goal:
        if g not in cost:
            return float("inf")
        total += cost[g]
    return total


def search(model: dict[str, Any], kinds: dict, objects: list[str], domain: str, init: set[Atom], goal: set[Atom],
           heuristic: str, node_limit: int) -> dict[str, Any]:
    """Greedy best-first search; returns a plan, or the reason none was found within the node limit."""
    actions = reachable_actions(model, kinds, objects, domain, init)
    start, target = frozenset(init), frozenset(goal)

    def h(state: frozenset) -> float:
        if heuristic == "hadd":
            return h_add(actions, state, target)
        return len(target - state)

    tie = count()
    frontier = [(h(start), next(tie), start)]
    parent: dict[frozenset, tuple[frozenset, Atom] | None] = {start: None}
    expanded = 0
    while frontier:
        score, _, state = heapq.heappop(frontier)
        if target <= state:
            plan = []
            while parent[state] is not None:
                state, step = parent[state][0], parent[state][1]
                plan.append(step)
            return {"plan": plan[::-1], "expanded": expanded}
        if score == float("inf"):
            break
        expanded += 1
        if expanded > node_limit:
            return {"error": "search_exhausted", "expanded": expanded}
        for step, pre, adds, dels in actions:
            if pre <= state:
                nxt = (state - dels) | adds
                if nxt not in parent:
                    parent[nxt] = (state, step)
                    heapq.heappush(frontier, (h(nxt), next(tie), nxt))
    return {"error": "no_plan_in_model", "expanded": expanded}
