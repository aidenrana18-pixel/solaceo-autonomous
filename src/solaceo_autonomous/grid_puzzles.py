"""Solve grid puzzles (ARC format) from their demonstrations alone, with no model.

A puzzle shows a few input grids with their output grids; one hidden rule maps each to the other.
``solve`` searches for rules that reproduce *every* demonstration and applies them to the test
inputs. It returns nothing for a puzzle it cannot explain, instead of guessing.

The search has two levels:

1. **Views.** Whole-grid steps (crop to an object, split along separator lines, mirror, tile, fill
   by symmetry, let things fall, ...) are chained up to ``DEPTH`` deep. A view that already equals
   the outputs, possibly after a fixed colour swap, is a rule.
2. **Learned cell rules.** Where views have the output's shape, a short decision list is learned:
   "if <test> then <colour source>", over facts about each cell (its object, its row and column,
   what lies in each direction, its mirror images). It must fit every demonstration cell.

Rules are ranked by description length, and the two attempts are the two shortest rules whose test
outputs differ. ``agreement`` reports how a learned rule fares when it is re-learned without each
demonstration in turn, a free signal of how far to trust it.

Standard library only, deterministic (work is bounded by counts, never by the clock).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, NamedTuple

Grid = tuple[tuple[int, ...], ...]
Cell = tuple[int, int]
MAX_SIDE = 30
DEPTH = 2
ATTEMPTS = 2
DOUBT = 4.0  # how much an unconfirmed rule is held back in the ranking
TRUST = 0.5
GROWTH_CELLS = 4000  # larger puzzles skip the slower growth rules
D4 = ((0, 1), (1, 0), (0, -1), (-1, 0))
D8 = (*D4, (1, 1), (1, -1), (-1, 1), (-1, -1))
DIR_NAMES = dict(zip(D8, ("right", "down", "left", "up", "down-right", "down-left", "up-right", "up-left"), strict=True))


@dataclass(frozen=True)
class Rule:
    """One rule that reproduces every demonstration, with its output for each test input."""
    name: str
    cost: float
    outputs: tuple[Grid, ...]
    agreement: float | None = None  # learned rules: share of demonstrations predicted when left out

    @property
    def rank(self) -> float:
        return self.cost + (0.0 if self.agreement is None else DOUBT * (1 - self.agreement))

    @property
    def trusted(self) -> bool:
        """Fixed views, and learned rules that predict at least half of the demonstrations when left out."""
        return self.agreement is None or self.agreement >= TRUST


@dataclass
class Solution:
    rules: list[Rule] = field(default_factory=list)  # best first, distinct test outputs

    @property
    def solved(self) -> bool:
        return bool(self.rules)

    @property
    def trusted(self) -> bool:
        return self.solved and self.rules[0].trusted

    def attempts(self, index: int, limit: int = ATTEMPTS) -> list[list[list[int]]]:
        """Up to ``limit`` distinct guesses for one test input."""
        out: list[list[list[int]]] = []
        for rule in self.rules:
            grid = [list(r) for r in rule.outputs[index]]
            if grid not in out:
                out.append(grid)
            if len(out) == limit:
                break
        return out


# ------------------------------------------------------------------------------ grid basics
def freeze(grid: Sequence[Sequence[int]]) -> Grid:
    return tuple(tuple(r) for r in grid)


def _shape(g: Grid) -> tuple[int, int]:
    return len(g), len(g[0])


def _ok(g: Any) -> bool:
    return bool(g) and bool(g[0]) and len(g) <= MAX_SIDE and len(g[0]) <= MAX_SIDE


def flip_h(g: Grid) -> Grid:
    return tuple(r[::-1] for r in g)


def flip_v(g: Grid) -> Grid:
    return g[::-1]


def transpose(g: Grid) -> Grid:
    return tuple(zip(*g, strict=True))


def rot180(g: Grid) -> Grid:
    return flip_h(g[::-1])


def rot90(g: Grid) -> Grid:
    return transpose(g[::-1])


def rot270(g: Grid) -> Grid:
    return transpose(g)[::-1]


def anti_transpose(g: Grid) -> Grid:
    return rot180(transpose(g))


def _crop(g: Grid, r0: int, c0: int, r1: int, c1: int) -> Grid:
    return tuple(r[c0:c1 + 1] for r in g[r0:r1 + 1])


def _hcat(*gs: Grid) -> Grid:
    return tuple(sum(rows, ()) for rows in zip(*gs, strict=True))


def _vcat(*gs: Grid) -> Grid:
    return sum(gs, ())


def _map(g: Grid, fn: Callable[[int], int]) -> Grid:
    return tuple(tuple(fn(v) for v in r) for r in g)


class Obj(NamedTuple):
    cells: tuple[Cell, ...]
    r0: int
    c0: int
    r1: int
    c1: int
    colour: int  # most common colour
    colours: int  # number of distinct colours

    @property
    def h(self) -> int:
        return self.r1 - self.r0 + 1

    @property
    def w(self) -> int:
        return self.c1 - self.c0 + 1


@lru_cache(maxsize=4096)
def objects(g: Grid, bg: int, diagonal: bool, one_colour: bool) -> tuple[Obj, ...]:
    h, w = _shape(g)
    seen = [[False] * w for _ in range(h)]
    dirs = D8 if diagonal else D4
    out = []
    for r in range(h):
        for c in range(w):
            if seen[r][c] or g[r][c] == bg:
                continue
            seen[r][c] = True
            stack, cells = [(r, c)], []
            while stack:
                y, x = stack.pop()
                cells.append((y, x))
                for dy, dx in dirs:
                    ny, nx = y + dy, x + dx
                    if (0 <= ny < h and 0 <= nx < w and not seen[ny][nx] and g[ny][nx] != bg
                            and (not one_colour or g[ny][nx] == g[r][c])):
                        seen[ny][nx] = True
                        stack.append((ny, nx))
            cells.sort()
            counts = Counter(g[y][x] for y, x in cells)
            cols = [x for _, x in cells]
            out.append(Obj(tuple(cells), cells[0][0], min(cols), cells[-1][0], max(cols),
                           min(counts, key=lambda k: (-counts[k], k)), len(counts)))
    return tuple(out)


def _colours_ranked(g: Grid, bg: int) -> list[int]:
    counts = Counter(v for r in g for v in r if v != bg)
    return sorted(counts, key=lambda k: (-counts[k], k))


@lru_cache(maxsize=4096)
def _norm(o: Obj) -> frozenset[Cell]:
    return frozenset((r - o.r0, c - o.c0) for r, c in o.cells)


def _enclosed(g: Grid, bg: int, diagonal: bool) -> list[list[bool]]:
    """Background cells that cannot reach the border."""
    h, w = _shape(g)
    out = [[g[r][c] == bg for c in range(w)] for r in range(h)]
    stack = [(r, c) for r in range(h) for c in range(w) if out[r][c] and (r in (0, h - 1) or c in (0, w - 1))]
    for r, c in stack:
        out[r][c] = False
    while stack:
        r, c = stack.pop()
        for dr, dc in (D8 if diagonal else D4):
            y, x = r + dr, c + dc
            if 0 <= y < h and 0 <= x < w and out[y][x]:
                out[y][x] = False
                stack.append((y, x))
    return out


# ------------------------------------------------------------------------------------- views
class Step(NamedTuple):
    name: str
    cost: float
    fn: Callable[[Grid, int], Grid | None]


def _bbox_of(g: Grid, keep: Callable[[int], bool]) -> Grid | None:
    cells = [(r, c) for r, row in enumerate(g) for c, v in enumerate(row) if keep(v)]
    if not cells:
        return None
    cs = [c for _, c in cells]
    return _crop(g, cells[0][0], min(cs), cells[-1][0], max(cs))


def _dedupe_lines(g: Grid) -> Grid:
    rows = tuple(r for i, r in enumerate(g) if i == 0 or r != g[i - 1])
    cols = transpose(rows)
    return transpose(tuple(c for i, c in enumerate(cols) if i == 0 or c != cols[i - 1]))


def _drop_background_lines(g: Grid, bg: int) -> Grid | None:
    rows = tuple(r for r in g if any(v != bg for v in r))
    if not rows:
        return None
    return transpose(tuple(c for c in transpose(rows) if any(v != bg for v in c)))


def _separators(g: Grid) -> tuple[int, list[int], list[int]] | None:
    """The colour whose full rows/columns cut the grid into panels."""
    h, w = _shape(g)
    cols = transpose(g)
    best = None
    for colour in sorted({v for r in g for v in r}):
        rs = [i for i, r in enumerate(g) if all(v == colour for v in r)]
        cs = [i for i, c in enumerate(cols) if all(v == colour for v in c)]
        if not rs and not cs:
            continue
        panels = _cuts(rs, h), _cuts(cs, w)
        n = len(panels[0]) * len(panels[1])
        if n < 2:
            continue
        sizes = {(b - a, d - c) for a, b in panels[0] for c, d in panels[1]}
        key = (len(sizes) > 1, colour == 0, n)
        if best is None or key < best[0]:
            best = (key, colour, rs, cs)
    return None if best is None else best[1:]


def _cuts(lines: list[int], n: int) -> list[tuple[int, int]]:
    out, start = [], 0
    for i in [*lines, n]:
        if i > start:
            out.append((start, i))
        start = i + 1
    return out


def panels(g: Grid) -> tuple[list[list[Grid]], int] | None:
    found = _separators(g)
    if found is None:
        return None
    colour, rs, cs = found
    h, w = _shape(g)
    return [[_crop(g, a, c, b - 1, d - 1) for c, d in _cuts(cs, w)] for a, b in _cuts(rs, h)], colour


def _panel(i: int) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        found = panels(g)
        if found is None:
            return None
        flat = [p for row in found[0] for p in row]
        return flat[i] if -len(flat) <= i < len(flat) else None
    return fn


def _pick_panel(key: Callable[[Grid, int, list[Grid]], Any]) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        found = panels(g)
        if found is None:
            return None
        return _unique_best([p for row in found[0] for p in row], lambda p, all_: key(p, bg, all_))
    return fn


def _unique_best(items: list[Any], key: Callable[[Any, list[Any]], Any]) -> Any:
    if not items:
        return None
    scored = [(key(x, items), x) for x in items]
    top = max(s for s, _ in scored)
    best = [x for s, x in scored if s == top]
    return best[0] if len(best) == 1 or all(b == best[0] for b in best) else None


def _panel_summary(fn: Callable[[Grid, int], int]) -> Callable[[Grid, int], Grid | None]:
    def step(g: Grid, bg: int) -> Grid | None:
        found = panels(g)
        if found is None:
            return None
        inner = found[1] if any(found[1] == v for row in found[0] for p in row for r in p for v in r) else bg
        return tuple(tuple(fn(p, bg if bg != found[1] else inner) for p in row) for row in found[0])
    return step


def _majority(g: Grid, bg: int) -> int:
    counts = Counter(v for r in g for v in r)
    return min(counts, key=lambda k: (-counts[k], k))


def _any_colour(g: Grid, bg: int) -> int:
    ranked = _colours_ranked(g, bg)
    return ranked[0] if ranked else bg


def _nonbg(g: Grid, bg: int) -> int:
    return sum(v != bg for r in g for v in r)


OBJECT_KEYS: dict[str, Callable[[Obj, Sequence[Obj], Grid, int], Any]] = {
    "largest": lambda o, a, g, bg: len(o.cells),
    "smallest": lambda o, a, g, bg: -len(o.cells),
    "widest-box": lambda o, a, g, bg: o.h * o.w,
    "smallest-box": lambda o, a, g, bg: -o.h * o.w,
    "most-colours": lambda o, a, g, bg: o.colours,
    "topmost": lambda o, a, g, bg: -o.r0,
    "bottommost": lambda o, a, g, bg: o.r1,
    "leftmost": lambda o, a, g, bg: -o.c0,
    "rightmost": lambda o, a, g, bg: o.c1,
    "commonest-shape": lambda o, a, g, bg: sum(_norm(x) == _norm(o) for x in a),
    "rarest-shape": lambda o, a, g, bg: -sum(_norm(x) == _norm(o) for x in a),
    "commonest-look": lambda o, a, g, bg: sum(_look(x, g) == _look(o, g) for x in a),
    "rarest-look": lambda o, a, g, bg: -sum(_look(x, g) == _look(o, g) for x in a),
    "rarest-colour": lambda o, a, g, bg: -sum(x.colour == o.colour for x in a),
    "commonest-colour": lambda o, a, g, bg: sum(x.colour == o.colour for x in a),
    "most-minority-cells": lambda o, a, g, bg: sum(g[r][c] != o.colour for r, c in o.cells),
    "fewest-minority-cells": lambda o, a, g, bg: -sum(g[r][c] != o.colour for r, c in o.cells),
    "symmetric": lambda o, a, g, bg: _symmetries(_crop(g, o.r0, o.c0, o.r1, o.c1)) > 0,
    "asymmetric": lambda o, a, g, bg: _symmetries(_crop(g, o.r0, o.c0, o.r1, o.c1)) == 0,
    "most-holes": lambda o, a, g, bg: _holes(o),
    "fullest": lambda o, a, g, bg: len(o.cells) / (o.h * o.w),
    "emptiest": lambda o, a, g, bg: -len(o.cells) / (o.h * o.w),
}


@lru_cache(maxsize=4096)
def _look(o: Obj, g: Grid) -> frozenset[tuple[int, int, int]]:
    return frozenset((r - o.r0, c - o.c0, g[r][c]) for r, c in o.cells)


def _symmetries(g: Grid) -> int:
    return (g == flip_h(g)) + (g == flip_v(g))


@lru_cache(maxsize=4096)
def _holes(o: Obj) -> int:
    cells = set(_norm(o))
    g = tuple(tuple(1 if (r, c) in cells else 0 for c in range(o.w)) for r in range(o.h))
    inside = _enclosed(g, 0, False)
    holes = tuple(tuple(1 if v else 0 for v in r) for r in inside)
    return len(objects(holes, 0, False, True))


def _object_crop(key: str, diagonal: bool, one_colour: bool, clean: bool) -> Callable[[Grid, int], Grid | None]:
    score = OBJECT_KEYS[key]

    def fn(g: Grid, bg: int) -> Grid | None:
        objs = objects(g, bg, diagonal, one_colour)
        if not objs or len(objs) > 60:
            return None
        scored = [(score(o, objs, g, bg), o) for o in objs]
        top = max(s for s, _ in scored)
        best = [o for s, o in scored if s == top]
        if len(best) > 1 and any(_look(o, g) != _look(best[0], g) for o in best):
            return None
        o = best[0]
        if not clean:
            return _crop(g, o.r0, o.c0, o.r1, o.c1)
        cells = set(o.cells)
        return tuple(tuple(g[r][c] if (r, c) in cells else bg for c in range(o.c0, o.c1 + 1))
                     for r in range(o.r0, o.r1 + 1))
    return fn


def _keep_objects(want: Callable[[Obj, Sequence[Obj], Grid], bool], diagonal: bool, one_colour: bool
                  ) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        objs = objects(g, bg, diagonal, one_colour)
        cells = {rc for o in objs if want(o, objs, g) for rc in o.cells}
        return tuple(tuple(v if (r, c) in cells else bg for c, v in enumerate(row)) for r, row in enumerate(g))
    return fn


def _fall_cells(g: Grid, bg: int) -> Grid:
    cols = []
    for col in transpose(g):
        kept = tuple(v for v in col if v != bg)
        cols.append((bg,) * (len(col) - len(kept)) + kept)
    return transpose(tuple(cols))


def _fall_objects(g: Grid, bg: int) -> Grid:
    """Each object drops as one piece until it lands on the floor or on another object."""
    h, w = _shape(g)
    out = [[bg] * w for _ in range(h)]
    for o in sorted(objects(g, bg, True, False), key=lambda o: -o.r1):
        cells, drop = set(o.cells), 0
        while all(r + drop + 1 < h and ((r + drop + 1, c) in cells or out[r + drop + 1][c] == bg) for r, c in o.cells):
            drop += 1
            if any(out[r + drop][c] != bg for r, c in o.cells):
                drop -= 1
                break
        for r, c in o.cells:
            out[r + drop][c] = g[r][c]
    return freeze(out)


def _turned(fn: Callable[[Grid, int], Grid | None], turn: Callable[[Grid], Grid], back: Callable[[Grid], Grid]
            ) -> Callable[[Grid, int], Grid | None]:
    def step(g: Grid, bg: int) -> Grid | None:
        out = fn(turn(g), bg)
        return None if out is None else back(out)
    return step


TURNS: tuple[tuple[str, Callable[[Grid], Grid], Callable[[Grid], Grid]], ...] = (
    ("down", lambda g: g, lambda g: g), ("up", flip_v, flip_v),
    ("right", transpose, transpose), ("left", rot90, rot270))


def _fill_symmetric(g: Grid, bg: int) -> Grid | None:
    """Repair a masked patch from the grid's best mirror symmetry (any axis position)."""
    h, w = _shape(g)
    best: tuple[int, Grid] | None = None
    for hole in sorted({v for r in g for v in r}):
        holes = [(r, c) for r in range(h) for c in range(w) if g[r][c] == hole]
        if len(holes) > h * w // 2:
            continue
        maps: list[Callable[[int, int], Cell]] = []
        for a in range(w - 1 - w // 4, w + w // 4):
            if _mirror_ok(g, hole, lambda r, c, a=a: (r, a - c)):
                maps.append(lambda r, c, a=a: (r, a - c))
                break
        for a in range(h - 1 - h // 4, h + h // 4):
            if _mirror_ok(g, hole, lambda r, c, a=a: (a - r, c)):
                maps.append(lambda r, c, a=a: (a - r, c))
                break
        if h == w and _mirror_ok(g, hole, lambda r, c: (c, r)):
            maps.append(lambda r, c: (c, r))
        filled = _repair(g, hole, holes, maps)
        if filled is not None and (best is None or len(holes) < best[0]):
            best = (len(holes), filled)
    return None if best is None else best[1]


def _mirror_ok(g: Grid, hole: int, at: Callable[[int, int], Cell]) -> bool:
    h, w = _shape(g)
    seen = 0
    for r in range(h):
        for c in range(w):
            y, x = at(r, c)
            if 0 <= y < h and 0 <= x < w and g[r][c] != hole and g[y][x] != hole and (y, x) != (r, c):
                if g[r][c] != g[y][x]:
                    return False
                seen += 1
    return seen * 2 > h * w


def _repair(g: Grid, hole: int, holes: list[Cell], maps: list[Callable[[int, int], Cell]]) -> Grid | None:
    if not maps or not holes:
        return None
    h, w = _shape(g)
    out = [list(r) for r in g]
    left = holes
    for _ in range(4):
        rest = []
        for r, c in left:
            for at in maps:
                y, x = at(r, c)
                if 0 <= y < h and 0 <= x < w and out[y][x] != hole:
                    out[r][c] = out[y][x]
                    break
            else:
                rest.append((r, c))
        if len(rest) == len(left):
            break
        left = rest
    return None if left else freeze(out)


def _fill_periodic(g: Grid, bg: int) -> Grid | None:
    """Repair a masked patch from the smallest repeating tile."""
    h, w = _shape(g)
    for hole in sorted({v for r in g for v in r}):
        total = sum(v == hole for r in g for v in r)
        if total > h * w * 0.6:
            continue
        for area, ph, pw in sorted((a * b, a, b) for a in range(1, h + 1) for b in range(1, w + 1)):
            if area * 2 > h * w or area == 1:
                continue
            tile: dict[Cell, int] = {}
            if (all(tile.setdefault((r % ph, c % pw), v) == v for r, row in enumerate(g) for c, v in enumerate(row)
                    if v != hole) and len(tile) == area):
                return tuple(tuple(tile[r % ph, c % pw] for c in range(w)) for r in range(h))
    return None


def _overlay_mirrors(maps: Sequence[Callable[[Grid], Grid]]) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        out = g
        for m in maps:
            other = m(out)
            if _shape(other) != _shape(out):
                return None
            out = tuple(tuple(a if a != bg else b for a, b in zip(x, y, strict=True))
                        for x, y in zip(out, other, strict=True))
        return out
    return fn


def _box_symmetric(g: Grid, bg: int) -> Grid | None:
    """Mirror the drawing inside its own bounding box, both ways."""
    cells = [(r, c) for r, row in enumerate(g) for c, v in enumerate(row) if v != bg]
    if not cells:
        return None
    r0, r1 = cells[0][0], cells[-1][0]
    c0, c1 = min(c for _, c in cells), max(c for _, c in cells)
    if r1 - r0 != c1 - c0:
        return None
    box = _overlay_mirrors((flip_h, flip_v, transpose))(_crop(g, r0, c0, r1, c1), bg)
    if box is None:
        return None
    return tuple(tuple(box[r - r0][c - c0] if r0 <= r <= r1 and c0 <= c <= c1 else v for c, v in enumerate(row))
                 for r, row in enumerate(g))


def _upscale(ky: int, kx: int) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        if len(g) * ky > MAX_SIDE or len(g[0]) * kx > MAX_SIDE:
            return None
        return tuple(tuple(v for v in r for _ in range(kx)) for r in g for _ in range(ky))
    return fn


def _downscale(g: Grid, bg: int) -> Grid | None:
    h, w = _shape(g)
    for k in range(min(h, w), 1, -1):
        if h % k == 0 and w % k == 0 and all(g[r][c] == g[r - r % k][c - c % k] for r in range(h) for c in range(w)):
            return tuple(tuple(g[r][c] for c in range(0, w, k)) for r in range(0, h, k))
    return None


def _tile(ky: int, kx: int, turn: str) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        if len(g) * ky > MAX_SIDE or len(g[0]) * kx > MAX_SIDE:
            return None
        rows = []
        for y in range(ky):
            row = []
            for x in range(kx):
                t = g
                if x % 2 and turn in ("mirror", "mirror-h"):
                    t = flip_h(t)
                if y % 2 and turn in ("mirror", "mirror-v"):
                    t = flip_v(t)
                if y % 2 and turn == "row-flip":
                    t = flip_h(t)
                row.append(t)
            rows.append(_hcat(*row))
        return _vcat(*rows)
    return fn


def _pinwheel(g: Grid, bg: int) -> Grid | None:
    if len(g) != len(g[0]) or len(g) * 2 > MAX_SIDE:
        return None
    return _vcat(_hcat(g, rot90(g)), _hcat(rot270(g), rot180(g)))


def _mirrored_quads(first: Callable[[Grid], Grid]) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        t = first(g)
        if len(t) * 2 > MAX_SIDE or len(t[0]) * 2 > MAX_SIDE:
            return None
        return _vcat(_hcat(t, flip_h(t)), _hcat(flip_v(t), rot180(t)))
    return fn


def _part(rows: int, cols: int, y: int, x: int) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        h, w = _shape(g)
        if h % rows or w % cols or h // rows * (w // cols) == h * w:
            return None
        a, b = h // rows, w // cols
        return _crop(g, y * a, x * b, (y + 1) * a - 1, (x + 1) * b - 1)
    return fn


def _connect(g: Grid, bg: int) -> Grid:
    """Join same-coloured cells that see each other along a row or a column."""
    def rows(m: Grid) -> list[list[int]]:
        out = [[bg] * len(m[0]) for _ in m]
        for r, row in enumerate(m):
            last = None
            for c, v in enumerate(row):
                if v == bg:
                    continue
                if last is not None and row[last] == v:
                    for x in range(last + 1, c):
                        out[r][x] = v
                last = c
        return out
    across, down = rows(g), transpose(freeze(rows(transpose(g))))
    return tuple(tuple(v if v != bg else (down[r][c] if down[r][c] != bg else across[r][c])
                       for c, v in enumerate(row)) for r, row in enumerate(g))


def _denoise(g: Grid, bg: int) -> Grid:
    """Replace each cell by its neighbourhood's majority when no neighbour shares its colour."""
    h, w = _shape(g)
    out = [list(r) for r in g]
    for r in range(h):
        for c in range(w):
            near = [g[r + a][c + b] for a, b in D8 if 0 <= r + a < h and 0 <= c + b < w]
            if near and g[r][c] not in near:
                counts = Counter(near)
                out[r][c] = min(counts, key=lambda k: (-counts[k], k))
    return freeze(out)


def _despeckle(size: int) -> Callable[[Grid, int], Grid | None]:
    return _keep_objects(lambda o, a, g: len(o.cells) > size, False, True)


def _sort_rows(g: Grid, bg: int) -> Grid:
    return tuple(sorted(g, key=lambda r: sum(v != bg for v in r)))


def _sorted_objects(g: Grid, bg: int) -> Grid | None:
    """A column of colours, one per colour, most cells first."""
    ranked = _colours_ranked(g, bg)
    return tuple((v,) for v in ranked) or None


def _objects_in_order(diagonal: bool) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        objs = objects(g, bg, diagonal, False)
        if not 2 <= len(objs) <= 12 or len({(o.h, o.w) for o in objs}) != 1:
            return None
        crops = [_crop(g, o.r0, o.c0, o.r1, o.c1) for o in objs]
        rows = [crops]
        if len({o.r0 for o in objs}) > 1 and len({o.c0 for o in objs}) == 1:
            rows = [[c] for c in crops]
        elif len({o.r0 for o in objs}) > 1:
            tops = sorted({o.r0 for o in objs})
            rows = [[c for c, o in sorted(zip(crops, objs, strict=True), key=lambda p: p[1].c0) if o.r0 == t] for t in tops]
            if len({len(r) for r in rows}) != 1:
                return None
        return _vcat(*(_hcat(*r) for r in rows))
    return fn


def _inside_frame(keep_frame: bool) -> Callable[[Grid, int], Grid | None]:
    """The largest rectangle whose border is one solid colour."""
    def fn(g: Grid, bg: int) -> Grid | None:
        best = None
        for o in objects(g, -1, False, True):
            cells = set(o.cells)
            if o.h < 3 or o.w < 3 or (o.h, o.w) == _shape(g):
                continue
            edge = [(r, c) for r in range(o.r0, o.r1 + 1) for c in range(o.c0, o.c1 + 1)
                    if r in (o.r0, o.r1) or c in (o.c0, o.c1)]
            if all(e in cells for e in edge) and len(cells) < o.h * o.w and (best is None or o.h * o.w > best.h * best.w):
                best = o
        if best is None:
            return None
        d = 0 if keep_frame else 1
        return _crop(g, best.r0 + d, best.c0 + d, best.r1 - d, best.c1 - d)
    return fn


def _between_corners(g: Grid, bg: int) -> Grid | None:
    """The area marked by four same-coloured single cells (exclusive)."""
    by: dict[int, list[Cell]] = {}
    for r, row in enumerate(g):
        for c, v in enumerate(row):
            by.setdefault(v, []).append((r, c))
    for v in sorted(by):
        cells = by[v]
        rs, cs = {r for r, _ in cells}, {c for _, c in cells}
        if len(cells) == 4 and len(rs) == len(cs) == 2 and max(rs) - min(rs) > 1 and max(cs) - min(cs) > 1:
            return _crop(g, min(rs) + 1, min(cs) + 1, max(rs) - 1, max(cs) - 1)
    return None


def _only(which: int) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        ranked = _colours_ranked(g, bg)
        if len(ranked) < 2:
            return None
        return _map(g, lambda v: v if v == ranked[which] else bg)
    return fn


def _without(which: int) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        ranked = _colours_ranked(g, bg)
        if len(ranked) < 2:
            return None
        return _map(g, lambda v: bg if v == ranked[which] else v)
    return fn


def _swap_two(g: Grid, bg: int) -> Grid | None:
    colours = sorted({v for r in g for v in r})
    if len(colours) != 2:
        return None
    a, b = colours
    return _map(g, lambda v: b if v == a else a)


def _touch(diagonal: bool) -> Callable[[Grid, int], Grid | None]:
    """Everything slides along its row or column until it touches the largest one-colour object."""
    def fn(g: Grid, bg: int) -> Grid | None:
        objs = objects(g, bg, diagonal, True)
        if not 2 <= len(objs) <= 40:
            return None
        anchor = max(objs, key=lambda o: (len(o.cells), -o.r0, -o.c0))
        h, w = _shape(g)
        out = [[bg] * w for _ in range(h)]
        for r, c in anchor.cells:
            out[r][c] = g[r][c]
        solid = set(anchor.cells)

        def gap(o: Obj) -> int:
            return max(anchor.r0 - o.r1, o.r0 - anchor.r1, anchor.c0 - o.c1, o.c0 - anchor.c1)
        for o in sorted((x for x in objs if x is not anchor), key=gap):
            rows = o.r0 <= anchor.r1 and o.r1 >= anchor.r0
            cols = o.c0 <= anchor.c1 and o.c1 >= anchor.c0
            if rows == cols:
                cells = o.cells
            else:
                dr = 0 if rows else (1 if o.r1 < anchor.r0 else -1)
                dc = 0 if cols else (1 if o.c1 < anchor.c0 else -1)
                cells = o.cells
                for _ in range(MAX_SIDE):
                    moved = tuple((r + dr, c + dc) for r, c in cells)
                    if any((r, c) in solid or not (0 <= r < h and 0 <= c < w) for r, c in moved):
                        break
                    cells = moved
            for (r, c), (r2, c2) in zip(o.cells, cells, strict=True):
                out[r2][c2] = g[r][c]
            solid.update(cells)
        return freeze(out)
    return fn


def _shift(dr: int, dc: int, wrap: bool) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        h, w = _shape(g)
        return tuple(tuple(g[(r - dr) % h][(c - dc) % w] if wrap or (0 <= r - dr < h and 0 <= c - dc < w) else bg
                           for c in range(w)) for r in range(h))
    return fn


def _enlarge_by(count: Callable[[Grid, int], int], tiled: bool) -> Callable[[Grid, int], Grid | None]:
    def fn(g: Grid, bg: int) -> Grid | None:
        k = count(g, bg)
        if not 1 < k <= MAX_SIDE:
            return None
        return _tile(k, k, "plain")(g, bg) if tiled else _upscale(k, k)(g, bg)
    return fn


def _bands(g: Grid, bg: int) -> Grid | None:
    """The order of the colours when they lie in bands across or down the grid (ragged edges allowed)."""
    def order(rows: Grid) -> tuple[int, ...] | None:
        places: dict[int, list[int]] = {}
        for i, r in enumerate(rows):
            for v in r:
                places.setdefault(v, []).append(i)
        middles = sorted((sum(p) / len(p), v) for v, p in places.items())
        if len(middles) < 2 or any(b[0] - a[0] < 1 for a, b in zip(middles, middles[1:], strict=False)):
            return None
        return tuple(v for _, v in middles)
    down, across = order(g), order(transpose(g))
    if (down is None) == (across is None):
        return None
    return tuple((v,) for v in down) if down else (across,)  # type: ignore[return-value]


def _patch_of(repair: Callable[[Grid, int], Grid | None]) -> Callable[[Grid, int], Grid | None]:
    """Only the part of the grid that a repair changed."""
    def fn(g: Grid, bg: int) -> Grid | None:
        out = repair(g, bg)
        if out is None:
            return None
        cells = [(r, c) for r, row in enumerate(g) for c, v in enumerate(row) if v != out[r][c]]
        if not cells:
            return None
        cs = [c for _, c in cells]
        return _crop(out, cells[0][0], min(cs), cells[-1][0], max(cs))
    return fn


def _steps() -> list[Step]:
    s = [Step("mirror left-right", 1, lambda g, bg: flip_h(g)), Step("mirror top-bottom", 1, lambda g, bg: flip_v(g)),
         Step("turn 180", 1, lambda g, bg: rot180(g)), Step("turn right", 1, lambda g, bg: rot90(g)),
         Step("turn left", 1, lambda g, bg: rot270(g)), Step("transpose", 1, lambda g, bg: transpose(g)),
         Step("anti-transpose", 1.2, lambda g, bg: anti_transpose(g)),
         Step("crop to drawing", 1, lambda g, bg: _bbox_of(g, lambda v: v != bg)),
         Step("trim border", 1.5, lambda g, bg: _crop(g, 1, 1, len(g) - 2, len(g[0]) - 2)
              if min(_shape(g)) > 2 else None),
         Step("merge equal lines", 1.2, lambda g, bg: _dedupe_lines(g)),
         Step("drop empty lines", 1.2, _drop_background_lines), Step("shrink blocks", 1.2, _downscale),
         Step("repair by symmetry", 1.2, _fill_symmetric), Step("repair by repetition", 1.2, _fill_periodic),
         Step("overlay left-right mirror", 1.5, _overlay_mirrors((flip_h,))),
         Step("overlay top-bottom mirror", 1.5, _overlay_mirrors((flip_v,))),
         Step("overlay all mirrors", 1.6, _overlay_mirrors((flip_h, flip_v))),
         Step("overlay turns", 1.6, _overlay_mirrors((rot90, rot180))),
         Step("overlay diagonal mirror", 1.6, _overlay_mirrors((transpose,))),
         Step("complete drawing's symmetry", 1.8, _box_symmetric),
         Step("connect same colours", 1.5, _connect), Step("remove noise", 1.5, _denoise),
         Step("remove single cells", 1.4, _despeckle(1)), Step("remove specks", 1.8, _despeckle(2)),
         Step("sort rows by fill", 1.6, _sort_rows), Step("list colours by count", 1.8, _sorted_objects),
         Step("objects side by side", 1.8, _objects_in_order(True)),
         Step("inside of frame", 1.5, _inside_frame(False)), Step("framed area", 1.6, _inside_frame(True)),
         Step("between corners", 1.6, _between_corners), Step("swap the two colours", 1.3, _swap_two),
         Step("slide to largest object", 1.7, _touch(True)), Step("slide pieces to largest object", 1.8, _touch(False)),
         Step("pinwheel", 1.8, _pinwheel), Step("mirrored quads", 1.5, _mirrored_quads(lambda g: g)),
         Step("mirrored quads from 180", 1.8, _mirrored_quads(rot180)),
         Step("mirrored quads from left-right", 1.8, _mirrored_quads(flip_h)),
         Step("mirrored quads from top-bottom", 1.8, _mirrored_quads(flip_v))]
    s += [Step(f"cells fall {n}", 1.4, _turned(lambda g, bg: _fall_cells(g, bg), t, b)) for n, t, b in TURNS]
    s += [Step(f"objects fall {n}", 1.5, _turned(_fall_objects, t, b)) for n, t, b in TURNS]
    s += [Step("sort columns by fill", 1.6, _turned(_sort_rows, transpose, transpose))]
    s += [Step("colour bands in order", 1.7, _bands),
          Step("the patch repaired by symmetry", 1.5, _patch_of(_fill_symmetric)),
          Step("the patch repaired by repetition", 1.5, _patch_of(_fill_periodic)),
          Step("panel counts", 1.7, _panel_summary(lambda p, bg: min(9, _nonbg(p, bg))))]
    for name, count in (("colours", lambda g, bg: len(_colours_ranked(g, bg))), ("drawn cells", _nonbg),
                        ("background cells", lambda g, bg: len(g) * len(g[0]) - _nonbg(g, bg))):
        s += [Step(f"enlarge by number of {name}", 1.8, _enlarge_by(count, False)),
              Step(f"tile by number of {name}", 1.9, _enlarge_by(count, True))]
    for ky, kx in ((2, 2), (3, 3), (1, 2), (2, 1), (4, 4), (5, 5)):
        s.append(Step(f"enlarge {ky}x{kx}", 1.3, _upscale(ky, kx)))
    for ky, kx in ((1, 2), (2, 1), (2, 2), (3, 3), (1, 3), (3, 1)):
        for turn in ("plain", "mirror", "mirror-h", "mirror-v", "row-flip"):
            if turn == "plain" or (kx > 1 and turn != "mirror-v") or (ky > 1 and turn == "mirror-v"):
                s.append(Step(f"tile {ky}x{kx} {turn}", 1.3 + 0.2 * (turn != "plain"), _tile(ky, kx, turn)))
    for rows, cols in ((2, 1), (1, 2), (2, 2), (3, 1), (1, 3), (3, 3)):
        for y in range(rows):
            for x in range(cols):
                s.append(Step(f"part {y},{x} of {rows}x{cols}", 1.5, _part(rows, cols, y, x)))
    for i in (0, 1, 2, 3, -1):
        s.append(Step(f"panel {i}", 1.5, _panel(i)))
    s += [Step("panel with most drawing", 1.7, _pick_panel(lambda p, bg, a: _nonbg(p, bg))),
          Step("panel with least drawing", 1.7, _pick_panel(lambda p, bg, a: -_nonbg(p, bg))),
          Step("odd panel out", 1.7, _pick_panel(lambda p, bg, a: -a.count(p))),
          Step("commonest panel", 1.7, _pick_panel(lambda p, bg, a: a.count(p))),
          Step("panel with most colours", 1.7, _pick_panel(lambda p, bg, a: len({v for r in p for v in r}))),
          Step("symmetric panel", 1.9, _pick_panel(lambda p, bg, a: _symmetries(p) > 0)),
          Step("asymmetric panel", 1.9, _pick_panel(lambda p, bg, a: _symmetries(p) == 0)),
          Step("panel colours", 1.5, _panel_summary(_any_colour)),
          Step("panel majorities", 1.6, _panel_summary(_majority))]
    for which, name in ((0, "commonest"), (-1, "rarest")):
        s.append(Step(f"only the {name} colour", 1.6, _only(which)))
        s.append(Step(f"without the {name} colour", 1.6, _without(which)))
    for diagonal, one, clean in ((True, False, False), (False, False, False), (True, True, False), (False, True, False),
                                 (True, True, True), (True, False, True)):
        kind = f"{'8' if diagonal else '4'}{' one-colour' if one else ''}{' alone' if clean else ''}"
        base = 1.6 + 0.1 * (not diagonal) + 0.1 * one + 0.1 * clean
        s += [Step(f"crop {k} object ({kind})", base, _object_crop(k, diagonal, one, clean)) for k in OBJECT_KEYS]
    s += [Step("only largest object", 1.7, _keep_objects(
        lambda o, a, g: len(o.cells) == max(len(x.cells) for x in a), True, False)),
        Step("only largest one-colour object", 1.8, _keep_objects(
            lambda o, a, g: len(o.cells) == max(len(x.cells) for x in a), False, True))]
    for dr, dc in D8:
        s += [Step(f"shift {DIR_NAMES[dr, dc]}", 1.6, _shift(dr, dc, False)),
              Step(f"roll {DIR_NAMES[dr, dc]}", 1.8, _shift(dr, dc, True))]
    return s


STEPS = _steps()


# ---------------------------------------------------------------------------------- learner
class Facts:
    """Facts about every cell of a stack of same-shaped layers, over all demonstrations and tests.

    A cell is one bit of a Python integer, so a test over a whole puzzle is a few integer operations.
    ``sources`` hold a colour per cell (-1: none); ``tests`` hold a truth value per cell.
    """

    def __init__(self, shapes: list[tuple[int, int]], n_train: int):
        self.shapes = shapes
        self.size = sum(h * w for h, w in shapes)
        train_bits = sum(h * w for h, w in shapes[:n_train])
        self.train = (1 << train_bits) - 1
        self.sources: list[tuple[str, float, list[int]]] = []
        self.tests: list[tuple[str, float, int]] = []
        self._seen_sources: set[tuple[int, ...]] = set()
        self._seen_tests: dict[int, int] = {}

    def source(self, name: str, cost: float, values: list[int]) -> None:
        key = tuple(values)
        if key not in self._seen_sources:
            self._seen_sources.add(key)
            self.sources.append((name, cost, values))

    def mask(self, name: str, cost: float, bits: int) -> None:
        full = (1 << self.size) - 1
        inside = bits & self.train
        if inside in (0, self.train) or bits in self._seen_tests or (full & ~bits) in self._seen_tests:
            return
        self._seen_tests[bits] = 1
        self.tests.append((name, cost, bits))

    def flag(self, name: str, cost: float, values: Sequence[bool]) -> None:
        self.mask(name, cost, _bits(values))

    def category(self, name: str, cost: float, values: Sequence[Any], limit: int = 12) -> None:
        distinct = sorted({v for v in values if v is not None}, key=repr)
        if len(distinct) > limit:
            distinct = [v for v, _ in Counter(v for v in values if v is not None).most_common(limit)]
        for v in distinct:
            self.mask(f"{name} = {v}", cost, _bits([x == v for x in values]))


def _bits(values: Sequence[Any]) -> int:
    return int("".join("1" if v else "0" for v in reversed(values)) or "0", 2)


def _look_along(line: Sequence[int], bg: int) -> list[int]:
    """For each position, the first non-background colour strictly before it."""
    out, last = [], -1
    for v in line:
        out.append(last)
        if v != bg:
            last = v
    return out


def _object_facts(g: Grid, bg: int, diagonal: bool, one_colour: bool) -> dict[str, list[Any]]:
    h, w = _shape(g)
    objs = objects(g, bg, diagonal, one_colour)
    n = h * w
    out: dict[str, list[Any]] = {k: [None] * n for k in (
        "size", "size rank up", "size rank down", "largest", "smallest", "height", "width", "square", "full",
        "touches edge", "same shape count", "unique shape", "holes", "colours", "left-right symmetric",
        "up-down symmetric", "colour", "rare colour", "in from box edge", "taller than wide", "column order",
        "row order", "on box edge", "unique size", "odd size", "row in object", "column in object",
        "mirrored colour", "flipped colour", "turned colour", "colour of its twin", "colour touching it")}
    if len(objs) > 150:
        return out
    sizes = sorted({len(o.cells) for o in objs})
    norms = [_norm(o) for o in objs]
    shape_counts, size_counts = Counter(norms), Counter(len(o.cells) for o in objs)
    lefts, tops = sorted({o.c0 for o in objs}), sorted({o.r0 for o in objs})
    for o, norm in zip(objs, norms, strict=True):
        crop = _crop(g, o.r0, o.c0, o.r1, o.c1)
        low = [v for v, _ in Counter(g[r][c] for r, c in o.cells).most_common()][-1]
        size = len(o.cells)
        shared = {"size": size, "size rank up": sizes.index(size), "size rank down": len(sizes) - 1 - sizes.index(size),
                  "largest": size == sizes[-1], "smallest": size == sizes[0], "height": o.h, "width": o.w,
                  "square": o.h == o.w, "full": size == o.h * o.w,
                  "touches edge": o.r0 == 0 or o.c0 == 0 or o.r1 == h - 1 or o.c1 == w - 1,
                  "same shape count": shape_counts[norm], "unique shape": shape_counts[norm] == 1,
                  "holes": _holes(o) if size > 3 else 0, "colours": o.colours, "colour": o.colour, "rare colour": low,
                  "left-right symmetric": crop == flip_h(crop), "up-down symmetric": crop == flip_v(crop),
                  "taller than wide": (o.h > o.w) - (o.h < o.w), "column order": lefts.index(o.c0),
                  "row order": tops.index(o.r0), "unique size": size_counts[size] == 1, "odd size": size % 2}
        for r, c in o.cells:
            i = r * w + c
            for k, v in shared.items():
                out[k][i] = v
            depth = min(r - o.r0, o.r1 - r, c - o.c0, o.c1 - c)
            out["in from box edge"][i] = depth
            out["on box edge"][i] = depth == 0
            out["row in object"][i] = r - o.r0
            out["column in object"][i] = c - o.c0
            out["mirrored colour"][i] = g[r][o.c0 + o.c1 - c]
            out["flipped colour"][i] = g[o.r0 + o.r1 - r][c]
            out["turned colour"][i] = g[o.r0 + o.r1 - r][o.c0 + o.c1 - c]
        if one_colour:
            twins = {x.colour for x, nx in zip(objs, norms, strict=True) if nx == norm and x.colour != o.colour}
            touching = {g[r + a][c + b] for r, c in o.cells for a, b in D8
                        if 0 <= r + a < h and 0 <= c + b < w} - {bg, o.colour}
            for r, c in o.cells:
                if len(twins) == 1:
                    out["colour of its twin"][r * w + c] = min(twins)
                if len(touching) == 1:
                    out["colour touching it"][r * w + c] = min(touching)
    return out


OBJECT_SOURCES = {"colour", "rare colour", "mirrored colour", "flipped colour", "turned colour", "colour of its twin",
                  "colour touching it"}


def _area_facts(g: Grid, bg: int) -> dict[str, list[Any]]:
    """Facts for every cell inside an object's box, background included, and around it."""
    h, w = _shape(g)
    n = h * w
    keys = ("area mirrored colour", "area flipped colour", "area turned colour", "area colour", "area depth",
            "area height", "area width", "area size rank", "beside area", "area row", "area column")
    out: dict[str, list[Any]] = {k: [None] * n for k in keys}
    objs = [o for o in objects(g, bg, True, False) if len(o.cells) > 1]
    if len(objs) > 60:
        return out
    ranks = sorted({o.h * o.w for o in objs})
    for o in sorted(objs, key=lambda o: -o.h * o.w):
        for r in range(max(0, o.r0 - 1), min(h, o.r1 + 2)):
            for c in range(max(0, o.c0 - 1), min(w, o.c1 + 2)):
                i = r * w + c
                if not (o.r0 <= r <= o.r1 and o.c0 <= c <= o.c1):
                    out["beside area"][i] = True
                    continue
                out["area mirrored colour"][i] = g[r][o.c0 + o.c1 - c]
                out["area flipped colour"][i] = g[o.r0 + o.r1 - r][c]
                out["area turned colour"][i] = g[o.r0 + o.r1 - r][o.c0 + o.c1 - c]
                out["area colour"][i] = o.colour
                out["area depth"][i] = min(r - o.r0, o.r1 - r, c - o.c0, o.c1 - c)
                out["area height"][i] = o.h
                out["area width"][i] = o.w
                out["area size rank"][i] = len(ranks) - 1 - ranks.index(o.h * o.w)
                out["area row"][i] = r - o.r0
                out["area column"][i] = c - o.c0
    return out


AREA_SOURCES = {"area mirrored colour", "area flipped colour", "area turned colour", "area colour"}


def _panel_facts(g: Grid, bg: int) -> dict[str, list[Any]] | None:
    """Facts for every cell of a grid cut into equal panels by separator lines."""
    found = _separators(g)
    if found is None:
        return None
    h, w = _shape(g)
    line, rs, cs = found
    rows, cols = _cuts(rs, h), _cuts(cs, w)
    if len({b - a for a, b in rows}) != 1 or len({b - a for a, b in cols}) != 1:
        return None
    if bg == line:
        rest = Counter(v for r in g for v in r if v != line)
        bg = min(rest, key=lambda k: (-rest[k], k)) if rest else bg
    n = h * w
    parts = {(y, x): _crop(g, a, c, b - 1, d - 1) for y, (a, b) in enumerate(rows) for x, (c, d) in enumerate(cols)}
    fills = {k: _nonbg(p, bg) for k, p in parts.items()}
    kinds = {k: len({v for r in p for v in r if v != bg}) for k, p in parts.items()}
    looks = Counter(parts.values())
    order = sorted(set(fills.values()))
    keys = ("panel fill rank up", "panel fill rank down", "panel fill", "panel colours", "panel copies", "panel row",
            "panel column", "panel colour", "summary here", "fullest panel here", "emptiest panel here",
            "most colourful panel here", "separator")
    out: dict[str, list[Any]] = {k: [None] * n for k in keys}

    def pick(score: dict[Cell, int], sign: int) -> Grid | None:
        top = max(sign * v for v in score.values())
        best = [k for k, v in score.items() if sign * v == top]
        return parts[best[0]] if len(best) == 1 else None
    special = {"fullest panel here": pick(fills, 1), "emptiest panel here": pick(fills, -1),
               "most colourful panel here": pick(kinds, 1)}
    for (y, x), p in parts.items():
        for r in range(rows[y][0], rows[y][1]):
            for c in range(cols[x][0], cols[x][1]):
                i, a, b = r * w + c, r - rows[y][0], c - cols[x][0]
                out["panel fill rank up"][i] = order.index(fills[y, x])
                out["panel fill rank down"][i] = len(order) - 1 - order.index(fills[y, x])
                out["panel fill"][i] = fills[y, x]
                out["panel colours"][i] = kinds[y, x]
                out["panel copies"][i] = looks[p]
                out["panel row"][i], out["panel column"][i] = y, x
                out["panel colour"][i] = _any_colour(p, bg)
                if (a, b) in parts:
                    out["summary here"][i] = _any_colour(parts[a, b], bg)
                for key, chosen in special.items():
                    if chosen is not None:
                        out[key][i] = chosen[a][b]
                        # the chosen panel read as a map of the panels
                        if y < len(chosen) and x < len(chosen[0]):
                            out.setdefault(key.replace("here", "as a map"), [None] * n)[i] = chosen[y][x]
    for r in range(h):
        for c in range(w):
            out["separator"][r * w + c] = r in rs or c in cs
    return out


PANEL_SOURCES = {"panel colour", "summary here", "fullest panel here", "emptiest panel here", "most colourful panel here",
                 "fullest panel as a map", "emptiest panel as a map", "most colourful panel as a map"}


def _boxes(g: Grid, bg: int) -> dict[str, list[Any]]:
    """For every cell, the smallest object box that contains it without the cell being in the object."""
    h, w = _shape(g)
    n = h * w
    owner: list[Obj | None] = [None] * n
    for o in sorted(objects(g, bg, True, True), key=lambda o: -o.h * o.w)[:80]:
        for r in range(o.r0, o.r1 + 1):
            for c in range(o.c0, o.c1 + 1):
                if g[r][c] != o.colour:
                    owner[r * w + c] = o
    return {"box colour": [-1 if o is None else o.colour for o in owner],
            "in box": [o is not None for o in owner],
            "box size": [None if o is None else o.h * o.w for o in owner],
            "box height": [None if o is None else o.h for o in owner]}


def _grid_numbers(g: Grid, bg: int) -> dict[str, int]:
    ranked = _colours_ranked(g, bg)
    counts = Counter(v for r in g for v in r)
    out = {"objects": len(objects(g, bg, True, False)), "one-colour objects": len(objects(g, bg, False, True)),
           "colours": len(ranked), "drawn cells": sum(v for k, v in counts.items() if k != bg)}
    if ranked:
        out["cells of commonest colour"] = counts[ranked[0]]
        out["cells of rarest colour"] = counts[ranked[-1]]
        out["largest object size"] = max(len(o.cells) for o in objects(g, bg, True, False))
    for colour in range(1, 10):
        out[f"objects of colour {colour}"] = len(objects(_map(g, lambda v, k=colour: k if v == k else 0), 0, False, True))
    return out


def _concat(parts: Sequence[Sequence[Any]]) -> list[Any]:
    return [v for p in parts for v in p]


def _layer_facts(facts: Facts, layer: list[Grid], bgs: list[int], name: str, base: float) -> None:
    """Everything the learner may know about one layer."""
    flat = _concat([_concat(g) for g in layer])
    facts.source(name, base, flat)
    facts.category(f"{name} colour", base + 1, flat)
    bg_at = _concat([[b] * (len(g) * len(g[0])) for g, b in zip(layer, bgs, strict=True)])
    facts.flag(f"{name} is background", base + 0.8, [a == b for a, b in zip(flat, bg_at, strict=True)])
    # what lies in each direction
    seen: dict[Cell, list[int]] = {}
    for d in D8:
        parts = []
        for g, bg in zip(layer, bgs, strict=True):
            h, w = _shape(g)
            look = [[-1] * w for _ in range(h)]
            for r in (range(h) if d[0] <= 0 else range(h - 1, -1, -1)):
                for c in (range(w) if d[1] <= 0 else range(w - 1, -1, -1)):
                    y, x = r + d[0], c + d[1]
                    if 0 <= y < h and 0 <= x < w:
                        look[r][c] = g[y][x] if g[y][x] != bg else look[y][x]
            parts.append(_concat(look))
        seen[d] = _concat(parts)
        label = f"first colour {DIR_NAMES[d]} in {name}"
        facts.source(label, base + 1.5, seen[d])
        facts.flag(f"something {DIR_NAMES[d]} in {name}", base + 1.3, [v >= 0 for v in seen[d]])
        facts.category(label, base + 1.8, seen[d])
        near = _concat([[g[r + d[0]][c + d[1]] if 0 <= r + d[0] < len(g) and 0 <= c + d[1] < len(g[0]) else -1
                         for r in range(len(g)) for c in range(len(g[0]))] for g in layer])
        facts.source(f"neighbour {DIR_NAMES[d]} in {name}", base + 1.7, near)
        facts.category(f"neighbour {DIR_NAMES[d]} in {name}", base + 1.9, near)
    for a, b, label in (((0, 1), (0, -1), "left and right"), ((1, 0), (-1, 0), "above and below"),
                        ((1, 1), (-1, -1), "on the falling diagonal"), ((1, -1), (-1, 1), "on the rising diagonal")):
        facts.flag(f"same colour {label} in {name}", base + 1.3,
                   [p == q and p >= 0 for p, q in zip(seen[a], seen[b], strict=True)])
        facts.flag(f"something {label} in {name}", base + 1.4,
                   [p >= 0 and q >= 0 for p, q in zip(seen[a], seen[b], strict=True)])
        facts.flag(f"something in line {label} in {name}", base + 1.4,
                   [p >= 0 or q >= 0 for p, q in zip(seen[a], seen[b], strict=True)])
    facts.flag(f"seen both across and down in {name}", base + 1.8,
               [(a >= 0 or b >= 0) and (c >= 0 or d >= 0) for a, b, c, d in
                zip(seen[0, 1], seen[0, -1], seen[1, 0], seen[-1, 0], strict=True)])
    # enclosure, objects and boxes
    for diagonal, label in ((False, "enclosed"), (True, "tightly enclosed")):
        facts.flag(f"{label} in {name}", base + 1, _concat([_concat(_enclosed(g, b, diagonal))
                                                           for g, b in zip(layer, bgs, strict=True)]))
    for diagonal, one, label in ((True, False, "object"), (False, True, "piece"), (True, True, "one-colour object")):
        per = [_object_facts(g, b, diagonal, one) for g, b in zip(layer, bgs, strict=True)]
        for key in per[0]:
            values = _concat([p[key] for p in per])
            if key in OBJECT_SOURCES:
                facts.source(f"{label} {key} in {name}", base + 1.4, [-1 if v is None else v for v in values])
            facts.category(f"{label} {key} in {name}", base + 1.3 + 0.2 * (label != "object"), values)
    holes = [_map(g, lambda v, b=b: 1 if v == b else 0) for g, b in zip(layer, bgs, strict=True)]
    per = [_object_facts(g, 0, False, True) for g in holes]
    for key in ("size", "largest", "smallest", "square", "full", "touches edge", "height", "width", "size rank up",
                "odd size", "unique shape"):
        facts.category(f"gap {key} in {name}", base + 1.6, _concat([p[key] for p in per]))
    boxes = [_boxes(g, b) for g, b in zip(layer, bgs, strict=True)]
    facts.source(f"box colour in {name}", base + 1.6, _concat([b["box colour"] for b in boxes]))
    for key in ("in box", "box colour", "box size", "box height"):
        facts.category(f"{key} in {name}", base + 1.7, _concat([b[key] for b in boxes]))
    areas = [_area_facts(g, b) for g, b in zip(layer, bgs, strict=True)]
    for key in areas[0]:
        values = _concat([a[key] for a in areas])
        if key in AREA_SOURCES:
            facts.source(f"{key} in {name}", base + 1.6, [-1 if v is None else v for v in values])
        facts.category(f"{key} in {name}", base + 1.7, values)
    cut = [_panel_facts(g, b) for g, b in zip(layer, bgs, strict=True)]
    if all(c is not None for c in cut):
        for key in sorted(set().union(*cut)):  # type: ignore[arg-type]
            values = _concat([c.get(key) or [None] * (len(g) * len(g[0])) for c, g in zip(cut, layer, strict=True)])  # type: ignore[union-attr]
            if key in PANEL_SOURCES:
                facts.source(f"{key} in {name}", base + 1.5, [-1 if v is None else v for v in values])
            facts.category(f"{key} in {name}", base + 1.6, values)
    # lines, neighbour counts
    line: dict[str, list[Any]] = {k: [] for k in ("row fill", "column fill", "row colours", "column colours", "near4",
                                                  "near8", "same8", "row full", "column full", "row colour", "column colour",
                                                  "edge", "nearest", "nearest along row", "nearest along column",
                                                  "distance", "square distance", "odd distance", "odd square distance",
                                                  "colour rank", "colour rank from rarest", "within colour box",
                                                  "row nearest", "column nearest")}
    for g, bg in zip(layer, bgs, strict=True):
        h, w = _shape(g)
        cols = transpose(g)
        rf = [sum(v != bg for v in r) for r in g]
        cf = [sum(v != bg for v in c) for c in cols]
        rk = [_any_colour((r,), bg) if n else -1 for r, n in zip(g, rf, strict=True)]
        ck = [_any_colour((c,), bg) if n else -1 for c, n in zip(cols, cf, strict=True)]
        rn = [len(set(r)) for r in g]
        cn = [len(set(c)) for c in cols]
        cells = [(r, c, g[r][c]) for r in range(h) for c in range(w) if g[r][c] != bg]
        ranked = _colours_ranked(g, bg)
        filled_rows = [r for r in range(h) if rf[r]]
        filled_cols = [c for c in range(w) if cf[c]]
        spans: dict[int, tuple[int, int, int, int]] = {}
        for y, x, v in cells:
            a = spans.get(v, (y, x, y, x))
            spans[v] = (min(a[0], y), min(a[1], x), max(a[2], y), max(a[3], x))
        boxed = sorted(spans.items(), key=lambda kv: (kv[1][2] - kv[1][0] + 1) * (kv[1][3] - kv[1][1] + 1))

        def closest(options: list[tuple[int, int]]) -> int:
            """The colour at the least distance, or none when two colours tie."""
            if not options:
                return -1
            least = min(options)[0]
            tied = {v for d, v in options if d == least}
            return tied.pop() if len(tied) == 1 else -1
        for r in range(h):
            for c in range(w):
                line["nearest along row"].append(closest([(abs(c - x), v) for x, v in enumerate(g[r]) if v != bg]))
                line["nearest along column"].append(closest([(abs(r - y), v) for y, v in enumerate(cols[c]) if v != bg]))
                line["row nearest"].append(closest([(abs(r - y), rk[y]) for y in filled_rows]))
                line["column nearest"].append(closest([(abs(c - x), ck[x]) for x in filled_cols]))
                near = far = None
                if cells and len(cells) <= 60:
                    near = min(abs(r - y) + abs(c - x) for y, x, _ in cells)
                    far = min(max(abs(r - y), abs(c - x)) for y, x, _ in cells)
                line["distance"].append(near)
                line["square distance"].append(far)
                line["odd distance"].append(None if near is None else near % 2)
                line["odd square distance"].append(None if far is None else far % 2)
                rank = ranked.index(g[r][c]) if g[r][c] != bg else None
                line["colour rank"].append(rank)
                line["colour rank from rarest"].append(None if rank is None else len(ranked) - 1 - rank)
                line["within colour box"].append(next(
                    (v for v, (a, b, y, x) in boxed if a < r < y and b < c < x and g[r][c] != v), None))
                around = [g[r + a][c + b] if 0 <= r + a < h and 0 <= c + b < w else -1 for a, b in D8]
                line["row fill"].append(rf[r])
                line["column fill"].append(cf[c])
                line["row colours"].append(rn[r])
                line["column colours"].append(cn[c])
                line["row full"].append(rn[r] == 1 and rf[r] > 0)
                line["column full"].append(cn[c] == 1 and cf[c] > 0)
                line["row colour"].append(rk[r])
                line["column colour"].append(ck[c])
                line["near4"].append(sum(v not in (bg, -1) for v in around[:4]))
                line["near8"].append(sum(v not in (bg, -1) for v in around))
                line["same8"].append(sum(v == g[r][c] for v in around))
                line["edge"].append(any(v == -1 for v in around))
                line["nearest"].append(min(((abs(r - y) + abs(c - x), y, x, v) for y, x, v in cells
                                            if (y, x) != (r, c)), default=(0, 0, 0, -1))[3] if len(cells) <= 30 else -1)
    facts.source(f"within colour box in {name}", base + 1.6, [-1 if v is None else v for v in line["within colour box"]])
    for key in ("row colour", "column colour", "nearest", "nearest along row", "nearest along column", "row nearest",
                "column nearest"):
        facts.source(f"{key} in {name}", base + 1.5, line[key])
    for key, values in line.items():
        facts.category(f"{key} in {name}", base + 1.6, values)


def _place_facts(facts: Facts, inputs: list[Grid], bgs: list[int]) -> None:
    """Facts that do not depend on what is drawn at the cell: position, and the input's own totals."""
    place: dict[str, tuple[float, list[Any]]] = {}

    def put(name: str, cost: float, value: Any) -> None:
        place.setdefault(name, (cost, []))[1].append(value)
    numbers = [_grid_numbers(g, b) for g, b in zip(inputs, bgs, strict=True)]
    for (h, w), nums in zip(facts.shapes, numbers, strict=True):
        for r in range(h):
            for c in range(w):
                put("odd row", 1.6, r % 2 == 1)
                put("odd column", 1.6, c % 2 == 1)
                put("odd row from bottom", 2, (h - 1 - r) % 2 == 1)
                put("odd column from right", 2, (w - 1 - c) % 2 == 1)
                put("checkerboard", 1.7, (r + c) % 2 == 1)
                put("edge of grid", 1.5, r in (0, h - 1) or c in (0, w - 1))
                put("corner of grid", 1.7, r in (0, h - 1) and c in (0, w - 1))
                put("odd ring", 1.8, min(r, c, h - 1 - r, w - 1 - c) % 2 == 1)
                put("diagonal", 1.8, r == c)
                put("rising diagonal", 1.8, r + c == w - 1)
                put("below diagonal", 1.9, r > c)
                put("row", 2.4, r)
                put("column", 2.4, c)
                put("row from bottom", 2.4, h - 1 - r)
                put("column from right", 2.4, w - 1 - c)
                put("row mod 3", 2.2, r % 3)
                put("column mod 3", 2.2, c % 3)
                put("stripe mod 3", 2.4, (r + c) % 3)
                put("middle row", 2, 2 * r == h - 1)
                put("middle column", 2, 2 * c == w - 1)
                for key, n in nums.items():
                    put(f"column before number of {key}", 2, c < n)
                    put(f"row before number of {key}", 2, r < n)
                    put(f"reading place before number of {key}", 2.1, r * w + c < n)
    for name, (cost, values) in place.items():
        facts.category(name, cost, values)
    whole: dict[str, list[Any]] = {k: [n.get(k) for n in numbers] for k in numbers[0]}
    whole["left-right symmetric"] = [g == flip_h(g) for g in inputs]
    whole["up-down symmetric"] = [g == flip_v(g) for g in inputs]
    whole["taller than wide"] = [(len(g) > len(g[0])) - (len(g) < len(g[0])) for g in inputs]
    areas = [h * w for h, w in facts.shapes]
    for key, per in whole.items():
        facts.category(f"whole input: {key}", 2.2, _concat([[v] * n for v, n in zip(per, areas, strict=True)]))
    ranked = [_colours_ranked(g, b) for g, b in zip(inputs, bgs, strict=True)]
    for rank, label in ((0, "commonest"), (1, "second"), (2, "third"), (-1, "rarest")):
        per = [r[rank] if (len(r) > rank if rank >= 0 else r) else -1 for r in ranked]
        facts.source(f"{label} colour of the input", 1.4, _concat([[v] * n for v, n in zip(per, areas, strict=True)]))
    facts.source("background", 0.9, _concat([[b] * n for b, n in zip(bgs, areas, strict=True)]))
    for diagonal, one in ((True, False), (False, True)):
        sets = [objects(g, b, diagonal, one) for g, b in zip(inputs, bgs, strict=True)]
        for key in ("largest", "smallest", "rarest-shape", "commonest-colour", "rarest-colour", "topmost", "leftmost",
                    "commonest-shape", "most-holes", "widest-box"):
            per = []
            for objs, g, b in zip(sets, inputs, bgs, strict=True):
                if not objs or len(objs) > 60:
                    per.append(-1)
                    continue
                scored = [(OBJECT_KEYS[key](o, objs, g, b), o.colour) for o in objs]
                top = {c for s, c in scored if s == max(x for x, _ in scored)}
                per.append(top.pop() if len(top) == 1 else -1)
            facts.source(f"colour of the {key} {'piece' if one else 'object'}", 1.7,
                         _concat([[v] * n for v, n in zip(per, areas, strict=True)]))


class CellRule(NamedTuple):
    cost: float
    clauses: tuple[tuple[int, bool, int], ...]  # (test index, wanted truth, source index)
    otherwise: int


class Learner:
    """Finds short decision lists that give the right colour for every demonstration cell."""
    BEAM = 10
    CLAUSES = 4
    KEEP = 6

    def __init__(self, facts: Facts, target: list[int], static: Learner | None = None):
        self.facts = facts
        self.full = (1 << facts.size) - 1
        for colour in range(10) if static is None else ():
            facts.source(f"colour {colour}", 1.0, [colour] * facts.size)
        self.right = [] if static is None else list(static.right)
        self.defined = [] if static is None else list(static.defined)
        for _, _, values in facts.sources[len(self.right):]:
            self.right.append(_bits([a == b for a, b in zip(values, target, strict=False)]))
            self.defined.append(_bits([v >= 0 for v in values]))
        order = sorted(range(len(self.right)), key=lambda i: (facts.sources[i][1], i))
        kept: dict[int, None] = {}
        self.order = [i for i in order if self.right[i] and not (self.right[i] in kept or kept.setdefault(self.right[i]))]
        self.all_order = order
        tests: dict[int, tuple[float, int, bool]] = {}
        for i, (_, cost, bits) in enumerate(facts.tests):
            for want in (True, False):
                b = bits if want else self.full & ~bits
                key = b & facts.train
                old = tests.get(key)
                if key and (old is None or cost < old[0]):
                    tests[key] = (cost, i, want)
        self._leaves: dict[int, int | None] = {}
        self.signed = sorted(((c, i, w, k) for k, (c, i, w) in tests.items()), key=lambda t: (t[0], t[1], t[2]))

        self._misses = [~self.right[i] for i in self.order]

    def _leaf(self, mask: int) -> int | None:
        """The simplest colour source that is right on every cell of ``mask``."""
        if mask in self._leaves:
            return self._leaves[mask]
        found = None
        for i, miss in zip(self.order, self._misses, strict=True):
            if not mask & miss:
                found = i
                break
        self._leaves[mask] = found
        return found

    def _bits_of(self, test: int, want: bool) -> int:
        b = self.facts.tests[test][2]
        return b if want else self.full & ~b

    def _wrong(self, mask: int) -> int:
        return min([(mask & miss).bit_count() for miss in self._misses], default=mask.bit_count())

    def search(self, train: int) -> list[CellRule]:
        found: list[CellRule] = []
        if not self.order:
            return found
        whole = self._leaf(train)
        if whole is not None:
            for i in self.all_order:
                if not train & ~self.right[i]:
                    found.append(CellRule(self.facts.sources[i][1], (), i))
            return found[:self.KEEP]
        beam: list[tuple[float, int, tuple[tuple[int, bool, int], ...]]] = [(0.0, train, ())]
        for depth in range(self.CLAUSES):
            grown: dict[int, tuple[float, int, tuple[tuple[int, bool, int], ...]]] = {}
            for cost, rest, clauses in beam:
                for tcost, test, want, bits in self.signed:
                    part = rest & bits
                    if not part or part == rest:
                        continue
                    leaf = self._leaf(part)
                    if leaf is None:
                        continue
                    left = rest & ~bits
                    total = cost + tcost + self.facts.sources[leaf][1]
                    old = grown.get(left)
                    if old is None or total < old[0]:
                        grown[left] = (total, left, (*clauses, (test, want, leaf)))
            scored = []
            for total, left, clauses in grown.values():
                last = self._leaf(left)
                if last is not None:
                    found.append(CellRule(total + self.facts.sources[last][1], clauses, last))
                elif depth + 1 < self.CLAUSES:
                    scored.append((self._wrong(left), total, left, clauses))
            if found:
                break
            scored.sort(key=lambda s: (s[0], s[1], s[3]))
            # the rests closest to done, and at first also the plainest beginnings
            plain = sorted(scored[self.BEAM:], key=lambda s: (s[1], s[0], s[3]))[:0 if depth else self.BEAM]
            beam = [(t, left, clauses) for _, t, left, clauses in (*scored[:self.BEAM], *plain)]
        found.sort(key=lambda r: (r.cost, r.clauses, r.otherwise))
        return found[:self.KEEP * 4]

    def apply(self, rule: CellRule, where: int) -> list[int] | None:
        """Colours for the cells in ``where`` (bit order), or None if a colour source is undefined there."""
        out = [-1] * self.facts.size
        rest = where
        for test, want, source in (*rule.clauses, (-1, True, rule.otherwise)):
            part = rest if test < 0 else rest & self._bits_of(test, want)
            if part & ~self.defined[source]:
                return None
            values = self.facts.sources[source][2]
            rest &= ~part
            while part:
                low = part & -part
                i = low.bit_length() - 1
                out[i] = values[i]
                part ^= low
        return out

    def describe(self, rule: CellRule) -> str:
        bits = [f"if {'' if want else 'not '}{self.facts.tests[t][0]}: {self.facts.sources[s][0]}"
                for t, want, s in rule.clauses]
        return "; ".join([*bits, f"else {self.facts.sources[rule.otherwise][0]}" if bits
                          else self.facts.sources[rule.otherwise][0]])


class GrowthLearner(Learner):
    """A cell rule that may also look at output cells it has already written.

    The output is written line by line in one of eight orders, so a rule such as "copy the cell just
    written above, unless something is here" can draw rays, stripes, spreading triangles and repeating
    patterns of any length. Demonstrations supply the true earlier cells while learning; for a new grid
    the rule reads back its own output.
    """
    BEHIND = ((-1, 0), (-1, -1), (-1, 1), (0, -1), (-2, 0), (0, -2), (-2, -2), (-2, 2), (-3, 0), (0, -3), (-4, 0))

    def __init__(self, static: Learner, target: list[int], down: Cell, along: Cell, bgs: list[int]):
        old = static.facts
        facts = Facts(old.shapes, 0)
        facts.train = old.train
        facts.sources, facts.tests = list(old.sources), list(old.tests)
        self.down, self.along = down, along
        self.reads: dict[int, Cell] = {}  # dynamic source -> offset
        self.checks: dict[int, tuple[Cell, int | None]] = {}  # dynamic test -> offset and colour (None: background)
        self.starts = []
        at = 0
        for h, w in facts.shapes:
            self.starts.append(at)
            at += h * w
        self.bgs = bgs
        known = facts.train.bit_length()
        for a, b in self.BEHIND:
            offset = (a * down[0] + b * along[0], a * down[1] + b * along[1])
            values = []
            for (h, w), start in zip(facts.shapes, self.starts, strict=True):
                for r in range(h):
                    for c in range(w):
                        y, x = r + offset[0], c + offset[1]
                        inside = 0 <= y < h and 0 <= x < w and start < known
                        values.append(target[start + y * w + x] if inside else -1)
            far = 0.3 * (abs(a) + abs(b) - 1)
            label = f"the cell written {-a} back" + (f" and {abs(b)} {'after' if b > 0 else 'before'}" if b else "")
            self.reads[len(facts.sources)] = offset
            facts.sources.append((label, 1.8 + far, values))
            backs = [bgs[k] for k, (h, w) in enumerate(facts.shapes) for _ in range(h * w)]
            for v in (None, *sorted(set(values))):
                bits = _bits([x == (bg if v is None else v) for x, bg in zip(values, backs, strict=True)]) & facts.train
                if bits not in (0, facts.train):
                    self.checks[len(facts.tests)] = (offset, v)
                    what = "background" if v is None else "off the grid" if v < 0 else f"colour {v}"
                    facts.tests.append((f"{label} is {what}", 2.0 + far, bits))
        super().__init__(facts, target, static)

    def write(self, rule: CellRule, k: int) -> list[int] | None:
        """Write grid ``k`` from scratch, reading back only this rule's own output."""
        h, w = self.facts.shapes[k]
        start, bg = self.starts[k], self.bgs[k]
        out = [-1] * (h * w)
        rows = range(h) if self.down[0] + self.along[0] > 0 else range(h - 1, -1, -1)
        cols = range(w) if self.down[1] + self.along[1] > 0 else range(w - 1, -1, -1)
        order = [(r, c) for r in rows for c in cols] if self.down[0] else [(r, c) for c in cols for r in rows]

        def back(offset: Cell, r: int, c: int) -> int:
            y, x = r + offset[0], c + offset[1]
            return out[y * w + x] if 0 <= y < h and 0 <= x < w else -1
        for r, c in order:
            chosen = rule.otherwise
            for test, want, source in rule.clauses:
                if test in self.checks:
                    offset, v = self.checks[test]
                    truth = back(offset, r, c) == (bg if v is None else v)
                else:
                    truth = bool(self.facts.tests[test][2] >> (start + r * w + c) & 1)
                if truth == want:
                    chosen = source
                    break
            value = back(self.reads[chosen], r, c) if chosen in self.reads else self.facts.sources[chosen][2][start + r * w + c]
            if value < 0:
                return None
            out[r * w + c] = value
        return out

    def grows(self, rule: CellRule) -> bool:
        return (rule.otherwise in self.reads or any(t in self.checks or s in self.reads for t, _, s in rule.clauses))


ORDERS: tuple[tuple[Cell, Cell], ...] = tuple((d, a) for d in D4 for a in D4 if d[0] * a[0] + d[1] * a[1] == 0)


def _grow(static: Learner, target: list[int], shapes: list[tuple[int, int]], n: int, bgs: list[int]) -> list[Rule]:
    rules = []
    for down, along in ORDERS:
        learner = GrowthLearner(static, target, down, along, bgs)
        for found in learner.search(learner.facts.train)[:3]:
            if not learner.grows(found):
                continue
            made = [learner.write(found, k) for k in range(n, len(shapes))]
            if any(m is None for m in made):
                continue
            grids = tuple(tuple(tuple(m[r * w:r * w + w]) for r in range(h))  # type: ignore[index]
                          for m, (h, w) in zip(made, shapes[n:], strict=True))
            hits = 0
            for k in range(n):
                size, start = shapes[k][0] * shapes[k][1], learner.starts[k]
                again = learner.search(learner.facts.train & ~(((1 << size) - 1) << start))
                hits += bool(again) and learner.write(again[0], k) == target[start:start + size]
            rules.append(Rule(f"writing {DIR_NAMES[down]} then {DIR_NAMES[along]}: {learner.describe(found)}",
                              found.cost + 2.0, grids, hits / n if n > 1 else None))
            break
    return rules


# ------------------------------------------------------------------------------------ stamps
def _stamp(inputs: list[Grid], outputs: list[Grid], bgs: list[int]) -> Rule | None:
    """Every marked cell of a colour prints the same small pattern around itself."""
    if any(_shape(a) != _shape(b) for a, b in zip(inputs, outputs, strict=False)):
        return None
    return next((r for r in (_stamp_within(inputs, outputs, bgs, k) for k in range(1, 5)) if r is not None), None)


def _stamp_within(inputs: list[Grid], outputs: list[Grid], bgs: list[int], radius: int) -> Rule | None:
    n = len(outputs)
    template: dict[int, dict[Cell, int]] = {}
    for colour in sorted({v for g in inputs[:n] for r in g for v in r}):
        spots = [(k, r, c) for k in range(n) for r, row in enumerate(inputs[k]) for c, v in enumerate(row)
                 if v == colour and colour != bgs[k]]
        if not spots or len(spots) > 60:
            continue
        marks: dict[Cell, int] = {}
        for dr in range(-radius, radius + 1):
            for dc in range(-radius, radius + 1):
                seen = set()
                for k, r, c in spots:
                    if 0 <= r + dr < len(outputs[k]) and 0 <= c + dc < len(outputs[k][0]):
                        v = outputs[k][r + dr][c + dc]
                        seen.add(v if v != bgs[k] else -1)
                if len(seen) == 1 and seen != {-1}:
                    marks[dr, dc] = seen.pop()
        template[colour] = marks
    if not any(len(m) > 1 for m in template.values()):
        return None

    def run(g: Grid, bg: int) -> Grid | None:
        h, w = _shape(g)
        out = [list(r) for r in g]
        for colour, marks in template.items():
            for r in range(h):
                for c in range(w):
                    if g[r][c] == colour:
                        for (dr, dc), v in marks.items():
                            if 0 <= r + dr < h and 0 <= c + dc < w and (g[r + dr][c + dc] == bg or (dr, dc) == (0, 0)):
                                out[r + dr][c + dc] = v
        return freeze(out)
    made = [run(g, b) for g, b in zip(inputs, bgs, strict=True)]
    if made[:n] != outputs:
        return None
    return Rule("stamp a pattern around marked cells", 5.0, tuple(made[n:]))


# ------------------------------------------------------------------------------------- solve
class _View(NamedTuple):
    name: str
    cost: float
    grids: tuple[Grid, ...]


def _background(inputs: list[Grid]) -> list[int]:
    if all(any(0 in r for r in g) for g in inputs):
        return [0] * len(inputs)
    common = [_majority(g, 0) for g in inputs]
    return common


def _views(inputs: list[Grid], bgs: list[int], depth: int, limit: int = 1500) -> Iterator[_View]:
    start = _View("input", 0.0, tuple(inputs))
    seen = {start.grids}
    yield start
    layer = [start]
    for level in range(depth):
        grown = []
        for view in layer:
            for step in STEPS:
                made = []
                for g, bg in zip(view.grids, bgs, strict=True):
                    out = step.fn(g, bg)
                    if not _ok(out):
                        break
                    made.append(out)
                else:
                    key = tuple(made)
                    if key in seen:
                        continue
                    seen.add(key)
                    name = step.name if level == 0 else f"{view.name}, then {step.name}"
                    new = _View(name, view.cost + step.cost + 0.5 * level, key)
                    grown.append(new)
                    yield new
                    if len(seen) >= limit:
                        return
        # expand small, simple views first
        layer = sorted(grown, key=lambda v: (v.cost, sum(len(g) * len(g[0]) for g in v.grids)))


def _recolour(view: _View, outputs: list[Grid]) -> Rule | None:
    n = len(outputs)
    swap: dict[int, int] = {}
    for a, b in zip(view.grids, outputs, strict=False):
        if _shape(a) != _shape(b):
            return None
        for x, y in zip(a, b, strict=True):
            for p, q in zip(x, y, strict=True):
                if swap.setdefault(p, q) != q:
                    return None
    changed = sum(k != v for k, v in swap.items())
    if any(v not in swap for g in view.grids[n:] for r in g for v in r):
        if changed:
            return None
        swap.update({v: v for v in range(10) if v not in swap})
    name = view.name + ("" if not changed else ", recolour " + ", ".join(f"{k}>{v}" for k, v in sorted(swap.items()) if k != v))
    return Rule(name, view.cost + changed * 0.8, tuple(_map(g, swap.__getitem__) for g in view.grids[n:]))


def _output_shapes(inputs: list[Grid], outputs: list[Grid], views: list[_View], bgs: list[int]) -> list[list[tuple[int, int]]]:
    """Guesses for every grid's output shape that agree with the demonstrations, likeliest first."""
    n = len(outputs)
    want = [_shape(o) for o in outputs]
    out: list[list[tuple[int, int]]] = []

    def add(shapes: list[tuple[int, int]]) -> None:
        if (shapes[:n] == want and shapes not in out
                and all(0 < h <= MAX_SIDE and 0 < w <= MAX_SIDE for h, w in shapes)):
            out.append(shapes)
    ins = [_shape(g) for g in inputs]
    add(ins)
    if len(set(want)) == 1:
        add([want[0]] * len(inputs))
    ky, kx = want[0][0] / ins[0][0], want[0][1] / ins[0][1]
    add([(round(h * ky), round(w * kx)) for h, w in ins])
    add([(h * h, w * w) for h, w in ins])
    for view in views:
        add([_shape(g) for g in view.grids])
        if len(out) >= 4:
            break
    numbers = [_grid_numbers(g, b) for g, b in zip(inputs, bgs, strict=True)]
    for key in numbers[0]:
        ns = [x.get(key, 0) for x in numbers]
        add([(k, k) for k in ns])
        add([(1, k) for k in ns])
        add([(k, 1) for k in ns])
        add([(h * k, w * k) for (h, w), k in zip(ins, ns, strict=True)])
        add([(k, want[0][1]) for k in ns])
        add([(want[0][0], k) for k in ns])
    return out


def _learn(inputs: list[Grid], outputs: list[Grid], bgs: list[int], shapes: list[tuple[int, int]],
           views: list[_View]) -> list[Rule]:
    n = len(outputs)
    fitting = [v for v in views if [_shape(g) for g in v.grids] == shapes]
    ins = [_shape(g) for g in inputs]
    ratios = {(h / a, w / b) for (h, w), (a, b) in zip(shapes, ins, strict=True)}
    for ky, kx in ratios if len(ratios) == 1 else ():
        if ky >= 1 and kx >= 1 and ky * kx > 1 and ky.is_integer() and kx.is_integer():
            for name, fn in (("enlarged input", _upscale(int(ky), int(kx))), ("tiled input", _tile(int(ky), int(kx), "plain")),
                             ("mirror-tiled input", _tile(int(ky), int(kx), "mirror"))):
                made = tuple(fn(g, b) for g, b in zip(inputs, bgs, strict=True))
                fitting.insert(0, _View(name, 1.0, made))  # type: ignore[arg-type]
    if [(a * a, b * b) for a, b in ins] == shapes and ins != shapes:
        fitting.insert(0, _View("enlarged input", 1.0, tuple(_upscale(*_shape(g))(g, 0) for g in inputs)))  # type: ignore
        fitting.insert(1, _View("tiled input", 1.0, tuple(_tile(*_shape(g), "plain")(g, 0) for g in inputs)))  # type: ignore
    unique: list[_View] = []
    for v in sorted(fitting, key=lambda v: v.cost):
        if all(u.grids != v.grids for u in unique):
            unique.append(v)
    cells = sum(h * w for h, w in shapes)
    facts = Facts(shapes, n)
    _place_facts(facts, inputs, bgs)
    deep = 1 if ins == shapes else 3 if cells < 1500 else 2
    for v in unique[:deep]:
        _layer_facts(facts, list(v.grids), bgs, v.name, 0.6 + v.cost * 0.5)
    for v in unique[deep:36]:
        flat = _concat([_concat(g) for g in v.grids])
        facts.source(v.name, 0.8 + v.cost * 0.6, flat)
        facts.category(f"{v.name} colour", 1.4 + v.cost * 0.6, flat)
    target = _concat([_concat(o) for o in outputs])
    learner = Learner(facts, target)
    train = facts.train
    test = learner.full & ~train
    rules: list[Rule] = []
    seen = set()
    for found in learner.search(train):
        colours = learner.apply(found, test)
        if colours is None:
            continue
        grids, at = [], 0
        for k, (h, w) in enumerate(shapes):
            if k >= n:
                grids.append(tuple(tuple(colours[at + r * w:at + r * w + w]) for r in range(h)))
            at += h * w
        key = tuple(grids)
        if key in seen:
            continue
        seen.add(key)
        # later rules are only second attempts, so they share the first one's agreement
        agreement = rules[0].agreement if rules else _agreement(learner, shapes, n, target)
        rules.append(Rule(learner.describe(found), found.cost + 1.0, key, agreement))
        if len(rules) >= 4:
            break
    if cells <= GROWTH_CELLS and not any(r.agreement == 1 or r.cost < 6 for r in rules):
        rules += _grow(learner, target, shapes, n, bgs)
    return rules


def _agreement(learner: Learner, shapes: list[tuple[int, int]], n: int, target: list[int]) -> float | None:
    """Re-learn without each demonstration and check the rule on the one left out."""
    if n < 2:
        return None
    hits, at = 0, 0
    for k in range(n):
        size = shapes[k][0] * shapes[k][1]
        held = ((1 << size) - 1) << at
        rules = learner.search(learner.facts.train & ~held)
        got = learner.apply(rules[0], held) if rules else None
        hits += got is not None and got[at:at + size] == target[at:at + size]
        at += size
    return hits / n


def solve(train: Sequence[dict[str, Any]], test_inputs: Sequence[Sequence[Sequence[int]]], *,
          depth: int = DEPTH, learn: bool = True) -> Solution:
    """Search for rules that reproduce every demonstration; ``Solution.rules`` is empty if none is found."""
    inputs = [freeze(p["input"]) for p in train] + [freeze(g) for g in test_inputs]
    outputs = [freeze(p["output"]) for p in train]
    if not outputs or not all(_ok(g) for g in (*inputs, *outputs)):
        return Solution()
    bgs = _background(inputs)
    rules: list[Rule] = []
    views = []
    for view in _views(inputs, bgs, depth):
        views.append(view)
        rule = _recolour(view, outputs)
        if rule is not None:
            rules.append(rule)
    stamp = _stamp(inputs, outputs, bgs)
    if stamp is not None:
        rules.append(stamp)
    if learn and not any(r.cost <= 3 for r in rules):
        simple = [v for v in views if v.cost <= 4.2]
        for shapes in _output_shapes(inputs, outputs, simple, bgs)[:2]:
            rules += _learn(inputs, outputs, bgs, shapes, simple)
    best: dict[tuple[Grid, ...], Rule] = {}
    for rule in sorted(rules, key=lambda r: r.rank):
        best.setdefault(rule.outputs, rule)
    return Solution(list(best.values()))
