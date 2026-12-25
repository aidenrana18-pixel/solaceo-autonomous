"""The agent's side: read recorded failures, write proposals. Runs as a user that can read its folder and write to OUT, nothing else.

    python agent.py TREE FOLDER DOMAIN OUT

TREE: a copy of Solaceo's code. FOLDER: cases.jsonl and the files to repeat them. OUT gets one .diff per proposal and proposals.json.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path


def main() -> None:
    tree, folder, domain, out = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
    sys.path[:0] = [str(tree / "src"), str(folder)]
    from cases import Bench

    from solaceo_autonomous import fix_proposer
    cases = [json.loads(line) for line in (folder / "cases.jsonl").read_text().splitlines()]
    began = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        copies = [Path(shutil.copytree(tree / "src", Path(tmp) / str(i) / "src", ignore=shutil.ignore_patterns("datasets", "runs", "__pycache__"))).parent
                  for i in range(fix_proposer.AT_ONCE + 1)]
        tried = []
        with Bench(copies.pop(), folder, domain) as now:
            path = f"src/solaceo_autonomous/{now.adapter.MODULE}.py"
            source = (tree / path).read_text()

            def bench(changed: str | None, some: Sequence[dict]) -> list[str]:
                if changed is None:
                    return now.verdicts(some)
                copy = copies.pop()
                (copy / path).write_text(changed)
                with Bench(copy, folder, domain, processes=1) as other:
                    got = other.verdicts(some)
                copies.append(copy)
                tried.append(1)
                return got

            def ran(some: Sequence[dict]) -> list[set[int]]:
                (copies[0] / path).write_text(source)
                with Bench(copies[0], folder, domain, watch=str(copies[0] / path)) as watched:
                    return watched.lines(some)

            fixes = fix_proposer.propose(source, cases, bench, ran)
    for i, fix in enumerate(fixes):
        (out / f"{domain}-{i:02}.diff").write_text(fix.diff(source, path))
    (out / "proposals.json").write_text(json.dumps({
        "domain": domain, "cases": len(cases), "sources_tried": len(tried), "seconds": round(time.time() - began),
        "proposals": [{"id": f"{domain}-{i:02}", "words": f.words, "repaired": f.repaired, "harmed": f.harmed} for i, f in enumerate(fixes)]}, indent=1) + "\n")


if __name__ == "__main__":
    main()
