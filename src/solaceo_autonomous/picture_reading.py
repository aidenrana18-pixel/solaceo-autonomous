"""Read exact facts out of pictures with plain code: no model, no OCR, standard library only.

* ``decode_png`` turns a PNG into rows of RGB pixels.
* ``find_bars`` measures the bars of a bar chart in pixels, including stacked and grouped ones.
* ``check_values`` compares values someone read off a chart with the measured bars, and says which
  readings do not fit and what the bar's length implies instead.
* ``read_grid`` turns a picture of a puzzle grid into numbers for ``grid_puzzles``.

A vision model is good at finding the right label and poor at judging lengths; these measurements are
meant to be laid beside its reading, not to replace it. They contain no axis values: a length becomes a
value only once at least one bar's value is known.
"""
from __future__ import annotations

import struct
import zlib
from collections import Counter
from collections.abc import Sequence
from typing import NamedTuple

Pixel = tuple[int, int, int]
Picture = list[list[Pixel]]
MAX_PIXELS = 4_000_000
CUT = 20  # pixels of a bar that a printed number may hide
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# the ten colours of the ARC puzzles' own viewer
PUZZLE_COLOURS: tuple[Pixel, ...] = (
    (0, 0, 0), (0, 116, 217), (255, 65, 54), (46, 204, 64), (255, 220, 0), (170, 170, 170), (240, 18, 190),
    (255, 133, 27), (127, 219, 255), (135, 12, 37))


class PictureError(ValueError):
    """The picture is not one this module can read."""


# --------------------------------------------------------------------------------------- PNG
def decode_png(data: bytes) -> Picture:
    """Decode an 8-bit, non-interlaced PNG; transparency is laid over white."""
    if data[:8] != PNG_MAGIC:
        raise PictureError("not a PNG")
    at, body, palette, alpha, head = 8, bytearray(), b"", b"", None
    while at + 8 <= len(data):
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        chunk = data[at + 8:at + 8 + size]
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"PLTE":
            palette = chunk
        elif kind == b"tRNS":
            alpha = chunk
        elif kind == b"IDAT":
            body += chunk
        elif kind == b"IEND":
            break
        at += 12 + size
    if head is None:
        raise PictureError("no image header")
    width, height, depth, colour, _, _, interlaced = head
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if channels is None or depth != 8 or interlaced:
        raise PictureError("only 8-bit, non-interlaced PNGs are supported")
    if not 0 < width * height <= MAX_PIXELS:
        raise PictureError("picture is empty or too large")
    stride = width * channels
    expected = (stride + 1) * height
    try:
        raw = zlib.decompressobj().decompress(bytes(body), expected)
    except zlib.error as exc:
        raise PictureError("damaged image data") from exc
    if len(raw) < expected:
        raise PictureError("image data ends early")
    rows, before = [], bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        line = _unfilter(raw[start], bytearray(raw[start + 1:start + 1 + stride]), before, channels)
        rows.append(_pixels(line, colour, palette, alpha))
        before = line
    return rows


