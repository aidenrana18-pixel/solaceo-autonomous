"""Can the proposer repair real faults from Solaceo's own history? The judge knows the later repair, the agent does not.

    PYTHONPATH=../../src python past_faults.py find REPO FAULTS.json
    PYTHONPATH=../../src python past_faults.py run REPO FAULTS.json OUT.json [COMMIT ...]

A fault is a commit since 10 December that changed at most 60 lines of src and brought a test that runs and fails on the older code. The agent gets
the older code, the first such test as the recorded failure, and the tests of the same file that passed. A repair counts if all tests that came with the commit pass,
and so do those that passed before, there and in every test file that names the changed module. (This last part was added after a first "repair" had only fooled
the tests of the bug.)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from solaceo_autonomous import candidate_path_policy, fix_proposer

SKIP = ("web_records", "page_guard")  # need a browser
TRACE = """
import json, os, sys, threading
root, seen = os.environ["SEEN_ROOT"], set()
def watch(frame, event, arg):
    name = frame.f_code.co_filename
    if not name.startswith(root): return None
    seen.add((name[len(root):], frame.f_lineno))
    return watch
def pytest_runtest_setup(item): seen.clear(); sys.settrace(watch); threading.settrace(watch)
def pytest_runtest_teardown(item):
    sys.settrace(None)
    with open(os.environ["SEEN_OUT"], "a") as f: f.write(json.dumps([item.nodeid, sorted(seen)]) + "\\n")
"""


def git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True).stdout


def checkout(repo: Path, commit: str, folder: str, old: Sequence[str] = ()) -> Path:
    """The commit's files, with the files in ``old`` as they were before it."""
    tree = Path(tempfile.mkdtemp(dir=folder))
    subprocess.run(f"git -C '{repo}' archive {commit} | tar x -C '{tree}'", shell=True, check=True)
    for file in old:
        before = subprocess.run(["git", "-C", str(repo), "show", f"{commit}^:{file}"], capture_output=True)
        if before.returncode:
            (tree / file).unlink(missing_ok=True)
        else:
            (tree / file).write_bytes(before.stdout)
    return tree


