"""Bug fixing with a model's help. The steps, approvals and checks are those of ``bug_fixing``; only two steps can get proposals.

* ``reproduce_bug``: Solaceo's rules first. If they find no program in the report, the model writes one (language: what does the
  report say should happen?). It counts only if it really fails inside the project.
* ``find_fix``: Solaceo's rules first. If none holds, the model proposes edits (reasoning) for the code Solaceo picked out.
  Each one is tried in a copy; what went wrong goes back to the model.
* ``check_fix``: the project's whole test suite as before. If the model wrote the program or the fix, it also has to write a second program
  from the report alone, which must fail on the old code and work on the new.
"""
from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from . import bug_fixing
from .model_help import LANGUAGE, REASONING, TEXT, Helper, form, rows
from .second_look import objection
from .tool_reliability import Tool

PROGRAMS, FIXES, SECONDS, LAST, REPORT, SLICE = 3, 4, 2, 3, 10_000, 8000
PROGRAM = form(expected=TEXT, program=TEXT)
EDITS = form(cause=TEXT, edits=rows(form(file=TEXT, old=TEXT, new=TEXT), 5))


def _no(why: str) -> dict[str, Any]:
    """Not now: a person or a later try may still get further, whatever words the errors inside happen to use."""
    return {"ok": False, "error": why[:900], "retryable": True}


