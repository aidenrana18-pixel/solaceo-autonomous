"""Software engineering: a library was upgraded, and a test of the old version fails now. Which edits of the new version are to blame?

The libraries, both versions, the edits and the tests are their authors' own. A change is one edit in the difference between two published versions
(neighbouring edits are taken together if there are more than ``MOST``). To put it back means to have the old lines there again."""
from __future__ import annotations

import difflib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import xml.etree.ElementTree as ET
from itertools import pairwise
from pathlib import Path

WORK = Path(os.environ.get("SKILL_WORK", "/tmp/skill-transfer"))
LEAST, MOST = 8, 60
# name on PyPI -> folder of its code in the archive (also tried below src/ and lib/)
ENVS = {
    "practice": {"toolz": "toolz", "humanize": "humanize", "sqlparse": "sqlparse", "tabulate": "tabulate.py", "inflect": "inflect", "mistune": "mistune",
                 "natsort": "natsort", "boltons": "boltons", "voluptuous": "voluptuous", "textdistance": "textdistance"},
    "round-1": {"more-itertools": "more_itertools", "markdown": "markdown", "cssselect": "cssselect", "parso": "parso", "webcolors": "webcolors",
                "funcy": "funcy", "soupsieve": "soupsieve", "marshmallow": "marshmallow", "wcwidth": "wcwidth", "jmespath": "jmespath",
                "xmltodict": "xmltodict.py", "schema": "schema.py", "dictdiffer": "dictdiffer", "flask": "flask", "jsonschema": "jsonschema", "asteval": "asteval", "click": "click",
                "jinja2": "jinja2", "werkzeug": "werkzeug", "itsdangerous": "itsdangerous", "python-dotenv": "dotenv", "pathspec": "pathspec", "tomlkit": "tomlkit",
                "ftfy": "ftfy", "deepdiff": "deepdiff"},
    "round-2": {"pyparsing": "pyparsing", "tinydb": "tinydb", "lark": "lark", "cattrs": "cattr", "pyrsistent": "pyrsistent", "prettytable": "prettytable",
                "pygments": "pygments", "cerberus": "cerberus", "glom": "glom", "arrow": "arrow",
                "anytree": "anytree", "pydash": "pydash", "validators": "validators", "w3lib": "w3lib", "parsel": "parsel", "bidict": "bidict", "python-slugify": "slugify"},
}


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def archives(name: str) -> list[tuple[str, str]]:
    """(version, address of the source archive) of the final versions, oldest first."""
    releases = json.loads(fetch(f"https://pypi.org/pypi/{name}/json"))["releases"]
    out = [(files[0]["upload_time"], v, f["url"]) for v, files in releases.items() if re.fullmatch(r"\d+(\.\d+)*", v)
           for f in files if f["packagetype"] == "sdist" and f["url"].endswith(".tar.gz")]
    return [(v, url) for _, v, url in sorted(out)]


def unpack(name: str, version: str, url: str) -> Path:
    to = WORK / "sdist" / f"{name}-{version}"
    if not to.exists():
        part = to.with_name(to.name + ".part")
        shutil.rmtree(part, ignore_errors=True)
        with tarfile.open(fileobj=io.BytesIO(fetch(url))) as tar:
            tar.extractall(part, filter="data")
        part.rename(to)
    return next(p for p in sorted(to.iterdir()) if p.is_dir())


def code(root: Path, folder: str) -> Path | None:
    return next((p for p in (root / folder, root / "src" / folder, root / "lib" / folder) if p.exists()), None)


def files(at: Path) -> dict[str, list[str]]:
    if at.is_file():
        return {at.name: at.read_text(encoding="utf-8").splitlines(keepends=True)}
    return {str(p.relative_to(at.parent)): p.read_text(encoding="utf-8").splitlines(keepends=True) for p in sorted(at.rglob("*.py"))
            if not {"test", "tests"} & set(p.relative_to(at.parent).parts)}


def edits(old: dict[str, list[str]], new: dict[str, list[str]]) -> list[tuple[str, int]]:
    """Every edit as (file, number of the edit in it), in the order of the files."""
    return [(f, i) for f in sorted(old.keys() | new.keys())
            for i, _ in enumerate([o for o in _ops(old.get(f, []), new.get(f, [])) if o[0] != "equal"])]


def _ops(a: list[str], b: list[str]) -> list[tuple[str, int, int, int, int]]:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()


def python(name: str) -> str:
    return str(WORK / "venv" / name / "bin" / "python")


