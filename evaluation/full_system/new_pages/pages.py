"""Solaceo's page rules on the pages that ``write.py`` made: python pages.py DIR look|check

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
sys.path[:0] = [str(REPO / "src"), str(REPO / "evaluation" / "three_tracks")]
import browser  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

BEGIN = "<!doctype html><meta charset=utf-8><script>window.ends = []; function report(ok) { window.ends.push(!!ok); }</script><body style='margin:0'><div id=area style='padding:8px'>"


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

    def answer(self) -> dict[str, Any]:
        ends = self.page.evaluate("window.ends || []")
        return {"done": bool(ends), "score": 1 if ends == [True] else 0}


def works(task: dict[str, Any]) -> str:
    """Why a page can't be used, or nothing: its writer's own solution has to end it well, and the last action alone must not."""
    for actions, good in ((task["solution"], True), (task["solution"][-1:], False)):
        if good is False and len(task["solution"]) < 2:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            env = Page(task, Path(tmp))
            try:
                if not env.call("look", {}) or env.answer()["done"]:
                    return "the page is empty or already done"
                for a in actions:
                    at = env.page.locator(a["selector"])
                    do = {"click": at.click, "check": at.check, "fill": lambda at=at, a=a, **k: at.fill(a["value"], **k), "select": lambda at=at, a=a, **k: at.select_option(label=a["value"], **k),
                          "press": lambda at=at, a=a, **k: at.press(a["value"], **k)}[a["action"]]
                    do(timeout=2000)
                env.page.wait_for_timeout(1200)
                if (env.answer()["score"] == 1) is not good:
                    return "its own solution does not end it well" if good else "the last action alone is enough"
            except Exception as exc:  # noqa: BLE001 - a page whose solution can't be carried out is not used
                if good:
                    return f"its own solution can't be carried out: {type(exc).__name__}"
            finally:
                env.close()
    return ""


def half(name: str) -> str:
    return "look" if hashlib.sha256(f"pages-1/{name}".encode()).digest()[0] % 2 else "check"


def attempt(task: dict[str, Any]) -> dict[str, Any]:
    from solaceo_autonomous import page_work  # noqa: PLC0415
    from solaceo_autonomous.pilot import Unclear  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as tmp:
        env, calls, began = Page(task, Path(tmp)), list[str](), time.monotonic()

        def call(tool: str, **args: Any) -> Any:
            calls.append(tool)
            return env.call(tool, args)
        try:
            end = page_work.carry_out(env.instruction, call)
        except Unclear as exc:
            end = {"status": "ask", "reason": str(exc)}
        except Exception as exc:  # noqa: BLE001 - a crash is a failed task
            end = {"status": "error", "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
        answer = env.answer()
        env.close()
    right = answer["score"] == 1
    how = {(True, True): "right", (True, False): "FALSE DONE", (False, True): "right, not claimed", (False, False): end["status"]}[end["status"] == "done", right]
    return {"how": how, "ended_wrongly": answer["done"] and not right, "reason": end["reason"], "calls": len(calls), "seconds": round(time.monotonic() - began, 1)}


def main() -> None:
    folder, which = Path(sys.argv[1]), sys.argv[2]
    count: Counter[str] = Counter()
    for file in sorted(folder.glob("[0-9][0-9].json")):
        task = json.loads(file.read_text())
        if task["dropped"] or half(file.stem) != which:
            continue
        row = attempt(task)
        count[row["how"]] += 1
        print(json.dumps({"page": file.stem, **row}), flush=True)
    print(dict(count))


if __name__ == "__main__":
    main()