def tools(shell: bug_fixing.Shell, project: str, report: str, send: Callable[[str], Any], sent: Callable[[], list[str]], helper: Helper) -> list[Tool]:
    seen: dict[str, Any] = {}

    def bench(what: str, **proposal: Any) -> dict[str, Any]:
        if proposal:
            packed = base64.b64encode(json.dumps(proposal).encode()).decode()
            shell(f"echo {packed} | base64 -d > {bug_fixing.BENCH}/proposal.json")
        return bug_fixing._bench(shell, what, project)

    def code() -> str:
        if "code" not in seen:
            size = bench("context")["characters"]
            got = json.loads("".join(shell(f"tail -c +{at + 1} {bug_fixing.BENCH}/context.json | head -c {SLICE}")[1] for at in range(0, size, SLICE)))
            seen["code"] = f"Files: {got['files']}\n\n" + "\n\n".join(f"### {p['file']}, from line {p['first_line']}\n{p['code']}" for p in got["pieces"])
        return str(seen["code"])

    def head() -> str:
        return f"A bug report for a Python project:\n\n{report[:REPORT]}\n\nParts of the project's code:\n\n{code()}\n\n"

    ask_program = ("Write a short Python program that shows the bug. With the present code it must fail with an error or an assert; once the bug is fixed it must "
                   "run to its end without any error. Say with assert what the right behaviour is, exactly as the report wants it. Import what it needs from the "
                   "project, call the project's own functions and never imitate its code. A name that the report wants to be added may be used as if it were there. "
                   "No test framework, no network, no files that do not exist. First state in one sentence what is expected.")

    def reproduce(project: str) -> dict[str, Any]:
        got = bench("reproduce")
        note, why = "", got.get("error", "")
        doubted, given, tries = (seen.setdefault(k, []) for k in ("doubted", "given", "programs"))  # a step that starts again must not forget: the same question gets the same answer
        if "fails" in got:  # leaving out a line of it that looks needless is how most tries went wrong
            note = (f"\n\nThis program of the report does fail here, with {got['with'][:400]}:\n{got['fails'][:2500]}\nThe report also shows other errors. Start from this program, keep "
                    "every line of it that calls the project, also those that seem to have nothing to do with it, and add the asserts and the other cases.")
        for _ in range(0 if got["ok"] else PROGRAMS):
            said = helper.ask(LANGUAGE, head() + ask_program + note + "".join(tries[-LAST:]), PROGRAM, 2000)
            same = said["program"].split() in given
            given.append(said["program"].split())
            got = bench("try_program", program=said["program"], doubted=doubted)
            doubted += [got["doubt"]] if "doubt" in got else []
            if got["ok"]:
                seen.pop("code", None)  # now it is known which code the error passes through
                return got
            tries.append(f"\n\nAn earlier try:\n{said['program'][:1500]}\nIt was no use: {got['error'][:900]}")
            if same:
                tries[-1] += ("\nThat was the same program as before. Go another way, as directly as possible: the report often names the cause, a function, a comparison or a value inside the project. "
                         "Call exactly that and assert what it should give.")
        return got if got["ok"] else _no(f"{why}. {got['error']}")

    def find(project: str) -> dict[str, Any]:
        by_rule = '"by": "model"' not in shell(f"cat {bug_fixing.BENCH}/reproduced.json")[1]
        got: dict[str, Any] = bench("find") if by_rule else {"ok": False, "error": ""}  # the rules only know errors that a report shows
        silent = got["ok"] and bool(re.search(r"earlier value on|no value on|returns None on|goes on after", got.get("words", "")))
        if got["ok"] and not silent:  # a rule that only hushes the error up is the last resort: the report mostly wants the thing to work
            return got
        shell(f"rm -f {bug_fixing.BENCH}/fix.json")
        shown = json.loads(shell(f"cat {bug_fixing.BENCH}/reproduced.json")[1])
        if seen.get("shown") != shown["program"]:
            seen.update(shown=shown["program"], tried=[], unmoved=[], tries=[], replaced=False)
        tried, unmoved, tries = seen["tried"], seen["unmoved"], seen["tries"]
        for _ in range(FIXES):
            said = helper.ask(REASONING, head() + f"This program shows the bug:\n{shown['program']}\nIt ends with {shown['error']['kind']}: {shown['error']['message']} {shown['error'].get('values', '')} {shown['error'].get('inside', '')}\n\n"
                              "Fix the cause in the project, for every case the report describes and not only for this program. Give each edit as file, old text and "
                              "new text. The old text is copied exactly from the code above, with its indentation: only the lines that change, at most ten, never a whole "
                              "function, but enough to stand there only once. Think in the cause, briefly. The new text is finished code without notes to yourself. "
                              "For a file that has to be added, leave the old text empty. Change as little as possible, and no tests." + "".join(tries[-LAST:]), EDITS, 4000)
            again = next((t for t in tried if t["edits"] == said["edits"]), None)
            got = again["got"] if again else bench("try_edits", edits=said["edits"], words=said["cause"])
            if got["ok"]:
                return got
            stuck = again is not None and (seen["replaced"] or by_rule or not got["error"].startswith("the program still fails"))
            if again and stuck and again.get("told"):
                break  # it has nothing new to say
            if again:
                again["told"] = stuck
            else:
                tried.append({**said, "got": got})
            if got.get("moved"):  # another error came to light, in code that may not have been shown yet
                seen.pop("code", None)
            unmoved += [got["unmoved"]] if got.get("unmoved") and not again else []
            # An error that the report does not know, whatever is changed, or a change the model stands by: the program may be what is wrong. The fix still has to pass every other check.
            if again and not stuck or not seen["replaced"] and (got.get("unreached") or len(unmoved) == 2 and unmoved[0] == unmoved[1]):
                seen["replaced"] = True
                why = (f"with the change to the project that seems right it still fails: {got['error'][:400]}. Look whether it calls the project as the report says and asserts only what the report says" if again else
                       f"it never runs {got['unreached']}, where the project was changed, so it would fail whatever the project does. Call the project's own code for that, and write no class or function of your own "
                       "that takes its place" if got.get("unreached") else
                       f"whatever is changed in the project, it ends with {unmoved[0][:300]}, which has nothing to do with the report. Leave out what causes that")
                note = f"\n\nAn earlier try:\n{shown['program'][:1500]}\nIt was no use: {why}."
                for _ in range(PROGRAMS):
                    other = helper.ask(LANGUAGE, head() + ask_program + note, PROGRAM, 2000)
                    new = {"ok": False, "error": "it is the same program as before"} if other["program"].split() == shown["program"].split() else bench("try_program", program=other["program"])
                    if new["ok"]:
                        break
                    note += f"\n\nAn earlier try:\n{other['program'][:1500]}\nIt was no use: {new['error'][:900]}"
                if new["ok"]:
                    shown = json.loads(shell(f"cat {bug_fixing.BENCH}/reproduced.json")[1])
                    seen["shown"] = shown["program"]
                    tries.clear()
                    for t in reversed(tried):  # the later ones knew more
                        got = t["got"] = bench("try_edits", edits=t["edits"], words=t["cause"])
                        if got["ok"]:
                            return got
            tries.append(f"\n\nAn earlier try:\n{json.dumps(said['edits'])[:1500]}\nIt did not hold: {got['error'][:1800]}" + (
                "\nThat was the same change as before. Think again: what does the error say that this change does not do?" if again else ""))
        if silent and (kept := bench("find"))["ok"]:
            return kept
        found, rivals = shell(f"cat {bug_fixing.BENCH}/rivals.json")
        if found == 0 and (against := {f["breaks"] for f in json.loads(rivals)["fixes"]}):  # that is for a person to say, and they can only if they hear of it
            return _no(f"A change makes the program for the report work, but then the existing test {min(against)} fails. Does that test expect what the report wants gone, or may the report's wish not change it?")
        return _no(f"no proposed change holds. The last one: {got['error'][:300]}")

    def check(project: str) -> dict[str, Any]:
        got = bug_fixing.checked(shell, project)
        if not got["ok"]:
            return got
        # The receipt of the tests counts only after the second look, also if the model goes away or everything stops in between.
        shell(f"mv {bug_fixing.BENCH}/checked.json {bug_fixing.BENCH}/tested.json")
        note = "\nWrite it in your own way, and cover another case that the report describes, if there is one."
        why = ""
        for _ in range(SECONDS):
            said = helper.ask(LANGUAGE, head() + ask_program + note, PROGRAM, 2000)
            tried = bench("second", program=said["program"])
            if tried["ok"]:
                if tried.get("rival"):
                    return _no(f"Another fix also does all that I can check of the report, but the existing test {tried['rival']} fails with it, so I changed less. Which is right, that test or the report?")
                diff = shell(f"cd {project} && git diff $(cat {bug_fixing.BENCH}/start) | head -c {SLICE}")[1]
                if against := objection(helper, report[:REPORT], diff, "The change that was made to the project",
                                        "The project's tests pass. Look for cases of the report that the change leaves out, treats specially or gets wrong, and for changes nobody asked for. That no test was added is right."):
                    return _no(f"The fix is in the project and the tests pass, but a second look says: {against}")
                shell(f"mv {bug_fixing.BENCH}/tested.json {bug_fixing.BENCH}/checked.json")
                return got
            why = tried["error"]
            if tried["usable"]:
                break
            note += f"\n\nAn earlier try:\n{said['program'][:1500]}\nIt was no use: {why[:400]}"
        return _no(f"The fix is in the project but is not confirmed by a second look at the report: {why}")

    own = {"reproduce_bug": reproduce, "find_fix": find, "check_fix": check}
    return [replace(t, run=own[t.name]) if t.name in own else t for t in bug_fixing.tools(shell, project, send, sent)]
