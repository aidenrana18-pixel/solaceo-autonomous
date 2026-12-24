"""PNG decoding, bar measuring, checking readings against bars, and reading puzzle pictures."""
from __future__ import annotations

import struct
import zlib

import pytest

from solaceo_autonomous import picture_reading as pr
from solaceo_autonomous.campaign import chartqa

WHITE, BLUE, NAVY, GREY = (255, 255, 255), (40, 118, 221), (15, 40, 62), (120, 120, 120)


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _png(rows: list[bytes], width: int, colour: int, filters=(0,), extra: bytes = b"", depth: int = 8) -> bytes:
    """Encode raw scanlines, cycling through the PNG filter types."""
    step = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    body, above = b"", bytes(len(rows[0]))
    for y, row in enumerate(rows):
        kind, line = filters[y % len(filters)], bytearray()
        for i, v in enumerate(row):
            a, b, c = (row[i - step] if i >= step else 0), above[i], (above[i - step] if i >= step else 0)
            p = a + b - c
            paeth = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            line.append((v - {0: 0, 1: a, 2: b, 3: (a + b) // 2, 4: paeth}[kind]) & 255)
        body, above = body + bytes([kind]) + bytes(line), row
    head = struct.pack(">IIBBBBB", width, len(rows), depth, colour, 0, 0, 0)
    return pr.PNG_MAGIC + _chunk(b"IHDR", head) + extra + _chunk(b"IDAT", zlib.compress(body)) + _chunk(b"IEND", b"")


def _encode(picture: pr.Picture) -> bytes:
    return _png([bytes(v for p in row for v in p) for row in picture], len(picture[0]), 2, (0, 1, 2, 3, 4))


def _canvas(w: int, h: int) -> pr.Picture:
    return [[WHITE] * w for _ in range(h)]


def _box(picture: pr.Picture, x: int, y: int, w: int, h: int, colour: pr.Pixel) -> None:
    for r in range(y, y + h):
        picture[r][x:x + w] = [colour] * w


def test_png_round_trip_with_every_filter_and_colour_type():
    picture = [[((x * 7 + y) % 256, (x * y) % 256, (y * 31) % 256) for x in range(13)] for y in range(11)]
    assert pr.decode_png(_encode(picture)) == picture
    assert pr.decode_png(_png([bytes([0, 200])], 2, 0)) == [[(0, 0, 0), (200, 200, 200)]]
    assert pr.decode_png(_png([bytes([0, 255, 0, 0])], 2, 4)) == [[(0, 0, 0), WHITE]]
    assert pr.decode_png(_png([bytes([9, 8, 7, 255, 9, 8, 7, 0])], 2, 6)) == [[(9, 8, 7), WHITE]]
    palette = _chunk(b"PLTE", bytes([1, 2, 3, 4, 5, 6])) + _chunk(b"tRNS", bytes([255, 0]))
    assert pr.decode_png(_png([bytes([0, 1])], 2, 3, extra=palette)) == [[(1, 2, 3), WHITE]]


@pytest.mark.parametrize("data", [
    b"\xff\xd8 a jpeg", pr.PNG_MAGIC, _png([bytes([0, 0])], 1, 0, depth=16), _png([bytes([5])], 1, 3),
    _png([bytes([1, 2, 3])], 1, 2).replace(b"IDAT", b"IDAX"),
    pr.PNG_MAGIC + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)) + _chunk(b"IDAT", b"junk"),
    pr.PNG_MAGIC + _chunk(b"IHDR", struct.pack(">IIBBBBB", 99999, 99999, 8, 0, 0, 0, 0)),
    pr.PNG_MAGIC + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)) + _chunk(b"IDAT", zlib.compress(b"\x09\x00")),
])
def test_unreadable_pictures_are_refused(data):
    with pytest.raises(pr.PictureError):
        pr.decode_png(data)


def test_upright_stacked_bars_with_a_number_printed_inside():
    p = _canvas(200, 140)
    for x, low, high in ((20, 40, 20), (70, 60, 30), (120, 25, 50)):
        _box(p, x, 120 - low, 30, low, BLUE)
        _box(p, x, 120 - low - high, 30, high, NAVY)
    _box(p, 80, 85, 10, 6, WHITE)  # a printed number
    _box(p, 170, 10, 8, 8, BLUE)  # a legend marker
    found = pr.find_bars(p)
    assert found is not None and found.upright
    assert found.lengths() == [40, 20, 60, 30, 25, 50]
    assert [b.colour for b in found.bars[:2]] == [BLUE, NAVY]


