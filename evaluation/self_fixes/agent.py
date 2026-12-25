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
        copy = Path(shutil.copytree(tree / "src", Path(tmp) / "src", ignore=shutil.ignore_patterns("datasets", "runs", "__pycache__"))).parent
        with Bench(copy, folder, domain) as now:
            path = f"src/solaceo_autonomous/{now.adapter.MODULE}.py"
            source = (copy / path).read_text()
            tried = 0

            def bench(changed: str | None, some: Sequence[dict]) -> list[str]:
                nonlocal tried
                if changed is None:
                    return now.verdicts(some)
                tried += 1
                (copy / path).write_text(changed)
                with Bench(copy, folder, domain, processes=min(4, len(some) // 40 + 1)) as other:
                    got = other.verdicts(some)
                (copy / path).write_text(source)
                return got

            def ran(some: Sequence[dict]) -> list[set[int]]:
                with Bench(copy, folder, domain, watch=str(copy / path)) as watched:
                    return watched.lines(some)

            fixes = fix_proposer.propose(source, cases, bench, ran)
    for i, fix in enumerate(fixes):
        (out / f"{domain}-{i:02}.diff").write_text(fix.diff(source, path))
    (out / "proposals.json").write_text(json.dumps({
        "domain": domain, "cases": len(cases), "sources_tried": tried, "seconds": round(time.time() - began),
        "proposals": [{"id": f"{domain}-{i:02}", "words": f.words, "repaired": f.repaired} for i, f in enumerate(fixes)]}, indent=1) + "\n")


if __name__ == "__main__":
    main()