def _unfilter(kind: int, line: bytearray, above: bytearray, step: int) -> bytearray:
    n = len(line)
    if kind == 1:
        for i in range(step, n):
            line[i] = (line[i] + line[i - step]) & 255
    elif kind == 2:
        for i in range(n):
            line[i] = (line[i] + above[i]) & 255
    elif kind == 3:
        for i in range(n):
            line[i] = (line[i] + ((line[i - step] if i >= step else 0) + above[i]) // 2) & 255
    elif kind == 4:
        for i in range(n):
            a, b, c = (line[i - step], above[i], above[i - step]) if i >= step else (0, above[i], 0)
            p = a + b - c
            da, db, dc = abs(p - a), abs(p - b), abs(p - c)
            line[i] = (line[i] + (a if da <= db and da <= dc else b if db <= dc else c)) & 255
    elif kind:
        raise PictureError("unknown PNG filter")
    return line


def _pixels(line: bytearray, colour: int, palette: bytes, alpha: bytes) -> list[Pixel]:
    if colour == 2:
        return list(zip(line[0::3], line[1::3], line[2::3], strict=True))
    if colour == 0:
        return [(v, v, v) for v in line]
    if colour == 3:
        if any(3 * v + 2 >= len(palette) for v in set(line)):
            raise PictureError("colour outside the palette")
        table = {v: _over_white(palette[3 * v:3 * v + 3], alpha[v] if v < len(alpha) else 255) for v in set(line)}
        return [table[v] for v in line]
    if colour == 4:
        return [_over_white((v, v, v), a) for v, a in zip(line[0::2], line[1::2], strict=True)]
    return [(r, g, b) if a == 255 else _over_white((r, g, b), a)
            for r, g, b, a in zip(line[0::4], line[1::4], line[2::4], line[3::4], strict=True)]


def _over_white(rgb: Sequence[int], a: int) -> Pixel:
    r, g, b = ((v * a + 255 * (255 - a)) // 255 for v in rgb)
    return r, g, b


# -------------------------------------------------------------------------------------- bars
class Bar(NamedTuple):
    x: int
    y: int
    w: int
    h: int
    colour: Pixel


class Bars(NamedTuple):
    upright: bool
    bars: tuple[Bar, ...]  # in reading order: along the axis, then away from it

    def lengths(self) -> list[int]:
        return [b.h if self.upright else b.w for b in self.bars]


def _gap(a: Pixel, b: Pixel) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2]))


def _solid_boxes(picture: Picture, backdrop: Pixel, least: int = 3) -> list[Bar]:
    """Rectangles of one exact colour; a printed number inside a bar does not break it."""
    h = len(picture)
    live: dict[tuple[int, int, Pixel], int] = {}
    boxes: dict[tuple[int, int, Pixel], list[tuple[int, int]]] = {}
    for y in range(h + 1):
        runs = set()
        if y < h:
            row, start = picture[y], 0
            for x in range(1, len(row) + 1):
                if x == len(row) or row[x] != row[start]:
                    if x - start >= least and _gap(row[start], backdrop) > 24:
                        runs.add((start, x, row[start]))
                    start = x
        for key in [k for k in live if k not in runs]:
            boxes.setdefault(key, []).append((live.pop(key), y))
        for key in runs:
            live.setdefault(key, y)
    out = []
    for (x0, x1, colour), spans in boxes.items():
        spans.sort()
        joined = [spans[0]]
        for a, b in spans[1:]:
            top, bottom = joined[-1]
            # rows interrupted by text still have the bar's colour at both of its sides
            if all(picture[y][x0] == colour and picture[y][x1 - 1] == colour for y in range(bottom, a)):
                joined[-1] = (top, b)
            else:
                joined.append((a, b))
        out += [Bar(x0, a, x1 - x0, b - a, colour) for a, b in joined if b - a >= least]
    return out


def _rejoin(boxes: list[Bar], upright: bool) -> list[Bar]:
    """Put back together bars cut by a grid line or by a printed number wider than the bar."""
    rows: dict[tuple[int, int], list[Bar]] = {}
    for b in boxes:
        rows.setdefault((b.x, b.w) if upright else (b.y, b.h), []).append(b)
    keys = sorted(rows)
    for key in keys:  # the cut can shift an edge by one pixel
        for near in ((key[0], key[1] + 1), (key[0] - 1, key[1] + 1), (key[0] + 1, key[1] - 1)):
            if key in rows and near in rows and near != key:
                rows[near] += rows.pop(key)
    out = []
    for parts in rows.values():
        parts.sort(key=lambda b: b.y if upright else b.x)
        joined = [parts[0]]
        for b in parts[1:]:
            a = joined[-1]
            space = b.y - a.y - a.h if upright else b.x - a.x - a.w
            if a.colour == b.colour and 0 <= space <= CUT:
                joined[-1] = (a._replace(h=b.y + b.h - a.y) if upright else a._replace(w=b.x + b.w - a.x))
            else:
                joined.append(b)
        out += joined
    return out