def pytest(tree: Path, tests: Sequence[str], seconds: int = 120, **env: str) -> dict[str, str]:
    """Test -> "passed", "failed" or "missing" (it needs a name that the older code does not have)."""
    command = [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", "--tb=line", "-rA", *(("-p", "seen_lines") if env else ()), *tests]
    try:
        text = subprocess.run(command, cwd=tree, capture_output=True, text=True, timeout=seconds,
                              env=os.environ | {"PYTHONPATH": f"{tree / 'src'}:{tree}", "PYTHONDONTWRITEBYTECODE": "1"} | env).stdout
    except subprocess.TimeoutExpired:
        return {}
    out = {m[1]: "passed" for m in re.finditer(r"(?m)^PASSED (\S+::\w+)", text)}
    for m in re.finditer(r"(?m)^(?:FAILED|ERROR) (\S+::\w+)\S*(.*)$", text):
        out[m[1]] = "missing" if re.search(r" - (Attr|Import|Module|Name)", m[0]) else "failed"
    return out


def find(repo: Path) -> list[dict[str, Any]]:
    def look(commit: str) -> dict[str, Any] | None:
        changed = [line.split("\t") for line in git(repo, "diff", "--numstat", f"{commit}^", commit).decode().splitlines()]
        src = [f for _, _, f in changed if f.startswith("src/") and f.endswith(".py")]
        tests = [f for _, _, f in changed if f.startswith("tests/test_") and f.endswith(".py") and not any(s in f for s in SKIP)]
        if not src or not tests or sum(int(a) + int(b) for a, b, f in changed if f in src) > 60:
            return None
        with tempfile.TemporaryDirectory() as tmp:
            after, before = pytest(checkout(repo, commit, tmp), tests), pytest(checkout(repo, commit, tmp, src), tests)
        came = [t for t, v in after.items() if v == "passed" and before.get(t) != "passed"]
        shown = next((t for t in came if before.get(t) == "failed"), None)
        return shown and {"commit": commit, "words": git(repo, "log", "-1", "--format=%s", commit).decode().strip(), "src": src, "tests": tests, "shown": shown,
                          "came_with_the_repair": came, "passed_before": [t for t, v in before.items() if v == "passed" and after.get(t) == "passed"]}
    commits = git(repo, "log", "--no-merges", "--since=2026-12-10", "--format=%h", "d915d0f", "--", "src").decode().split()
    with ThreadPoolExecutor(4) as pool:
        return [x for x in pool.map(look, commits) if x]


def attempt(repo: Path, fault: dict[str, Any]) -> dict[str, Any]:
    began = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        trees = [checkout(repo, fault["commit"], tmp, fault["src"]) for _ in range(4)]  # the agent's four copies
        file = fault["shown"].split("::")[0]
        near = [t for t in fault["passed_before"] if t.startswith(file + "::")][:20]
        (trees[0] / "seen_lines.py").write_text(TRACE)
        seen_out = Path(tmp) / "seen.jsonl"
        pytest(trees[0], [fault["shown"], *near], SEEN_ROOT=f"{trees[0]}/", SEEN_OUT=str(seen_out))
        lines: dict[str, dict[str, set[int]]] = {}
        for row in seen_out.read_text().splitlines() if seen_out.exists() else ():
            test, seen = json.loads(row)
            for name, line in seen:
                lines.setdefault(name, {}).setdefault(test.split("[")[0], set()).add(line)
        cases = [{"id": fault["shown"], "verdict": "wrong"}, *({"id": t, "verdict": "right"} for t in near)]
        found, tried = [], 0
        for name in sorted(lines, key=lambda n: -len(lines[n].get(fault["shown"], ()))):
            if not name.startswith("src/") or not lines[name].get(fault["shown"]) or candidate_path_policy.is_protected_candidate_path(name) and name not in fault["src"]:
                continue
            source = (trees[0] / name).read_text()

            def bench(changed: str | None, some: Sequence[dict[str, Any]], name: str = name, source: str = source) -> list[str]:
                tree = free.pop()
                (tree / name).write_text(changed or source)
                got = pytest(tree, [c["id"] for c in some], 80)
                (tree / name).write_text(source)
                free.append(tree)
                return ["right" if got.get(c["id"]) == "passed" else "wrong" for c in some]

            free = list(trees)
            ideas = fix_proposer.condition_ideas(source, cases, [lines[name].get(c["id"], set()) for c in cases], 60)
            tried += len(ideas)
            with ThreadPoolExecutor(4) as pool:
                works = list(pool.map(lambda idea: bench(idea.source, cases[:1]) == ["right"] and "wrong" not in bench(idea.source, cases), ideas))
            found += [(name, idea, source) for idea, ok in zip(ideas, works, strict=True) if ok]
        rows = []
        for name, idea, source in found[:5]:  # the judge: all tests that came with the real repair, and those that passed before
            tree = trees[0]
            (tree / name).write_text(source)
            also = [str(t.relative_to(tree)) for t in sorted((tree / "tests").glob("test_*.py")) if Path(name).stem in t.read_text() and not any(s in t.name for s in SKIP)]
            fine = [t for t, v in pytest(tree, also, 240).items() if v == "passed"]
            (tree / name).write_text(idea.source)
            got = pytest(tree, sorted({*fault["tests"], *also}), 240)
            (tree / name).write_text(source)
            fix = fix_proposer.Fix(idea.words, idea.source, (), ())
            rows.append({"file": name, "words": idea.words, "diff": fix.diff(source, name), "new_tests_pass": all(got.get(t) == "passed" for t in fault["came_with_the_repair"]),
                         "old_tests_pass": all(got.get(t) == "passed" for t in (*fault["passed_before"], *fine))})
    return {**{k: fault[k] for k in ("commit", "words", "src", "shown")}, "hidden_tests": len(fault["came_with_the_repair"]) - 1, "reaches_the_faulty_file": any(lines.get(name, {}).get(fault["shown"]) for name in fault["src"]), "tried": tried, "proposals": rows,
            "repaired": bool(rows) and rows[0]["new_tests_pass"] and rows[0]["old_tests_pass"], "seconds": round(time.time() - began)}


def main() -> None:
    repo, faults = Path(sys.argv[2]).resolve(), Path(sys.argv[3])
    if sys.argv[1] == "find":
        found = find(repo)
        faults.write_text(json.dumps(found, indent=1) + "\n")
        print(len(found), "faults")
        return
    rows = []
    for fault in json.loads(faults.read_text()):
        if sys.argv[5:] and fault["commit"] not in sys.argv[5:]:
            continue
        rows.append(attempt(repo, fault))
        print(rows[-1]["commit"], rows[-1]["tried"], len(rows[-1]["proposals"]), rows[-1]["repaired"], rows[-1]["seconds"], flush=True)
        Path(sys.argv[4]).write_text(json.dumps(rows, indent=1) + "\n")


if __name__ == "__main__":
    main()