def test_sideways_bars_cut_by_grid_lines_and_pointing_both_ways():
    p = _canvas(220, 120)
    for y, right, left in ((10, 90, 30), (40, 50, 60), (70, 70, 20)):
        _box(p, 100, y, right, 18, BLUE)
        _box(p, 100 - left, y, left, 18, NAVY)
    for y in range(10, 88):
        if p[y][130] == BLUE:
            p[y][130] = (60, 130, 230)
    found = pr.find_bars(p)
    assert found is not None and not found.upright
    assert sorted(found.lengths()) == [20, 30, 50, 60, 70, 90]


def test_no_bars():
    assert pr.find_bars(_canvas(50, 50)) is None
    p = _canvas(60, 60)
    for x in (5, 25, 45):
        _box(p, x, 5, 10, 10, BLUE)  # markers only
    assert pr.find_bars(p) is None


def test_check_values_finds_the_misread_bar():
    lengths = [100, 50, 80, 20]
    assert pr.check_values([10, 5, 8, 2], lengths) == []
    (doubt,) = pr.check_values([10, 5, 3, 2], lengths)
    assert (doubt.index, doubt.read) == (2, 3) and doubt.implied == pytest.approx(8)
    (doubt,) = pr.check_values([10, 5, -3, 2], lengths)
    assert doubt.implied == pytest.approx(-8)
    assert pr.check_values([1, 7, 3, 9], lengths) is None  # no scale fits
    assert pr.check_values([1, 2], [1, 2]) is None and pr.check_values([0, 0, 0], [1, 2, 3]) is None


@pytest.mark.parametrize(("line", "margin"), [(2, 0), (1, 9), (0, 0)])
def test_read_grid(line, margin):
    grid = [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9, 0, 1]]
    cell = 7
    p = _canvas(4 * (cell + line) + line + 2 * margin, 3 * (cell + line) + line + 2 * margin)
    if line:
        _box(p, margin, margin, len(p[0]) - 2 * margin, len(p) - 2 * margin, (85, 85, 85))
    for r, row in enumerate(grid):
        for c, v in enumerate(row):
            _box(p, margin + line + c * (cell + line), margin + line + r * (cell + line), cell, cell, pr.PUZZLE_COLOURS[v])
    assert pr.read_grid(pr.decode_png(_encode(p))) == grid


def test_read_grid_refuses_other_pictures():
    p = [[((x * 37 + y * 11) % 256, (x * y) % 256, (x + y * 53) % 256) for x in range(67)] for y in range(61)]
    with pytest.raises(pr.PictureError):
        pr.read_grid(p)
    with pytest.raises(pr.PictureError, match="colour"):
        pr.read_grid([[(200, 200, 60)] * 10 for _ in range(10)])


def test_chart_arm_can_use_the_measurements(tmp_path):
    import json
    p = _canvas(120, 100)
    for x, n in ((10, 30), (45, 60), (80, 45)):
        _box(p, x, 90 - n, 20, n, BLUE)
    folder = tmp_path / "inputs" / chartqa.NAME / "images"
    folder.mkdir(parents=True)
    (folder / "a.png").write_bytes(_encode(p))
    prompts = []

    def call(prompt, *_):
        prompts.append(prompt)
        return json.dumps({"table": [], "expression": "", "answer": "45"})
    task = {"question": "How tall is the last bar?", "image": "a.png"}
    chartqa.run_task(task, "s", {"measure_bars": True}, call, None, tmp_path)
    chartqa.run_task(task, "s", {}, call, None, tmp_path)
    assert "2. colour #2876dd, x=45, length 60" in prompts[0] and "measured" not in prompts[1]
    assert prompts[1] == chartqa.solaceo_prompt(task["question"])  # off by default: the prompt is unchanged
    assert chartqa.bar_notes(b"\xff\xd8 jpeg") == "" and chartqa.bar_notes(_encode(_canvas(40, 40))) == ""
