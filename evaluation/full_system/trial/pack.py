"""Prints the records of a run into the log, packed, or unpacks them from a saved log: python pack.py DIR | python pack.py --from LOG DIR"""
import base64
import lzma
import re
import sys
from pathlib import Path

if sys.argv[1] == "--from":
    parts: dict[str, list[str]] = {}
    for name, text in re.findall(r"PACKED (\S+) (\S+)", Path(sys.argv[2]).read_text()):
        parts.setdefault(name, []).append(text)
    Path(sys.argv[3]).mkdir(parents=True, exist_ok=True)
    for name, texts in parts.items():
        (Path(sys.argv[3]) / Path(name).name).write_bytes(lzma.decompress(base64.b64decode("".join(texts))))
else:
    for file in sorted(Path(sys.argv[1]).glob("*.*")):
        text = base64.b64encode(lzma.compress(file.read_bytes())).decode()
        for at in range(0, len(text), 8000):
            print("PACKED", file.name, text[at:at + 8000])
