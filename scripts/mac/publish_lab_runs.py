"""Publish finished Conversation lab runs to the neural page (solaceo.com.au/neural/#lab).

    python3 scripts/mac/publish_lab_runs.py LAB_DIR            publish once
    python3 scripts/mac/publish_lab_runs.py LAB_DIR --install  publish whenever LAB_DIR changes

It works in its own clone of the neural-site branch and only changes `lab_runs` in
status.json. The page is public, so only known aggregate fields are copied.
Uninstall: launchctl bootout gui/$(id -u)/au.com.solaceo.neural-lab, then delete the plist
from ~/Library/LaunchAgents and the ~/Library/Application Support/SolaceoNeural folder.
"""

import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = "https://github.com/aidenrana18-pixel/solaceo-autonomous.git"
HOME = Path.home() / "Library" / "Application Support" / "SolaceoNeural"
LABEL = "au.com.solaceo.neural-lab"
NUMBERS = ("cases", "turns", "calls", "peak_mb", "p50", "p95", "cpu", "elapsed")
MAX_BYTES = 1_500_000  # solaceo.com.au refuses a status.json over 2 MiB


def _name(value: str) -> str:
    """Plain identifiers and fixed reasons pass; anything else could be free text."""
    return value if re.fullmatch(r"[\w -]{1,60}", value) else "other"


def clean(run: dict) -> dict:
    if run["version"] != 1:
        raise ValueError("expected a version 1 lab result")
    return {
        "split": _name(run["split"]),
        "version": 1,
        "created": re.fullmatch(r"[\dT:.+-]+Z?", run["created"]).group(),
        **{k: float(run[k]) if isinstance(run[k], float) else int(run[k]) for k in NUMBERS},
        "groups": {_name(k): {n: int(g[n]) for n in ("cases", "failed", "turns")} for k, g in run["groups"].items()},
        "failures": [{k: _name(f[k]) for k in ("id", "group", "reason")} for f in run["failures"]],
        "flags": {_name(k): int(v) for k, v in run["flags"].items()},
        "memory": [float(m) for m in run["memory"]],
    }


def load(lab: Path) -> list[dict]:
    runs = []
    for split in ("development", "reserved"):
        for path in sorted(lab.glob(f"{split}-[0-9]*.json"))[-20:]:
            try:
                runs.append(clean(json.loads(path.read_text(encoding="utf-8"))))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                # A run still being written lands here; the folder changes again when it is done.
                print(f"skipped {path.name}: {type(exc).__name__}", file=sys.stderr)
    runs.sort(key=lambda r: r["created"], reverse=True)
    while len(json.dumps(runs)) > MAX_BYTES:
        runs.pop()
    return runs


def publish(lab: Path, site: Path, repo: str = REPO) -> bool:
    runs = load(lab)
    if not runs:
        raise SystemExit(f"No readable lab results in {lab}; nothing published.")

    def git(*args: str, check: bool = True) -> int:
        return subprocess.run(["git", "-C", str(site), *args], check=check, timeout=120).returncode

    if not (site / ".git").exists():
        site.mkdir(parents=True, exist_ok=True)
        git("init", "-q")
        git("remote", "add", "origin", repo)
    for _ in range(3):  # the neural-page workflow may replace the branch between fetch and push
        git("fetch", "-q", "--depth", "1", "origin", "neural-site")
        git("reset", "-q", "--hard", "FETCH_HEAD")
        target = site / "neural" / "status.json"
        status = json.loads(target.read_text(encoding="utf-8"))
        if status.get("lab_runs") == runs:
            print("Already up to date.")
            return False
        status["lab_runs"] = runs
        target.write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
        git("-c", "user.name=solaceo-neural-lab", "-c", "user.email=noreply@solaceo.com.au",
            "commit", "-q", "-am", f"Conversation lab run {runs[0]['created']}")
        if git("push", "-q", "origin", "HEAD:neural-site", check=False) == 0:
            print(f"Published {len(runs)} runs, newest {runs[0]['created']}.")
            return True
    raise SystemExit("Could not push to neural-site.")


def install(lab: Path) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    script = HOME / "publish_lab_runs.py"
    shutil.copy(__file__, script)
    plist = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    plist.parent.mkdir(exist_ok=True)
    plist.write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [sys.executable, str(script), str(lab)],
        "WatchPaths": [str(lab)],
        "RunAtLoad": True,
        "EnvironmentVariables": {"PATH": os.environ["PATH"], "GIT_TERMINAL_PROMPT": "0"},
        "StandardOutPath": str(HOME / "publish.log"),
        "StandardErrorPath": str(HOME / "publish.log"),
    }))
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=False, capture_output=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
    print(f"Installed {plist}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("lab", type=Path)
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    if args.install:
        install(args.lab.resolve())
    else:
        publish(args.lab, HOME / "site")
