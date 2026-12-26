"""Solaceo's page rules on the pages that ``write.py`` made: python pages.py DIR look|check|recheck [helped] [NUMBER...]

``look`` is the half that may be read and built on, ``check`` the half that is run once at the end. Which page is in which half follows from its number and was fixed beforehand.
"""
import hashlib
import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
REPO = HERE.parents[2]
sys.path[:0] = [str(REPO / "src"), str(REPO / "evaluation" / "three_tracks"), str(REPO / "evaluation" / "model_help")]
import browser
from playwright.sync_api import sync_playwright

# Every press is written down with what stood on the page just before it. The page's own report() is ignored: many of these pages report success whatever was done.
# In its place stands a word that says nothing about right or wrong, as a page that shows no reaction at all is rare.
WATCH = """<script>
window.presses = []; function report() { const p = document.createElement('p'); p.textContent = 'Thank you.'; document.getElementById('area').append(p); }
function standing() { return JSON.stringify([[...document.querySelectorAll('input,select,textarea')].map(e => ['checkbox', 'radio'].includes(e.type) ? e.checked : e.value), document.body.innerText.trim()]); }
function press(e) { const t = e.target.closest('button,a,summary,label,input,select,textarea,li,tr,[onclick],[role]') || e.target;
  if (e.type === 'click' && ['INPUT', 'SELECT', 'TEXTAREA', 'LABEL'].includes(t.tagName) && !['submit', 'button', 'checkbox', 'radio', 'image'].includes(t.type)) return;
  window.presses.push([standing(), t.tagName + '#' + [...document.querySelectorAll('*')].filter(x => x.tagName === t.tagName).indexOf(t)]); }
addEventListener('click', press, true); addEventListener('keydown', e => { if (e.key === 'Enter') press(e); }, true);
</script>"""
BEGIN = "<!doctype html><meta charset=utf-8>" + WATCH + "<body style='margin:0'><div id=area style='padding:8px'>"


class Page(browser.Env):
    """The tools of the web page track, on a page of an ordinary size."""

    def __init__(self, task: dict[str, Any], work: Path) -> None:
        self.play = sync_playwright().start()
        self.browser = self.play.chromium.launch(executable_path=browser.CHROMIUM)
        self.page = self.browser.new_context(offline=True, viewport={"width": 900, "height": 700}).new_page()
        file = work / "page.html"
        file.write_text(BEGIN + task["body"] + "</div></body>", encoding="utf-8")
        self.page.goto(file.as_uri())
        self.instruction = task["request"]

    def answer(self) -> list[Any]:
        """What stood there at the last press, what was pressed, and what stands there afterwards."""
        self.page.wait_for_timeout(1000)
        got = self.page.evaluate("[window.presses.at(-1) || null, standing()]")
        return list(got)


def solve(task: dict[str, Any], actions: list[dict[str, str]]) -> list[Any]:
    with tempfile.TemporaryDirectory() as tmp:
        env = Page(task, Path(tmp))
        try:
            for a in actions:
                at, value = env.page.locator(a["selector"]), a["value"]
                kind = at.evaluate("e => e.tagName === 'SELECT' ? 'select' : e.type", timeout=2000)
                if kind == "select":  # by what is shown or by its value inside
                    options = at.evaluate("e => [...e.options].map(o => [o.text.trim(), o.value])")
                    fit = [n for n, o in enumerate(options) if value.lower() in (o[0].lower(), o[1].lower())]
                    at.select_option(index=fit[0], timeout=2000)
                elif a["action"] in ("fill", "select"):
                    at.fill(value, timeout=2000)
                elif a["action"] == "press":
                    at.press(value, timeout=2000)
                elif a["action"] == "check":
                    at.check(timeout=2000)
                else:
                    at.click(timeout=2000)
            return env.answer()
        finally:
            env.close()


def works(task: dict[str, Any]) -> str:
    """Why a page can't be used, or nothing: its writer's own solution can be carried out, ends the same way twice, and does more than its last action alone."""
    if not task["solution"]:
        return "it has no solution"
    try:
        end = solve(task, task["solution"])
        if not end[0] or end != solve(task, task["solution"]):
            return "its solution does not end the same way twice, or presses nothing"
    except Exception as exc:  # noqa: BLE001 - a page whose solution can't be carried out is not used
        return f"its own solution can't be carried out: {type(exc).__name__}"
    try:
        if len(task["solution"]) > 1 and end[0] == solve(task, task["solution"][-1:])[0]:
            return "the last action alone is enough"
    except Exception:  # noqa: BLE001, S110 - the last action needs the others: good
        pass
    task["end"] = end
    return ""


def half(name: str) -> str:
    return "look" if hashlib.sha256(f"pages-1/{name}".encode()).digest()[0] % 2 else "check"


def attempt(task: dict[str, Any], helped: bool) -> dict[str, Any]:
    import models
    from solaceo_autonomous import helped_pages, page_work
    from solaceo_autonomous.model_help import Helper
    from solaceo_autonomous.pilot import Unclear

    with tempfile.TemporaryDirectory() as tmp:
        env, calls, asked, began, model = Page(task, Path(tmp)), list[str](), list[Any](), time.monotonic(), models.Local()

        def door(kind: str, prompt: str, schema: Any, most: int) -> dict[str, Any]:
            asked.append({**model.ask(prompt, schema, most, max(1.0, 300 - time.monotonic() + began)), "prompt": prompt})  # phase 1 allows 300 seconds
            return dict(asked[-1])

        def call(tool: str, **args: Any) -> Any:
            calls.append(tool)
            return env.call(tool, args)
        try:
            end = helped_pages.work(env.instruction, call, Helper(door)) if helped else page_work.carry_out(env.instruction, call)
        except Unclear as exc:
            end = {"status": "ask", "reason": str(exc)}
        except Exception as exc:  # noqa: BLE001 - a crash is a failed task
            end = {"status": "error", "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
        answer = env.answer()
        env.close()
    right = answer == task["end"]
    how = {(True, True): "right", (True, False): "FALSE DONE", (False, True): "right, not claimed", (False, False): end["status"]}[end["status"] == "done", right]
    return {"how": how, "reason": end["reason"], "calls": len(calls), "asked": asked, "seconds": round(time.monotonic() - began, 1)}


def main() -> None:
    count: Counter[Any] = Counter()
    folder, which = Path(sys.argv[1]), sys.argv[2]
    if which == "recheck":  # says nothing about the pages but how many can be used
        for file in sorted(folder.glob("[0-9][0-9].json")):
            task = json.loads(file.read_text())
            if "solution" in task:
                task["dropped"] = works(task)
                count[half(file.stem), task["dropped"] or "kept"] += 1
                file.write_text(json.dumps(task, indent=1))
        print(*(f"{n} {k}" for k, n in sorted(count.items())), sep="\n")
        return
    for file in sorted(folder.glob("[0-9][0-9].json")):
        task = json.loads(file.read_text())
        if task["dropped"] or half(file.stem) != which:
            continue
        if sys.argv[4:] and file.stem not in sys.argv[4:]:
            continue
        row = attempt(task, "helped" in sys.argv)
        count[row["how"]] += 1
        with (folder / f"{which}-{'helped' if 'helped' in sys.argv else 'rules'}.jsonl").open("a") as out:
            out.write(json.dumps({"page": file.stem, "request": task["request"], **row}) + "\n")
        if which == "look":
            print(file.stem, row["how"], row["seconds"], task["request"][:90], "|", row["reason"][:260], flush=True)
    print(dict(count))


if __name__ == "__main__":
    main()