def _inside(a: Bar, b: Bar) -> bool:
    """Whether ``a`` lies in the larger ``b``, give or take one pixel."""
    return (a.w * a.h < b.w * b.h and b.x - 1 <= a.x and b.y - 1 <= a.y
            and a.x + a.w <= b.x + b.w + 1 and a.y + a.h <= b.y + b.h + 1)


def find_bars(picture: Picture) -> Bars | None:
    """The chart's bars, or None when nothing looks like a set of bars.

    Bars are solid rectangles with a common thickness that start from a shared base line or, when
    stacked, from the end of another bar.
    """
    backdrop = Counter(p for row in picture for p in row).most_common(1)[0][0]
    boxes = _solid_boxes(picture, backdrop)
    best: tuple[tuple[int, int], Bars] | None = None
    for upright in (True, False):
        thick = (lambda b: b.w) if upright else (lambda b: b.h)
        start = (lambda b: b.y + b.h) if upright else (lambda b: b.x)
        end = (lambda b: b.y) if upright else (lambda b: b.x + b.w)
        place = (lambda b: b.x) if upright else (lambda b: b.y)
        whole = _rejoin(boxes, upright)
        for size in sorted({thick(b) for b in whole if thick(b) >= 4}):
            group = [b for b in whole if abs(thick(b) - size) <= 1]
            bases = Counter(start(b) for b in group)
            base = max(bases, key=lambda v: (sum(n for u, n in bases.items() if abs(u - v) <= 1), bases[v]))
            found = [b for b in group if abs(start(b) - base) <= 1]
            for _ in range(12):  # stacked parts touch the end of a part already found, on the same place
                more = [b for b in group if b not in found and any(
                    abs(place(b) - place(f)) <= 1 and 0 <= abs(start(b) - end(f)) <= 3 for f in found)]
                # bars that point the other way from the same base line
                more += [b for b in group if b not in found and b not in more and abs(end(b) - base) <= 2]
                if not more:
                    break
                found += more
            found = [b for b in found if not any(_inside(b, o) for o in found)]
            longest = max((b.h if upright else b.w) for b in found)
            if len(found) < 2 or longest < 12 or longest < size * 0.3:
                continue
            if len({(b.w, b.h) for b in found}) == 1 and longest <= 24:
                continue  # legend markers
            area = sum(b.w * b.h for b in found)
            key = (area, len(found))
            if best is None or key > best[0]:
                ordered = sorted(found, key=lambda b: (place(b), abs(start(b) - base)))
                best = key, Bars(upright, tuple(ordered))
    return None if best is None else best[1]


class Doubt(NamedTuple):
    index: int
    read: float
    implied: float


def check_values(values: Sequence[float], lengths: Sequence[float], tolerance: float = 0.05,
                 slack: float = 2.0) -> list[Doubt] | None:
    """Readings that disagree with the bars' lengths; None when the two cannot be compared.

    The scale is the median value per pixel, weighted by length, so it holds while the readings of most of the
    drawn length are right.
    ``slack`` is the measuring error in pixels. Values are compared by size: bars below zero point the other way.
    """
    if len(values) != len(lengths) or len(values) < 3 or min(lengths, default=0) <= 0:
        return None
    # long bars fix the scale: one pixel matters less there
    ratios = sorted((abs(v) / n, n) for v, n in zip(values, lengths, strict=True))
    half, passed, scale = sum(lengths) / 2, 0.0, 0.0
    for scale, n in ratios:
        passed += n
        if passed >= half:
            break
    if scale <= 0:
        return None
    doubts = []
    for i, (v, n) in enumerate(zip(values, lengths, strict=True)):
        implied = scale * n
        if abs(abs(v) - implied) > max(tolerance * implied, slack * scale):
            doubts.append(Doubt(i, v, implied if v >= 0 else -implied))
    if len(doubts) * 2 >= len(values):
        return None  # no scale fits most bars: a broken axis, or the wrong bars
    return doubts


