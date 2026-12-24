"""Software engineering track: real bugs in public Python projects (SWE-rebench V2).

The agent works in a container of the project without network. Afterwards only its diff is taken over: it is
applied in a fresh container, the project's own later tests are put on top, and they alone decide.
"""
from __future__ import annotations

import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, ClassVar

COMMAND_S = 120
TESTS_S = 300
_LINE = re.compile(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS) (.+)$")


def _docker(*args: str, text: str | None = None, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], input=text, capture_output=True, text=True, errors="replace",
                          timeout=timeout, check=False)


def outcomes(log: str) -> dict[str, str]:
    """Test name -> outcome, from pytest's ``-rA`` summary.

    The dataset cuts every name at its first space, so tests can share one: it passes only if they all do.
    """
    found: dict[str, str] = {}
    for line in log.splitlines():
        if m := _LINE.match(line.strip()):
            name = m[2].split()[0]
            if found.get(name, "PASSED") == "PASSED":
                found[name] = m[1]
    return found


class _Box:
    """One container of a task's image, without network."""

    def __init__(self, image: str) -> None:
        self.name = f"tracks-{uuid.uuid4().hex[:12]}"
        made = _docker("run", "-d", "--rm", "--network", "none", "--memory", "6g", "--pids-limit", "1024",
                       "--name", self.name, "--entrypoint", "sleep", image, "7200", timeout=900)
        if made.returncode:
            raise RuntimeError(f"container did not start: {made.stderr[-300:]}")

    def sh(self, command: str, text: str | None = None, seconds: float = COMMAND_S) -> tuple[int, str]:
        try:
            got = _docker("exec", "-i", self.name, "timeout", "-k", "5", str(int(seconds)), "bash", "-c", command,
                          text=text, timeout=seconds + 30)
        except subprocess.TimeoutExpired:
            return 124, "timed out"
        return got.returncode, got.stdout + got.stderr

    def close(self) -> None:
        _docker("rm", "-f", self.name)


class Env:
    TOOLS: ClassVar[dict[str, str]] = {"run": "Run a bash command in the project folder: {command}. No network."}
    READ_ONLY: frozenset[str] = frozenset()

    def __init__(self, task: dict[str, Any], work: Path) -> None:
        self.box = _Box(task["image"])
        # The image's history may hold the later fix, so the agent gets the files with a new, empty history.
        code, out = self.box.sh("rm -rf .git && git init -q && git add -A -f && git -c user.name=t -c user.email=t@t "
                                "commit -qm start")
        if code:
            raise RuntimeError(f"could not prepare the project: {out[-300:]}")

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        code, out = self.box.sh(str(args["command"]))
        return {"exit": code, "output": out[-20_000:]}

    def answer(self) -> str:
        """Everything the agent changed, as a diff."""
        code, out = self.box.sh("git add -A && git diff --cached --binary $(git rev-list --max-parents=0 HEAD)")
        if code:
            raise RuntimeError("could not read the change")
        return out

    def close(self) -> None:
        self.box.close()


def grade(task: dict[str, Any], label: dict[str, Any], answer: str, work: Path) -> dict[str, Any]:
    if not answer.strip():
        return {"right": False, "why": "nothing was changed"}
    box = _Box(task["image"])
    try:
        code, out = box.sh("git apply --whitespace=nowarn -", text=answer)
        if code:
            return {"right": False, "why": f"the change does not apply: {out[-200:]}"}
        tests = sorted(set(re.findall(r"^diff --git a/(\S+) b/", label["test_patch"], re.MULTILINE)))
        quoted = " ".join(f"'{t}'" for t in tests)  # the agent's own version of these files never counts
        box.sh(f"for f in {quoted}; do git checkout -q HEAD -- \"$f\" 2>/dev/null || rm -f \"$f\"; done")
        code, out = box.sh("git apply --whitespace=nowarn -", text=label["test_patch"])
        if code:
            return {"right": False, "why": f"the tests do not apply: {out[-200:]}"}
        _, log = box.sh(label["test_cmd"], seconds=TESTS_S)
    finally:
        box.close()
    got = outcomes(log)
    fixed = [t for t in label["fail_to_pass"] if got.get(t) == "PASSED"]
    broken = [t for t in label["pass_to_pass"] if got.get(t) != "PASSED"]
    right = len(fixed) == len(label["fail_to_pass"]) and not broken
    return {"right": right, "why": f"{len(fixed)} of {len(label['fail_to_pass'])} target tests pass, "
                                   f"{len(broken)} of {len(label['pass_to_pass'])} others broken"}


def admissible(task: dict[str, Any], label: dict[str, Any], work: Path) -> str:
    """Empty if the project's own fix passes here and a change that fixes nothing fails; otherwise the reason."""
    if not (good := grade(task, label, label["patch"], work))["right"]:
        return f"the project's own fix does not pass here: {good['why']}"
    nothing = "diff --git a/zz_note.txt b/zz_note.txt\nnew file mode 100644\n--- /dev/null\n+++ b/zz_note.txt\n@@ -0,0 +1 @@\n+x\n"
    return "passes without a fix" if grade(task, label, nothing, work)["right"] else ""