class Upgrade:
    """One library with an old and a new version side by side."""

    def __init__(self, name: str, folder: str, old: tuple[str, str], new: tuple[str, str]) -> None:
        self.name, self.root = name, unpack(name, *old)
        was, now = code(self.root, folder), code(unpack(name, *new), folder)
        if not was or not now:
            raise ValueError("no code found")
        self.at, self.old, self.new = was, files(was), files(now)
        single = edits(self.old, self.new)
        n = min(len(single), MOST)
        self.groups = [set(single[len(single) * g // n:len(single) * (g + 1) // n]) for g in range(n)]
        self.names = [f"edit {i + 1}: {min(g)[0]}" for i, g in enumerate(self.groups)]
        self.tests = next((self.root / t for t in ("tests", "test", "testing") if (self.root / t).exists()), None) or next(iter(sorted(self.root.glob("test*.py"))), None)

    def build(self, undone: set[int], to: Path) -> None:
        """The old archive with the new code in it, apart from the edits that are put back."""
        shutil.rmtree(to, ignore_errors=True)
        shutil.copytree(self.root, to)
        base = to / self.at.relative_to(self.root)
        back = set().union(*(self.groups[i] for i in undone)) if undone else set()
        for f in self.old.keys() | self.new.keys():
            a, b, lines, i = self.old.get(f, []), self.new.get(f, []), [], 0
            for kind, a1, a2, b1, b2 in _ops(a, b):
                if kind == "equal":
                    lines += a[a1:a2]
                    continue
                lines += a[a1:a2] if (f, i) in back else b[b1:b2]
                i += 1
            path = base.parent / f
            if lines or (f in self.old and not self.old[f]):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("".join(lines), encoding="utf-8")
            else:
                path.unlink(missing_ok=True)

    def pytest(self, at: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
        where = at / self.at.relative_to(self.root).parent
        env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(where), "PYTHONDONTWRITEBYTECODE": "1", "HOME": "/tmp", "PYTHONHASHSEED": "0", "LANG": "C.UTF-8"}
        return subprocess.run([python(self.name), "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=", "-W", "ignore", *args], cwd=at, env=env,
                              capture_output=True, text=True, timeout=timeout, check=False)

    def passing(self, undone: set[int], to: Path) -> set[str]:
        """The tests of the old version that pass."""
        self.build(undone, to)
        report = to.with_suffix(".xml")
        report.unlink(missing_ok=True)
        try:
            self.pytest(to, f"--junitxml={report}", str(self.tests.relative_to(self.root)), timeout=100)
            cases = ET.parse(report).getroot().iter("testcase")
        except (subprocess.TimeoutExpired, OSError, ET.ParseError):
            return set()
        return {f"{c.get('classname')}::{c.get('name')}" for c in cases if not len(c)}


def test_id(up: Upgrade, case: str) -> str | None:
    """pytest's own name of a test from the report's: a.b.TestX::test_y -> a/b.py::TestX::test_y"""
    where, name = case.split("::", 1)
    parts = where.split(".")
    for i in range(len(parts), 0, -1):
        f = Path(*parts[:i]).with_suffix(".py")
        if (up.root / f).is_file():
            return "::".join([str(f), *parts[i:], name])
    return None


def set_up(name: str, version: str) -> None:
    """A Python with the library's own requirements and pytest."""
    if not Path(python(name)).exists():
        subprocess.run(["uv", "venv", "-q", "-p", "3.12", str(WORK / "venv" / name)], check=True)
        subprocess.run(["uv", "pip", "install", "-q", "-p", python(name), f"{name}=={version}", "pytest<8.4", "setuptools<80", "pytest-mock", "hypothesis", "pytz",
                        "simplejson", "freezegun", "python-dateutil", "pyyaml", "attrs"], check=True, capture_output=True)


def draw(name: str, folder: str, rng: random.Random, tasks: int, looks: int = 6) -> list[dict]:
    """The latest pair of neighbouring versions with enough edits and with tests that passed before and fail now."""
    known = archives(name)
    pairs = list(pairwise(known))[::-1][:25]
    looked = 0
    for old, new in pairs:
        try:
            up = Upgrade(name, folder, old, new)
        except (ValueError, StopIteration, UnicodeDecodeError, OSError):
            continue
        if len(up.groups) < LEAST or not up.tests:
            continue
        looked += 1
        if looked > looks:
            break
        shutil.rmtree(WORK / "venv" / name, ignore_errors=True)
        try:
            set_up(name, old[0])
        except subprocess.CalledProcessError:
            continue
        at = WORK / "draw" / name
        before, after = up.passing(set(range(len(up.groups))), at), up.passing(set(), at)
        broken: dict[str, list[str]] = {}
        for case in sorted(before - after):
            if t := test_id(up, case):
                broken.setdefault(t.split("[")[0], []).append(t)  # one test function counts once
        if not broken or not after:
            continue
        out: list[dict] = []
        for p in rng.sample(sorted(broken), len(broken)):
            spec = {"track": "software", "env": name, "folder": folder, "old": old, "new": new, "test": rng.choice(broken[p])}
            if len(out) < tasks and repeatable(spec):
                out.append(spec)
        if out:
            return out
    return []


def repeatable(spec: dict) -> bool:
    """The test alone gives the same answers again: passes with every edit put back, fails with none."""
    task = Task(spec, WORK / "draw" / f"{spec['env']}-again")
    every = set(range(len(task.names)))
    return all(task.works(every) and not task.works(set()) for _ in range(2))


class Task:
    def __init__(self, spec: dict, place: Path) -> None:
        self.up, self.spec, self.place = Upgrade(spec["env"], spec["folder"], tuple(spec["old"]), tuple(spec["new"])), spec, place / "copy"
        self.names = self.up.names
        set_up(spec["env"], spec["old"][0])

    def works(self, undone: set[int]) -> bool:
        self.up.build(undone, self.place)
        try:
            return self.up.pytest(self.place, self.spec["test"], timeout=10).returncode == 0
        except subprocess.TimeoutExpired:
            return False


if __name__ == "__main__":
    group, name = sys.argv[1:]
    got = draw(name, ENVS[group][name], random.Random(f"software/{group}/{name}"), 4)
    (WORK / "tasks").mkdir(parents=True, exist_ok=True)
    (WORK / "tasks" / f"{group}.software.{name}.json").write_text(json.dumps(got, indent=1))
    print(name, len(got), got[0]["old"][0] + " -> " + got[0]["new"][0] if got else "")
