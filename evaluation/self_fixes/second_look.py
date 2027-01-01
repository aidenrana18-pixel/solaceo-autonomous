"""The accepted fixes without some that a reviewer does not want, judged again on fresh 2. Fresh 2 is used by then: this checks the smaller change, it proves nothing new.

    PYTHONPATH=../../src python second_look.py TREE DATA PAIRS PROPOSALS RESULTS OUT WITHOUT...        WITHOUT: ids such as reader-01
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from judge import LEVEL, TESTS, Judge, joined


def main() -> None:
    tree, data, pair_folder, proposals, results, out = (Path(p).resolve() for p in sys.argv[1:7])
    without = set(sys.argv[7:])
    rows = json.loads((results / "each.json").read_text())
    chosen = [r["id"] for r in rows if r["accepted"] and r["domain"] == "reader" and r["id"] not in without]
    out.mkdir(exist_ok=True)
    diff = joined(tree, [next(proposals.glob(f"*/{i}.diff")).read_text() for i in chosen])
    judge = Judge(tree, data, pair_folder, "2")
    row = judge.weigh(diff, "reader", "reader-second-look", TESTS["reader"])
    if row.get("p", 1) >= LEVEL:
        row["failed"].append("no proven gain")
    (out / "each.json").write_text((results / "each.json").read_text())
    (out / "reader.diff").write_text(diff)
    (out / "reader-together.json").write_text(json.dumps({**row, "accepted": not row["failed"], "fixes": chosen, "left_out_by_the_reviewer": sorted(without),
                                                          "note": "second look, fresh 2 was already used"}, indent=1) + "\n")
    print(json.dumps({k: v for k, v in row.items() if not k.startswith("examples")}, indent=1))
    shutil.rmtree(judge.shared)


if __name__ == "__main__":
    main()
