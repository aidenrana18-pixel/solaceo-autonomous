#!/usr/bin/env python3
"""Score the model-free bar measuring on ChartQA's *validation* charts. No model, no network, $0.

    python scripts/eval_chart_bars.py --data VAL_DIR --out DIR

``--data`` holds the validation split's ``annotations/`` and ``png/`` folders from the ChartQA release
(huggingface.co/datasets/ahmed-masry/ChartQA). The test split feeds the frozen benchmark: never use it here.
Charts are split in two halves by a fixed shuffle: ``design`` was used while building, ``heldout`` was not.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import Counter
from hashlib import sha256
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from solaceo_autonomous import picture_reading as pr  # noqa: E402

EDGE = 5  # the published boxes sit a few pixels off the drawn bars


def _number(text: object) -> float | None:
    try:
        return float(str(text).replace(",", "").replace("%", ""))
    except ValueError:
        return None


def score(paths: tuple[Path, Path]) -> dict | None:
    note, image = paths
    chart = json.loads(note.read_text(encoding="utf-8"))
    truth = [(*(float(b[k]) for k in "xywh"), _number(y)) for m in chart["models"]
             for b, y in zip(m.get("bboxes", []), m.get("y", []), strict=False) if b]
    truth = [t for t in truth if t[2] >= 3 and t[3] >= 3 and t[4] is not None]
    # some charts have boxes around the printed numbers instead of the bars: nothing to compare with
    if len(truth) < 2 or all(t[2] <= 40 and t[3] <= 16 for t in truth):
        return None
    found = pr.find_bars(pr.decode_png(image.read_bytes()))
    pairs, used = [], set()
    for x, y, w, h, value in truth if found else ():
        off = [(max(abs(b.x - x), abs(b.y - y), abs(b.x + b.w - x - w), abs(b.y + b.h - y - h)), i)
               for i, b in enumerate(found.bars) if i not in used]
        if off and min(off)[0] <= EDGE:
            used.add(min(off)[1])
            pairs.append((found.lengths()[min(off)[1]], value))
    return {"id": note.stem, "labelled": len(truth), "found": len(found.bars) if found else 0, "pairs": pairs}


def summary(rows: list[dict]) -> dict:
    out: Counter = Counter()
    rng = random.Random(3)
    for r in rows:
        lengths, values = [p[0] for p in r["pairs"]], [p[1] for p in r["pairs"]]
        out.update(charts=1, labelled=r["labelled"], found=r["found"], matched=len(values),
                   charts_exact=r["labelled"] == r["found"] == len(values))
        if len(values) >= 2:  # one value known (the longest bar's): how many others follow within 5%?
            top = max(range(len(lengths)), key=lambda i: lengths[i])
            for i, v in enumerate(values):
                if i != top and v:
                    out["others"] += 1
                    out["others_within_5pct"] += abs(abs(values[top]) / lengths[top] * lengths[i] - abs(v)) <= 0.05 * abs(v)
        if len(values) >= 4 and all(values):  # make one reading wrong: is it noticed?
            out["check_charts"] += 1
            doubts = pr.check_values(values, lengths)
            out["check_false_alarms"] += bool(doubts)
            i = rng.randrange(len(values))
            wrong = [v * rng.choice([.5, .7, .8, 1.2, 1.4, 2]) if k == i else v for k, v in enumerate(values)]
            hit = [d for d in pr.check_values(wrong, lengths) or [] if d.index == i]
            out["check_caught"] += bool(hit)
            out["check_repaired_within_5pct"] += bool(hit) and abs(hit[0].implied - values[i]) <= 0.05 * abs(values[i])
    return dict(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    names = [p.stem for p in sorted((args.data / "annotations").glob("*.json"))
             if json.loads(p.read_text(encoding="utf-8"))["type"] in ("v_bar", "h_bar")]
    random.Random(7).shuffle(names)
    report = {"reader_sha256": sha256(Path(pr.__file__).read_bytes()).hexdigest(), "parts": {}}
    with Pool(os.cpu_count()) as pool:
        for part, ids in (("design", names[:len(names) // 2]), ("heldout", names[len(names) // 2:])):
            rows = pool.map(score, [(args.data / "annotations" / f"{n}.json", args.data / "png" / f"{n}.png") for n in ids])
            report["parts"][part] = {"bar_charts": len(ids), **summary([r for r in rows if r])}
            print(part, report["parts"][part])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "chart_bars.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
