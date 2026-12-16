"""Fetch the pinned BIG-Bench Hard logic tasks into data/ and verify them against manifest.json.

    python benchmarks/external/bbh/fetch.py

The data is not committed (public repo; the files carry the BIG-bench canary). Exits non-zero
if any file's SHA-256 differs from the manifest.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
RAW = "https://raw.githubusercontent.com/suzgunmirac/BIG-Bench-Hard/{commit}/{path}"


def main() -> int:
    out = HERE / "data"
    out.mkdir(exist_ok=True)
    bad = []
    for name, meta in MANIFEST["files"].items():
        path = name if name == "LICENSE" else MANIFEST["path"] + name
        target = out / name
        if not target.is_file():
            with urllib.request.urlopen(RAW.format(commit=MANIFEST["commit"], path=path), timeout=60) as r:
                target.write_bytes(r.read())
        if hashlib.sha256(target.read_bytes()).hexdigest() != meta["sha256"]:
            bad.append(name)
    print(json.dumps({"verified": len(MANIFEST["files"]) - len(bad), "mismatch": bad}))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
