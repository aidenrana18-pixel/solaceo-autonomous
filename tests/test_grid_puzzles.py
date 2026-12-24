"""The model-free puzzle solver: fixed views, learned cell rules, growth rules, and staying silent."""
from __future__ import annotations

import random

import pytest

from solaceo_autonomous import grid_puzzles as gp


def _grids(n: int, h: int = 5, w: int = 6, fill: float = 0.35, colours=(1, 2, 3), seed: int = 0):
    rng = random.Random(seed)
    return [[[rng.choice(colours) if rng.random() < fill else 0 for _ in range(w)] for _ in range(h)] for _ in range(n)]


def _solve(rule, grids, n_train: int = 3, **kw):
    found = gp.solve([{"input": g, "output": rule(g)} for g in grids[:n_train]], grids[n_train:], **kw)
    return found, [rule(g) for g in grids[n_train:]]


def _fall(g):
    cols = [[v for v in c if v] for c in zip(*g, strict=True)]
    cols = [[0] * (len(g) - len(c)) + c for c in cols]
    return [list(r) for r in zip(*cols, strict=True)]


@pytest.mark.parametrize("rule", [
    lambda g: [r[::-1] for r in g],
    lambda g: [list(r) for r in zip(*g, strict=True)],
    lambda g: [[v for v in r for _ in range(2)] for r in g for _ in range(2)],
    lambda g: [r + r[::-1] for r in g] + [r + r[::-1] for r in g][::-1],
    lambda g: [[{1: 4, 2: 5}.get(v, v) for v in r] for r in g],
    _fall,
    lambda g: [[v or 7 for v in r] for r in _fall(g)],
])
def test_view_rules(rule):
    found, answers = _solve(rule, _grids(5))
    assert found.trusted and [found.attempts(i)[0] for i in range(2)] == answers


def test_panels_combine_by_a_learned_rule():
    def both(g):
        return [[8 if a and b else 0 for a, b in zip(r[:3], r[4:], strict=True)] for r in g]
    grids = [[r[:3] + [5] + r[3:] for r in g] for g in _grids(5, fill=0.5, colours=(1,))]
    found, answers = _solve(both, grids)
    assert found.trusted and [found.attempts(i)[0] for i in range(2)] == answers
    assert found.rules[0].agreement is not None


def test_objects_recoloured_by_size():
    def grid(sizes):
        g = [[0] * 9 for _ in range(7)]
        for k, n in enumerate(sizes):
            for i in range(n):
                g[1 + 2 * k][1 + i] = 5
        return g

    def rule(g):
        longest = max(sum(map(bool, r)) for r in g)
        return [[(1 if sum(map(bool, r)) == longest else 2) if v else 0 for v in r] for r in g]
    found, answers = _solve(rule, [grid(s) for s in ((2, 5, 3), (6, 1, 4), (3, 4, 7), (5, 7, 2), (1, 2, 6))])
    assert found.solved and [found.attempts(i)[0] for i in range(2)] == answers


def test_growth_rule_extends_a_diagonal_to_any_length():
    def rule(g):
        out = [r[:] for r in g]
        for r in range(1, len(g)):
            for c in range(1, len(g[0])):
                if out[r - 1][c - 1]:
                    out[r][c] = out[r - 1][c - 1]
        return out

    def dot(h, w, r, c, v):
        g = [[0] * w for _ in range(h)]
        g[r][c] = v
        return g
    grids = [dot(6, 6, 0, 1, 3), dot(7, 5, 2, 0, 2), dot(5, 8, 1, 2, 4), dot(12, 12, 1, 1, 6)]
    found, answers = _solve(rule, grids)
    assert found.attempts(0)[0] == answers[0]


def test_stamp_around_marked_cells():
    def rule(g):
        out = [r[:] for r in g]
        for r, row in enumerate(g):
            for c, v in enumerate(row):
                for a, b in ((-1, -1), (-1, 1), (1, -1), (1, 1)) if v == 2 else ():
                    out[r + a][c + b] = 4
        return out
    grids = []
    for spots in ([(2, 2)], [(4, 6)], [(1, 1), (5, 5)], [(6, 1), (2, 6)]):
        g = [[0] * 8 for _ in range(8)]
        for r, c in spots:
            g[r][c] = 2
        grids.append(g)
    stamp = gp._stamp([gp.freeze(g) for g in grids], [gp.freeze(rule(g)) for g in grids[:3]], [0] * 4)
    assert stamp is not None and stamp.outputs == (gp.freeze(rule(grids[3])),)


def test_every_rule_reproduces_the_demonstrations_or_nothing_is_said():
    rng = random.Random(9)
    noise = [[[rng.randrange(10) for _ in range(4)] for _ in range(4)] for _ in range(8)]
    found = gp.solve([{"input": a, "output": b} for a, b in zip(noise[:3], noise[3:6], strict=True)], noise[6:])
    assert not found.trusted  # random outputs have no rule worth trusting
    assert not gp.solve([{"input": [[1, 2]], "output": [[3, 1, 4]]}, {"input": [[1, 2]], "output": [[1, 5, 9]]}],
                        [[[2, 1]]]).solved  # contradictory demonstrations
    assert not gp.solve([], [[[1]]]).solved
    assert not gp.solve([{"input": [[0] * 31], "output": [[1]]}], [[[1]]]).solved


def test_attempts_are_distinct_and_deterministic():
    grids = _grids(4, seed=3)
    first, _ = _solve(lambda g: g[::-1], grids)
    again, _ = _solve(lambda g: g[::-1], grids)
    assert first == again
    tries = first.attempts(0)
    assert 1 <= len(tries) <= gp.ATTEMPTS and all(tries.count(t) == 1 for t in tries)
    assert gp.Solution().attempts(0) == [] and not gp.Solution().trusted
    doubtful = gp.Rule("x", 3.0, (((1,),),), agreement=0.0)
    assert not doubtful.trusted and doubtful.rank == 3.0 + gp.DOUBT


@pytest.mark.parametrize("step", gp.STEPS, ids=lambda s: s.name)
def test_every_step_returns_a_rectangle_or_declines(step):
    framed = [[0] * 9 for _ in range(9)]
    for i in range(1, 7):
        framed[1][i] = framed[6][i] = framed[i][1] = framed[i][6] = 3
    framed[3][3] = 4
    panes = [[5 if r == 3 or c == 3 else (r * c) % 3 for c in range(7)] for r in range(7)]
    for g in (*_grids(3, 6, 6), framed, panes, [[0, 0], [0, 0]], [[1]], [[1, 2, 1, 2, 1, 2]] * 2):
        before = gp.freeze(g)
        out = step.fn(before, 0)
        if out:
            assert all(len(r) == len(out[0]) for r in out) and all(0 <= v <= 9 for r in out for v in r)
