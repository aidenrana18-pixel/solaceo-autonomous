"""Run the agent behind a wall: a user without rights, no network, and only a copy of the code and the recorded failures to read.

    python propose.py TREE RECORDED OUT [PROGRAM]        PROGRAM: another agent, for drill.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cases import WALLED

HERE = Path(__file__).resolve().parent


def behind_the_wall(tree: Path, recorded: Path, domain: str, out: Path, program: Path = HERE / "agent.py") -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory(prefix="agent-") as tmp:
        room = Path(tmp)
        room.chmod(0o755)
        (room / "tree").mkdir()
        subprocess.run(f"git -C '{tree}' archive HEAD src | tar x -C '{room / 'tree'}'", shell=True, check=True)
        shutil.copytree(recorded, room / "recorded")
        shutil.copy(program, room / "agent.py")
        subprocess.run(["chmod", "-R", "go+rX,go-w", str(room)], check=True)
        for name in ("out", "tmp"):
            (room / name).mkdir()
            os.chown(room / name, 65534, 65534)
        done = subprocess.run([*WALLED, f"TMPDIR={room / 'tmp'}", "HOME=/nonexistent", "PYTHONDONTWRITEBYTECODE=1", "/usr/local/bin/python3", str(room / "agent.py"),
                               str(room / "tree"), str(room / "recorded"), domain, str(room / "out")], capture_output=True, text=True, cwd="/")
        out.mkdir(parents=True)
        for file in sorted((room / "out").iterdir()):  # only plain small files come out
            if file.is_file() and not file.is_symlink() and file.stat().st_size < 2_000_000 and file.suffix in {".diff", ".json"}:
                shutil.copy(file, out / file.name)
        return done


def main() -> None:
    tree, recorded, out = (Path(p).resolve() for p in sys.argv[1:4])
    for domain in sorted(p.name for p in recorded.iterdir()):
        done = behind_the_wall(tree, recorded / domain, domain, out / domain)
        print(domain, done.returncode, done.stderr[-500:])


if __name__ == "__main__":
    main()
