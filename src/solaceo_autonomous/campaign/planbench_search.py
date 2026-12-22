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


def widen_kinds(kinds: dict[str, list[list[str]]]) -> dict[str, list[list[str]]]:
    """Let kinds that were seen sharing one parameter position stand in for each other everywhere.

    The training rows are few, so a kind can be missing from a position by chance: campaign 2 never saw a
    crate dropped at a distributor, although trucks drove to depots and distributors alike, and every plan
    that needed that drop was reported as impossible."""
    groups: list[set[str]] = []
    for slots in kinds.values():
        for slot in slots:
            merged = set(slot)
            rest = []
            for group in groups:
                if group & merged:
                    merged |= group
                else:
                    rest.append(group)
            groups = [*rest, merged]
    return {name: [sorted(set(slot).union(*(g for g in groups if g & set(slot)))) for slot in slots]
            for name, slots in kinds.items()}


class _Relaxed:
    """Additive relaxed-plan heuristic over a fixed set of grounded actions (cheapest-first propagation)."""

    def __init__(self, actions):
        self.pre_count = [len(a[1]) for a in actions]
        self.adds = [tuple(a[2]) for a in actions]
        self.needs: dict[Atom, list[int]] = {}
        for i, action in enumerate(actions):
            for atom in action[1]:
                self.needs.setdefault(atom, []).append(i)
        self.free = [i for i, n in enumerate(self.pre_count) if n == 0]

    def cost(self, state: frozenset, goal: frozenset) -> float:
        best: dict[Atom, int] = dict.fromkeys(state, 0)
        for i in self.free:
            for atom in self.adds[i]:
                best.setdefault(atom, 1)
        missing = list(self.pre_count)
        total = [1] * len(missing)
        unmet = set(goal)
        answer = 0
        queue = [(c, atom) for atom, c in best.items()]
        heapq.heapify(queue)
        settled: set[Atom] = set()
        while queue and unmet:
            c, atom = heapq.heappop(queue)
            if atom in settled:
                continue
            settled.add(atom)
            if atom in unmet:
                unmet.discard(atom)
                answer += c
            for i in self.needs.get(atom, ()):
                missing[i] -= 1
                total[i] += c
                if missing[i] == 0:
                    for new in self.adds[i]:
                        if best.get(new, float("inf")) > total[i]:
                            best[new] = total[i]
                            heapq.heappush(queue, (total[i], new))
        return float("inf") if unmet else answer


def h_add(actions, state: frozenset, goal: frozenset) -> float:
    return _Relaxed(actions).cost(state, goal)


def search(model: dict[str, Any], kinds: dict, objects: list[str], domain: str, init: set[Atom], goal: set[Atom],
           heuristic: str, node_limit: int) -> dict[str, Any]:
    """Greedy best-first search; returns a plan, or the reason none was found within the node limit."""
    actions = reachable_actions(model, kinds, objects, domain, init)
    return best_first(actions, init, goal, heuristic, node_limit)


def best_first(actions, init: set[Atom], goal: set[Atom], heuristic: str, node_limit: int) -> dict[str, Any]:
    start, target = frozenset(init), frozenset(goal)
    relaxed = _Relaxed(actions)

    def h(state: frozenset) -> float:
        if heuristic == "hadd":
            return relaxed.cost(state, target)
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


def compatible_facts(actions, init: set[Atom]) -> tuple[dict[Atom, int], dict[Atom, int]]:
    """Which facts may ever hold together (pairwise reachability, the h2 mutex test), as bit masks.

    Returns each reachable fact's bit position and, by fact, the mask of facts it can hold together with."""
    bit: dict[Atom, int] = {}
    for fact in [*sorted(init), *sorted(set().union(*(a[1] | a[2] | a[3] for a in actions)) - init)]:
        bit[fact] = len(bit)
    start = sum(1 << bit[f] for f in init)
    mask = [start if f in init else 0 for f in bit]
    rows = [([bit[p] for p in pre], sum(1 << bit[p] for p in pre), [bit[x] for x in adds],
             sum(1 << bit[x] for x in adds), ~sum(1 << bit[x] for x in dels)) for _, pre, adds, dels in actions]
    everything = (1 << len(bit)) - 1
    changed = True
    while changed:
        changed = False
        for pre, pre_mask, adds, add_mask, keep in rows:
            beside = everything
            for p in pre:
                beside &= mask[p]
            if pre_mask & ~beside:
                continue  # two preconditions can never hold together (as far as is known yet)
            if not pre:
                beside = sum(1 << i for i, m in enumerate(mask) if m)
            beside = (beside & keep) | add_mask
            for x in adds:
                fresh = beside & ~mask[x]
                if not fresh:
                    continue
                changed = True
                mask[x] |= fresh
                while fresh:
                    low = fresh & -fresh
                    mask[low.bit_length() - 1] |= 1 << x
                    fresh ^= low
    return bit, {f: mask[i] for f, i in bit.items()}


