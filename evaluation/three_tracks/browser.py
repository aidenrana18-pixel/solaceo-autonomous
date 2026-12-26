"""Computer operation track, second half: small web pages operated in a real Chromium (MiniWoB++).

The page itself decides whether the job was done. The agent never sees that score and has no script access.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any, ClassVar

import miniwob
from playwright.sync_api import sync_playwright

PAGES = Path(miniwob.__file__).parent / "html" / "miniwob"
CHROMIUM = os.environ.get("TRACKS_CHROMIUM", "/opt/pw-browsers/chromium")
_LOOK = """() => [...document.querySelectorAll('#area, #area *')].flatMap((e, i) => {
  const b = e.getBoundingClientRect(); e.setAttribute('data-ref', i);
  if (!b.width && !b.height || getComputedStyle(e).visibility === 'hidden') return [];
  const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join(' ').trim();
  return [{ref: i, tag: e.tagName.toLowerCase(), text: own, value: e.value ?? null, type: e.getAttribute('type'),
           checked: e.checked ?? null, class: e.getAttribute('class'), color: e.getAttribute('fill'),
           name: (e.labels?.length ? [...e.labels].map(l => l.innerText).join(' ') : '') || e.getAttribute('aria-label') || e.getAttribute('title') || e.getAttribute('alt'), hint: e.getAttribute('placeholder'),
           options: e.tagName === 'SELECT' ? [...e.options].map(o => o.text.trim()) : null, chosen: e.tagName === 'SELECT' ? (e.selectedOptions[0]?.text.trim() ?? '') : null,
           range: e.type === 'range' ? [e.min || 0, e.max || 100, e.step || 1].map(Number) : null, pressable: getComputedStyle(e).cursor === 'pointer',
           box: [b.x, b.y, b.width, b.height].map(Math.round)}]; })"""


class Env:
    TOOLS: ClassVar[dict[str, str]] = {
        "look": "List what is on the page, each with a ref.",  # since 26 December 2026 also names, options and ranges, as any browser tells a screen reader
        "screenshot": "A PNG of the page, base64.",
        "click": "Click: {ref} or {x, y}.",
        "hover": "Move the pointer: {ref} or {x, y}.",
        "drag": "Drag: {from: [x, y], to: [x, y]}.",
        "type": "Type into the focused field: {text}.",
        "press": "Press a key or combination: {key}, for example \"Enter\" or \"Control+C\".",
        "select": "Choose in a drop-down: {ref, option}.",
    }
    READ_ONLY = frozenset({"look", "screenshot"})

    def __init__(self, task: dict[str, Any], work: Path) -> None:
        self.play = sync_playwright().start()
        self.browser = self.play.chromium.launch(executable_path=CHROMIUM)
        self.page = self.browser.new_context(offline=True, viewport={"width": 400, "height": 400}).new_page()
        self.page.goto((PAGES / f"{task['page']}.html").as_uri())
        self.page.evaluate("seed => { Math.seedrandom(seed); core.EPISODE_MAX_TIME = 3600000; core.startEpisodeReal(); }",
                           task["seed"])
        # The page draws its own score beside the job. It must not be in the agent's pictures (found on 26 December 2026; no agent before then took any).
        self.page.add_style_tag(content="#reward-display, #click-canvas { visibility: hidden !important; }")
        self.instruction: str = self.page.evaluate("core.getUtterance()")
        if isinstance(self.instruction, dict):
            self.instruction = self.instruction["utterance"]

    def _point(self, args: dict[str, Any]) -> tuple[float, float]:
        if "ref" not in args:
            return args["x"], args["y"]
        at = self.page.locator(f"[data-ref='{int(args['ref'])}']")
        at.scroll_into_view_if_needed(timeout=2000)
        box = at.bounding_box(timeout=2000)
        if not box:
            raise ValueError("that is not visible")
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        page = self.page
        if tool == "look":
            return page.evaluate(_LOOK)
        if tool == "screenshot":
            return base64.b64encode(page.screenshot()).decode()
        if tool == "click":
            page.mouse.click(*self._point(args))
        elif tool == "hover":
            page.mouse.move(*self._point(args))
        elif tool == "drag":
            page.mouse.move(*args["from"])
            page.mouse.down()
            page.mouse.move(*args["to"], steps=10)
            page.mouse.up()
        elif tool == "type":
            page.keyboard.type(str(args["text"]))
        elif tool == "press":
            page.keyboard.press(args["key"])
        else:
            page.locator(f"[data-ref='{int(args['ref'])}']").select_option(label=args["option"], timeout=2000)
        return "ok"

    def answer(self) -> dict[str, Any]:
        return dict(self.page.evaluate("({done: WOB_DONE_GLOBAL, score: WOB_RAW_REWARD_GLOBAL})"))

    def close(self) -> None:
        self.browser.close()
        self.play.stop()


def grade(task: dict[str, Any], label: dict[str, Any], answer: dict[str, Any], work: Path) -> dict[str, Any]:
    return {"right": bool(answer["done"]) and answer["score"] >= 1,
            "why": f"the page says {'finished' if answer['done'] else 'not finished'}, score {answer['score']}"}


def admissible(task: dict[str, Any], label: dict[str, Any], work: Path) -> str:
    env = None
    try:
        env = Env(task, work)
        if not env.instruction.strip() or not env.call("look", {}):
            return "the page shows no task"
        return "counts as done untouched" if grade(task, label, env.answer(), work)["right"] else ""
    except Exception as exc:  # noqa: BLE001
        return f"the page does not load: {str(exc)[:120]}"
    finally:
        if env:
            env.close()
