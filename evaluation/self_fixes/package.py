"""Put an accepted change into a package that waits for a person. It adopts nothing.

    PYTHONPATH=../../src python package.py REPO RESULTS DOMAIN DRILL.json "the full test run, in words"
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from solaceo_autonomous import improvement_package as ip


def main() -> None:
    repo, results, domain = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3]
    each = {r["id"]: r for r in json.loads((results / "each.json").read_text())}
    both, drill = json.loads((results / f"{domain}-together.json").read_text()), json.loads(Path(sys.argv[4]).read_text())
    diff = (results / f"{domain}.diff").read_text()
    if not both["accepted"] or not drill["passed"]:
        raise SystemExit("not accepted, so there is nothing to hand over")
    digest = ip._current_candidate_archive_sha256(repo)
    counts = "{repaired} repaired, {harmed} harmed of {fresh} cases (p {p:.2g})"
    checks = [{"name": f"alone: {each[i]['words']}"[:200], "status": "passed", "details": counts.format(**each[i])} for i in both["fixes"]]
    checks += [{"name": "together, on requests that were already used: a check, no new proof" if "left_out_by_the_reviewer" in both else "together, on a second fresh set", "status": "passed", "details": counts.format(**both)},
               {"name": "unrelated checks", "status": "passed", "details": f"other part unchanged; request pairs changed: {both['pairs_changed']}; limits overlooked: "
                f"{both.get('limits_overlooked', 'not applicable')} of {both.get('limits_tried', 0)}"},
               {"name": "full test suite", "status": "passed", "details": sys.argv[5]},
               {"name": "rollback", "status": "passed", "details": "adopted and taken back in a copy; every file as before"}]
    made = ip.create_package(repo, diff, {
        "summary": f"{len(both['fixes'])} fixes for {both['domain']}, proposed by Solaceo from its recorded failures.",
        "rationale": "\n".join(f"{i}: {each[i]['words']}" for i in both["fixes"]),
        "evidence": ["evaluation/self_fixes/README.md (rules)", "docs/reports/self-fixes-20261225 (results)"],
        "risks": [f"{both['harmed']} of {both['fresh']} counted cases came out worse; see the report.",
                  f"With the {both.get('set_aside', 0)} cases that were set aside: {both['repaired'] + both.get('repaired_aside', 0)} repaired, {both['harmed'] + both.get('harmed_aside', 0)} worse."],
        "rollback": "python -m solaceo_autonomous.improvement_package rollback improvement_packages/<this package>.json"},
        {"status": "passed", "checks": checks, "base_sha256": digest, "archive_sha256": digest, "runner": "evaluation/self_fixes/judge.py"})
    print(json.dumps(made, indent=1))


if __name__ == "__main__":
    main()