def goal_order(actions, init: set[Atom], goal: set[Atom]) -> dict[Atom, set[Atom]]:
    """For each goal fact, the goal facts to reach before it.

    ``b`` must come before ``a`` when, with ``a`` holding, nothing leads to ``b`` without undoing ``a``
    (the reasonable orders of Koehler and Hoffmann, 2000): a tower has to be built from the bottom."""
    bit, beside = compatible_facts(actions, init)
    rows = [(a, sum(1 << bit[p] for p in a[1]), sum(1 << bit[x] for x in a[2])) for a in actions]
    before: dict[Atom, set[Atom]] = {}
    for a in goal:
        have = beside.get(a, 0)
        for other in goal - {a}:
            have &= ~(1 << bit[other]) if other in bit else -1
        usable = [(pre, adds) for x, pre, adds in rows if a not in x[3]]
        grew = True
        while grew:
            grew = False
            for pre, adds in usable:
                if not pre & ~have and adds & ~have:
                    have |= adds
                    grew = True
        before[a] = {b for b in goal - {a} if b not in bit or not have >> bit[b] & 1}
    return before


def staged(actions, init: set[Atom], goal: set[Atom], heuristic: str, node_limit: int) -> dict[str, Any]:
    """Break the goal into stages: reach one more goal fact at a time while keeping those already reached.

    Each stage ends in a checked state (every goal fact so far holds), so a long task becomes several short
    searches. The nearest remaining fact comes first. A stage may undo earlier facts on the way as long as
    they hold again at its end."""
    state, plan, expanded = frozenset(init), [], 0
    relaxed = _Relaxed(actions)
    effects = {a[0]: a for a in actions}
    before = goal_order(actions, init, goal)
    while not goal <= state:
        unmet = goal - state
        # Facts reached too early will have to be undone, so they are not protected and not aimed for yet.
        kept, grew = goal & state, True
        while grew:
            early = {g for g in kept if before[g] - kept}
            kept, grew = kept - early, bool(early)
        ready = {g for g in unmet if before[g] <= kept} or unmet
        order = sorted((relaxed.cost(state, kept | {g}), g) for g in ready)
        found = {"error": "no_plan_in_model"}
        for estimate, fact in order:
            if estimate == float("inf"):
                return {"error": "no_plan_in_model", "expanded": expanded}
            left = node_limit - expanded
            if left <= 0:
                return {"error": "search_exhausted", "expanded": expanded}
            # A fair share for this fact; another fact may be easier to reach first.
            found = best_first(actions, set(state), kept | {fact}, heuristic, max(1, left // (len(goal - state) + 1)))
            expanded += found["expanded"]
            if "plan" in found:
                break
        if "plan" not in found:
            return {"error": found["error"], "expanded": expanded}
        for step in found["plan"]:
            _, _, adds, dels = effects[step]
            state = (state - dels) | adds
        plan += found["plan"]
    return {"plan": plan, "expanded": expanded}


def simplify(actions, init: set[Atom], goal: set[Atom], plan: list[Atom]) -> list[Atom]:
    """Drop steps the goal does not need, together with the later steps that only depended on them."""
    effects = {a[0]: a for a in actions}
    i = 0
    while i < len(plan):
        state, kept = set(init), []
        for j, step in enumerate(plan):
            _, pre, adds, dels = effects[step]
            if j == i or not pre <= state:
                continue
            state = (state - dels) | adds
            kept.append(step)
        if goal <= state:
            plan = kept
        else:
            i += 1
    return plan


def solve_grounded(actions, init: set[Atom], goal: set[Atom], node_limit: int = 5_000,
                   heuristic: str = "hadd") -> dict[str, Any]:
    """Plan with grounded actions ``(step, preconditions, adds, deletes)``: in stages first, then as one search.

    A staged plan is compared with a whole-goal search of the same size and the shorter one is kept.
    ``no_plan_in_model`` is proof that these actions cannot reach the goal; ``search_exhausted`` is not."""
    actions = sorted(((step, frozenset(pre), frozenset(adds), frozenset(dels)) for step, pre, adds, dels in actions),
                     key=lambda a: a[0])  # sorted: the same plan on every run
    init, goal = set(init), set(goal)
    found = staged(actions, init, goal, heuristic, max(1, node_limit // 2))
    expanded = found["expanded"]
    limit = max(100, expanded) if "plan" in found else node_limit
    whole = best_first(actions, init, goal, heuristic, max(1, min(limit, node_limit - expanded)))
    plans = [{**f, "plan": simplify(actions, init, goal, f["plan"])} for f in (found, whole) if "plan" in f]
    if not plans:
        return {"error": whole["error"], "expanded": expanded + whole["expanded"]}
    best = min(plans, key=lambda f: len(f["plan"]))
    return {"plan": best["plan"], "expanded": expanded + whole["expanded"]}


def solve(model: dict[str, Any], kinds: dict, objects: list[str], domain: str, init: set[Atom], goal: set[Atom],
          heuristic: str = "hadd", node_limit: int = 5_000) -> dict[str, Any]:
    """Plan with a learned model. Kinds seen in training are tried first and widened only if they give no plan."""
    found = {"error": "no_plan_in_model", "expanded": 0}
    expanded = 0
    wide = widen_kinds(kinds)
    for allowed in (kinds, wide) if wide != kinds else (kinds,):
        if expanded >= node_limit:
            break
        found = solve_grounded(reachable_actions(model, allowed, objects, domain, init), init, goal,
                               node_limit - expanded, heuristic)
        expanded += found["expanded"]
        if "plan" in found:
            break
    return {**found, "expanded": expanded}
