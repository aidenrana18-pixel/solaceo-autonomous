"""Draw fresh tasks from what ``three_tracks`` kept in reserve. Which tasks they are is not looked at before the run.

    python draw.py --data DIR --out DIR [--kinds software spreadsheet research]

Kept: the first in drawn order whose published solution passes here and where doing nothing fails, up to the size. No agent is involved.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRACKS = HERE.parent / "three_tracks"
sys.path.insert(0, str(TRACKS))
import draw as base  # type: ignore[import-not-found]  # noqa: E402  (this folder's own draw.py is hidden by the line above)

SEED = 20261224
SIZE = {"software": 25, "spreadsheet": 30, "research": 30}


def reserve(kind: str) -> list[str]:
    ids = json.loads((TRACKS / "tasks/reserve.ids.json").read_text())
    if kind != "research":
        return list(ids[kind])
    from scienceworld import ScienceWorldEnv
    used = {i for name in ("practice", "baseline") for i in json.loads((TRACKS / f"tasks/{name}.ids.json").read_text())["research"]}
    lab, out = ScienceWorldEnv(""), []
    for name in lab.get_task_names():
        lab.load(name, 0, "")
        out += [f"{name}:{v}" for v in lab.get_variations_train() if f"{name}:{v}" not in used]
    lab.close()
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--kinds", nargs="+", default=list(SIZE))
    a = parser.parse_args()
    os.environ["TRACKS_DATA"] = str(a.data.resolve())
    a.out.mkdir(parents=True, exist_ok=True)
    for kind in a.kinds:
        ids = sorted(reserve(kind))
        random.Random(f"{SEED}-{kind}").shuffle(ids)
        if kind == "research":  # one of each of the 30 kinds, with up to three to fall back on
            rows = defaultdict(list)
            for i in ids:
                rows[i.split(":")[0]].append(i)
            ids = [r[n] for n in range(3) for _, r in sorted(rows.items()) if len(r) > n]
        kept, dropped, have = [], {}, set()
        with ProcessPoolExecutor(2) as pool:
            while ids and len(kept) < SIZE[kind]:
                batch, ids = ids[:SIZE[kind] - len(kept)], ids[SIZE[kind] - len(kept):]
                batch = [i for i in batch if kind != "research" or i.split(":")[0] not in have]
                tasks, labels = base.build(kind, batch, a.data)
                for i, why in pool.map(base._check, [(kind, i, tasks[i], labels[i]) for i in tasks]):
                    if why:
                        dropped[i] = why
                    else:
                        kept.append(i)
                        have.add(i.split(":")[0])
        tasks, labels = base.build(kind, kept, a.data)
        for name, what in (("tasks", tasks), ("labels", labels), ("dropped", dropped)):
            base.write(a.out / f"{kind}.{name}.json", what)
        print(f"{kind}: {len(kept)} kept, {len(dropped)} set aside", flush=True)


if __name__ == "__main__":
    main()