# -------------------------------------------------------------------------------------- grids
def _stripes(lines: list[Pixel | None]) -> list[tuple[int, int]] | None:
    """Cell spans between evenly spaced full-length lines of one colour."""
    colours = Counter(c for c in lines if c is not None)
    for colour, _ in sorted(colours.items(), key=lambda kv: (-kv[1], kv[0])):
        cells, start = [], None
        for i, c in enumerate([*lines, colour]):
            if c == colour:
                if start is not None:
                    cells.append((start, i))
                start = None
            elif start is None:
                start = i
        if cells and max(b - a for a, b in cells) - min(b - a for a, b in cells) <= 1 and cells[0][1] - cells[0][0] >= 2:
            gaps = {b[0] - a[1] for a, b in zip(cells, cells[1:], strict=False)}
            if not gaps or max(gaps) - min(gaps) <= 1:
                return cells
    return None


def _trim(picture: Picture) -> Picture:
    """Cut away a one-colour margin."""
    margin = picture[0][0]
    ys = [y for y, row in enumerate(picture) if any(p != margin for p in row)]
    xs = [x for x, col in enumerate(zip(*picture, strict=True)) if any(p != margin for p in col)]
    return [row[xs[0]:xs[-1] + 1] for row in picture[ys[0]:ys[-1] + 1]] if ys else picture


def read_grid(picture: Picture, colours: Sequence[Pixel] = PUZZLE_COLOURS, tolerance: int = 40) -> list[list[int]]:
    """Read a drawn puzzle grid, with or without lines between its cells and a plain margin around it.

    Without lines the cell size is a guess: a drawing made only of 2x2 blocks reads as a grid half the size.
    """
    try:
        return _read_grid(picture, colours, tolerance)
    except PictureError:
        inner = _trim(picture)
        if len(inner) == len(picture) and len(inner[0]) == len(picture[0]):
            raise
        return _read_grid(inner, colours, tolerance)


def _read_grid(picture: Picture, colours: Sequence[Pixel], tolerance: int) -> list[list[int]]:
    h, w = len(picture), len(picture[0])
    rows = _stripes([r[0] if all(p == r[0] for p in r) else None for r in picture])
    columns = list(zip(*picture, strict=True))
    cols = _stripes([c[0] if all(p == c[0] for p in c) else None for c in columns])
    if rows is None or cols is None or not _even(picture, rows, cols):
        rows = cols = None
        # no lines: the largest square cell that leaves every cell one colour
        for size in range(min(h, w), 1, -1):
            if h % size or w % size:
                continue
            ys, xs = ([(i, i + size) for i in range(0, n, size)] for n in (h, w))
            if len(ys) <= 30 and len(xs) <= 30 and _even(picture, ys, xs):
                rows, cols = ys, xs
                break
    if rows is None or cols is None or len(rows) > 30 or len(cols) > 30:
        raise PictureError("no regular grid found")
    out = []
    for a, b in rows:
        line = []
        for c, d in cols:
            pixel = picture[(a + b) // 2][(c + d) // 2]
            near = min(range(len(colours)), key=lambda k: _gap(colours[k], pixel))
            if _gap(colours[near], pixel) > tolerance:
                raise PictureError(f"unknown colour {pixel}")
            line.append(near)
        out.append(line)
    return out


def _even(picture: Picture, rows: list[tuple[int, int]], cols: list[tuple[int, int]]) -> bool:
    return all(all(p == picture[a][c] for p in picture[y][c:d]) for a, b in rows for y in range(a, b) for c, d in cols)
