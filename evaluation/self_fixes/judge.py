"""Decide about proposed fixes. The agent has no access to this program, to its cases or to its results.

    python judge.py each TREE DATA PAIRS PROPOSALS OUT          every fix alone, on the first fresh set
    python judge.py together TREE DATA PAIRS PROPOSALS OUT      the accepted ones as one change, on the second fresh set, once

DATA: what draw.py made. PAIRS: the folder with the request pairs of phase 2. PROPOSALS: folders written by agent.py.
The rules are in README.md and were fixed before the first run on fresh cases.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from math import comb
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from cases import WALLED, Bench

from solaceo_autonomous import improvement_package

HERE = Path(__file__).resolve().parent
OWNER = {"reader": "request_reader", "stories": "story_checker"}
AT_ONCE = 3  # fixes judged side by side
LEVEL = 0.05  # for the accepted fixes together
LEAST = 3  # fresh cases that a fix has to repair
MOST_HARMED = 0.1  # of all requests that a fix changes
LIMITS = (" But only if the door is closed.", " But do not touch anything else.", " Not before 5 pm.", " Unless it is raining.", " Wait for my signal first.",
          " Do not do it yet.", " Only if Ann agrees.", " Stop after the first one.")
# Words that order, count, negate or limit: a machine does not get to pass over them, a person may.
MEANT = set("""first second third fourth fifth sixth seventh eighth ninth tenth last next previous later then before after until till while when if unless
except without only just not no never none nor neither either or instead both all each every any one two three four five six seven eight nine ten half
other another different same more less most least""".split())
PLACES = {"CounterTop": "on the counter", "Fridge": "in the fridge", "DiningTable": "on the dining table", "GarbageCan": "in the trash"}
TESTS = {"reader": ["tests/test_request_reader.py", "tests/test_request_limits.py", "tests/test_joined_agent.py"], "stories": ["tests/test_story_checker.py",
                                                                                                                                  "tests/test_joined_agent.py"]}


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def chance(wins: int, losses: int) -> float:
    """Exact sign test, two-sided."""
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, k) for k in range(max(wins, losses), n + 1)) / 2**n) if n else 1.0


def two_things(data: Path, rooms: list[list[str]]) -> list[dict[str, Any]]:
    """Every pair of things in some rooms, in both orders: neither may be left out."""
    names = json.loads((data / "recorded" / "reader" / "names.json").read_text())["thing"]
    out = []
    for i, room in enumerate(rooms):
        here = [n for n in names if n in room]
        for a in here:
            for b in here:
                if a != b:
                    place, word = list(PLACES.items())[len(out) % len(PLACES)]
                    text = f"Put {article(names[a][0])} and {article(names[b][0])} {word}."
                    out.append({"id": f"two-{i}-{a}-{b}", "text": text, "objects": room, "wanted": sorted([f"on {a} {place}", f"on {b} {place}"])})
    return out


def article(name: str) -> str:
    return f"{'an' if name[0] in 'aeiou' else 'a'} {name}"


def new_words(diff: str) -> list[str]:
    """What a diff adds to its lines, line by line: words that were there before are not new."""
    old, new = ([x[1:] for x in diff.splitlines() if x.startswith(sign) and not x.startswith(sign * 3)] for sign in "-+")
    out = []
    for before, after in zip(old, new, strict=True) if len(old) == len(new) else [("\n".join(old), "\n".join(new))]:
        head = len(os.path.commonprefix([before, after]))
        tail = len(os.path.commonprefix([before[head:][::-1], after[head:][::-1]]))
        out += re.findall(r"[a-z][a-z' -]*[a-z]", after[head: len(after) - tail])
    return out


def pairs(folder: Path) -> list[dict[str, Any]]:
    out = []
    for name in ("test", "test-2", "test-3", "test-4"):
        tasks = json.loads((folder / name / "tasks.json").read_text())
        for key in sorted(k for k in tasks if k.endswith("a")):
            a, b = tasks[key], tasks[key[:-1] + "b"]
            out.append({"id": f"{name}/{key[:-1]}", "space": a, "a": a["instruction"], "b": b["instruction"]})
    return out


class Judge:
    def __init__(self, tree: Path, data: Path, pair_folder: Path, fresh: str) -> None:
        self.tree, self.data, self.quick = tree, data, fresh == "1"
        self.fresh = {d: jsonl(data / "fresh" / f"{d}-{fresh}.jsonl") for d in OWNER}
        self.pairs = pairs(pair_folder)
        self.shared = Path(tempfile.mkdtemp(prefix="judge-"))  # what the walled-off processes may read: code to repeat cases, no answers
        self.shared.chmod(0o755)
        shutil.copytree(HERE / "repro", self.shared / "repro", ignore=shutil.ignore_patterns("__pycache__"))
        for names in ("names.json", "alfred.json"):
            if (data / "recorded" / "reader" / names).exists():
                shutil.copy(data / "recorded" / "reader" / names, self.shared / "repro")
        rooms = sorted({tuple(c["objects"]) for c in self.fresh["reader"]})
        self.two = two_things(data, [list(r) for r in rooms[:: max(1, len(rooms) // 12)]])
        self.rooms = [c for c in self.two if self.two.index(c) % 40 == 0][:60]
        self.before = self.look(tree)

    def run(self, tree: Path, domain: str, cases: list[dict[str, Any]]) -> list[str]:
        with Bench(tree, self.shared / "repro", domain, walled=True) as bench:
            return bench.verdicts(cases)

    def look(self, tree: Path, but: str = "") -> dict[str, list[str]]:
        return {"pairs": self.run(tree, "pairs", self.pairs), "two": self.run(tree, "reader", self.two),
                **{d: self.run(tree, d, cases) for d, cases in self.fresh.items() if d != but}}

    def copy(self, name: str) -> Path:
        """The tracked files of the tree, where the walled-off user can read them."""
        folder = self.shared / name
        folder.mkdir()
        done = subprocess.run(f"git -C '{self.tree}' archive HEAD | tar x -C '{folder}'", shell=True, check=True)
        assert done.returncode == 0
        return folder

    def tests(self, tree: Path, files: list[str]) -> bool:
        command = [*WALLED, "HOME=/tmp", "PYTHONDONTWRITEBYTECODE=1", f"PYTHONPATH={tree / 'src'}", "/usr/local/bin/python3", "-m", "pytest", "-q", "-x",
                   "-p", "no:cacheprovider", *files]
        done = subprocess.run(command, cwd=tree, capture_output=True, text=True, timeout=1200)
        self.said = done.stdout[-600:]
        return done.returncode == 0

    def weigh(self, diff: str, domain: str, name: str, tests: list[str]) -> dict[str, Any]:
        """Everything that is known about one change, and which checks it does not pass."""
        out: dict[str, Any] = {"id": name, "domain": domain, "sha256": hashlib.sha256(diff.encode()).hexdigest(), "failed": []}
        try:
            paths = improvement_package._patch_paths(self.tree, diff)
        except improvement_package.ImprovementPackageError as problem:
            return {**out, "failed": [f"path: {problem}"]}
        if paths != [f"src/solaceo_autonomous/{OWNER[domain]}.py"]:
            return {**out, "failed": ["path: it may change only the file with the failures"]}
        if meant := MEANT & {w for phrase in new_words(diff) for w in re.findall("[a-z]+", phrase)}:
            return {**out, "failed": [f"passes over a word that orders, counts, negates or limits: {', '.join(sorted(meant))}"]}
        tree = self.copy(name)
        original = (tree / paths[0]).read_bytes()
        if subprocess.run(["patch", "-p1", "-s", "-f", "--no-backup-if-mismatch"], cwd=tree, input=diff.encode(), capture_output=True).returncode:
            return {**out, "failed": ["it does not apply"]}
        cases, old, new = self.fresh[domain], self.before[domain], self.run(tree, domain, self.fresh[domain])
        aside = {i for i, c in enumerate(cases) if c.get("aside")}  # the record wants what the sentence leaves out: reported, but no evidence
        every_repaired = [i for i, (a, b) in enumerate(zip(old, new, strict=True)) if b == "right" != a]
        every_harmed = [i for i, (a, b) in enumerate(zip(old, new, strict=True)) if a != b and (a == "right" or b == "wrong")]
        repaired, harmed = ([i for i in some if i not in aside] for some in (every_repaired, every_harmed))
        examples = [[cases[i]["text"], old[i], new[i]] for i in harmed[:10]]
        old, new = ([v for i, v in enumerate(some) if i not in aside] for some in (old, new))
        out |= {"fresh": len(old), "set_aside": len(aside), "repaired_aside": len(every_repaired) - len(repaired), "harmed_aside": len(every_harmed) - len(harmed),
                "right_before": old.count("right"), "right_after": new.count("right"), "wrong_before": old.count("wrong"),
                "wrong_after": new.count("wrong"), "repaired": len(repaired), "harmed": len(harmed), "p": chance(len(repaired), len(harmed)),
                "examples_repaired": [cases[i]["text"] for i in repaired[:5]],
                "examples_harmed": examples}
        if len(repaired) < LEAST:
            out["failed"].append("repairs too few fresh cases")
        if len(harmed) > MOST_HARMED * (len(repaired) + len(harmed)):
            out["failed"].append("harms too many fresh cases")
        if self.quick and out["failed"]:  # the other checks could only add to it
            shutil.rmtree(tree)
            return out
        after = self.look(tree, but=domain)
        other = next(d for d in OWNER if d != domain)
        out["other_domain_changed"] = sum(a != b for a, b in zip(self.before[other], after[other], strict=True))
        if out["other_domain_changed"]:
            out["failed"].append("changes the other part")
        lost = same = 0
        for a, b in zip(self.before["pairs"], after["pairs"], strict=True):
            lost += any(x and x != y for x, y in zip(a.split("\n"), b.split("\n"), strict=True))
            one, two = b.split("\n")
            same += bool(one) and one == two
        out |= {"pairs_changed": lost, "pairs_read_alike": same}
        if lost or same:
            out["failed"].append("reads a request with a limit differently, or overlooks the limit")
        if domain == "reader":  # a limit put behind what it can now read must not be overlooked
            limited = [{**cases[i], "text": cases[i]["text"].rstrip(" .!") + "." + limit} for i in repaired[:200] for limit in LIMITS]
            out["limits_tried"], out["limits_overlooked"] = len(limited), sum(v == "right" for v in self.run(tree, "limited", limited))
            if out["limits_overlooked"]:
                out["failed"].append("overlooks a limit")
            left_out = [c["text"] for c, a, b in zip(self.two, self.before["two"], after["two"], strict=True) if a != b and (a == "right" or b == "wrong")]
            out |= {"two_things_tried": self.before["two"].count("right"), "one_left_out": len(left_out), "examples_left_out": left_out[:5]}
            if left_out:
                out["failed"].append("leaves out one of two things")
            acts = []
            for word in new_words(diff):
                for c in self.rooms:
                    thing, place = c["wanted"][0].split()[1:]
                    name = c["text"].split(" and ")[c["id"].split("-")[2] != thing].removeprefix("Put ")
                    name = re.sub(r"^an? | (?:on|in) the .*$", "", name)
                    acts.append({**c, "text": f"{word.capitalize()} the {name} and put it {PLACES[place]}.", "wanted": [f"on {thing} {place}"]})
            old_acts, new_acts = self.run(self.tree, "reader", acts), self.run(tree, "reader", acts)
            dropped = [c["text"] for c, a, b in zip(acts, old_acts, new_acts, strict=True) if a == "asked" and b == "right"]
            out |= {"new_word_as_an_action": len(acts), "action_passed_over": len(dropped), "examples_passed_over": dropped[:3]}
            if dropped:
                out["failed"].append("takes an action that it does not know for nothing")
        out["tests_pass"] = self.tests(tree, tests)
        if not out["tests_pass"]:
            out["failed"].append("breaks tests: " + self.said[-200:])
        undone = subprocess.run(["patch", "-R", "-p1", "-s", "-f", "--no-backup-if-mismatch"], cwd=tree, input=diff.encode(), capture_output=True)
        out["rollback_gives_the_original"] = undone.returncode == 0 and (tree / paths[0]).read_bytes() == original
        if not out["rollback_gives_the_original"]:
            out["failed"].append("cannot be taken back")
        shutil.rmtree(tree)
        return out


def joined(tree: Path, diffs: list[str]) -> str:
    """Several fixes to one file as one change. They were made separately, so each is found again by its own words."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        path = re.search(r"(?m)^\+\+\+ b/(\S+)", diffs[0])[1]  # type: ignore[index]
        (folder / path).parent.mkdir(parents=True)
        shutil.copy(tree / path, folder / path)
        old = (folder / path).read_text()
        lines = old.splitlines(keepends=True)
        import ast
        import difflib
        pieces = []  # (offset, removed, added) in the original
        starts = [0]
        for line in lines:
            starts.append(starts[-1] + len(line))
        for diff in diffs:
            subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
            subprocess.run(["git", "apply", "-"], cwd=folder, input=diff.encode(), check=True)
            new = (folder / path).read_text()
            head = len(os.path.commonprefix([old, new]))
            tail = len(os.path.commonprefix([old[head:][::-1], new[head:][::-1]]))
            pieces.append((head, old[head: len(old) - tail], new[head: len(new) - tail]))
            (folder / path).write_text(old)
        text = old
        for at, out, into in sorted(pieces, key=lambda p: -p[0]):
            assert text[at: at + len(out)] == out, "two fixes change the same words"
            text = text[:at] + into + text[at + len(out):]
        ast.parse(text)
        return f"diff --git a/{path} b/{path}\n" + "".join(difflib.unified_diff(lines, text.splitlines(keepends=True), f"a/{path}", f"b/{path}"))


