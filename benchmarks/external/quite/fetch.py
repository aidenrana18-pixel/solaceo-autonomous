"""Fetch the pinned QUITE corpus into data/, verify it against manifest.json, and unzip it.

    python benchmarks/external/quite/fetch.py
"""
from __future__ import annotations

import hashlib
import json
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
RAW = "https://raw.githubusercontent.com/boschresearch/quite-emnlp24/{commit}/{path}"


def main() -> int:
    out = HERE / "data"
    out.mkdir(exist_ok=True)
    bad = []
    for name, meta in MANIFEST["files"].items():
        target = out / name
        if not target.is_file():
            url = RAW.format(commit=MANIFEST["commit"], path=MANIFEST["paths"][name])
            with urllib.request.urlopen(url, timeout=60) as r:
                target.write_bytes(r.read())
        if hashlib.sha256(target.read_bytes()).hexdigest() != meta["sha256"]:
            bad.append(name)
    if not bad:
        with zipfile.ZipFile(out / "quite-corpus.zip") as z:
            if any(n.startswith("/") or ".." in n for n in z.namelist()):
                raise SystemExit("Refusing an archive with unsafe paths.")
            z.extractall(out)
    print(json.dumps({"verified": len(MANIFEST["files"]) - len(bad), "mismatch": bad}))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