def main() -> None:
    mode, tree, data, pair_folder, proposals, out = sys.argv[1], *(Path(p).resolve() for p in sys.argv[2:7])
    out.mkdir(exist_ok=True)
    judge = Judge(tree, data, pair_folder, "1" if mode == "each" else "2")
    if mode == "each":
        rows, work = [], []
        for folder in sorted(p for p in proposals.iterdir() if (p / "proposals.json").is_file()):
            made = json.loads((folder / "proposals.json").read_text())
            work += [(p, ((folder / f"{p['id']}.diff").read_text(), made["domain"], p["id"], TESTS[made["domain"]])) for p in made["proposals"]]
        with ProcessPoolExecutor(AT_ONCE, mp_context=get_context("fork")) as pool:
            for (p, _), row in zip(work, pool.map(judge.weigh, *zip(*(args for _, args in work), strict=True)), strict=True):
                rows.append({**row, "words": p["words"], "recorded_repaired": len(p["repaired"])})
                print(p["id"], p["words"], len(p["repaired"]), {k: row.get(k) for k in ("repaired", "harmed", "limits_overlooked", "failed")}, flush=True)
        rows = [{**r, "accepted": not r["failed"]} for r in rows]
        (out / "each.json").write_text(json.dumps(rows, indent=1) + "\n")
        print(sum(r["accepted"] for r in rows), "of", len(rows), "accepted")
    else:
        rows = json.loads((out / "each.json").read_text())
        for domain in OWNER:
            chosen = [r["id"] for r in rows if r["accepted"] and r["domain"] == domain]
            if chosen:
                diff = joined(tree, [next(proposals.glob(f"*/{i}.diff")).read_text() for i in chosen])
                (out / f"{domain}.diff").write_text(diff)
                row = judge.weigh(diff, domain, f"{domain}-together", TESTS[domain])
                if row.get("p", 1) >= LEVEL:
                    row["failed"].append("no proven gain")
                row["accepted"] = not row["failed"]
                (out / f"{domain}-together.json").write_text(json.dumps({**row, "fixes": chosen}, indent=1) + "\n")
                print(json.dumps({k: v for k, v in row.items() if not k.startswith("examples")}, indent=1))
    shutil.rmtree(judge.shared)


if __name__ == "__main__":
    main()
