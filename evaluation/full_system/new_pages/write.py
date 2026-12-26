"""New small web pages, written by a free model that has never seen Solaceo's page rules: python write.py jobs|pages DIR

The model gets no hint of how Solaceo works. A first list of jobs asked for no number of actions and gave mostly single presses; it was put aside. A page is kept only if the model's own solution ends it well and pressing its last button alone does not (see pages.py).
"""
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parents[1] / "model_help"), str(HERE)]
from pages import works

import models

TEXT = {"type": "string"}


def form(**fields: Any) -> dict[str, Any]:
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


JOBS = ("List 40 different small jobs that people do on ordinary web pages, each on one page, by mouse and keyboard, without a login or outside knowledge. Each needs three to six actions, "
        "such as filling in fields, choosing from lists or options, ticking, setting amounts, finding the right row of a table or list, sorting, filtering, changing or removing an entry, and "
        "then a last press that finishes the job. Make them as different as you can in the kind of page and in what has to be operated. Each is one short sentence of at most 20 words that "
        "names the kind of page and the job.")
PAGE = """Write one small, plain web page for this everyday job: {job}

- body: the HTML inside <body>, with its own <style> and <script> if needed, at most 45 short lines. Ordinary elements and ordinary wording, as on a real site. No outside files, no alert.
- request: what a person would say to an assistant that should do the job on this page, in one or two natural sentences. It holds every value that is needed.
- The page's script calls report(true) once when the job was finished exactly as requested, and report(false) if it was finished wrongly. The function report exists already. The job
  ends with the person's last action on the page, and nothing on the page says what is right or wrong before that.
- solution: the actions that do the job rightly, in order. Each has an action (click, fill, select, check, press), a CSS selector and a value (the text, the visible option or the key;
  empty for click and check).

Keep the page short."""
ACTION = form(action={"type": "string", "enum": ["click", "fill", "select", "check", "press"]}, selector=TEXT, value=TEXT)


def main() -> None:
    what, folder = sys.argv[1], Path(sys.argv[2])
    folder.mkdir(parents=True, exist_ok=True)
    model = models.Local()
    if what == "jobs":
        file = folder / "jobs.json"
        old = json.loads(file.read_text()) if file.exists() else []
        other = "\n\nThey have to be other jobs, with other things to operate, than these:\n" + "\n".join(old) if old else ""
        got = model.ask(JOBS + other, form(jobs={"type": "array", "items": TEXT, "minItems": 40, "maxItems": 40}), 2000, 1500)
        file.write_text(json.dumps(old + json.loads(got["text"])["jobs"], indent=1))
        return
    for n, job in enumerate(json.loads((folder / "jobs.json").read_text())):
        file = folder / f"{n:02}.json"
        if file.exists():
            continue
        got = model.ask(PAGE.format(job=job), form(body=TEXT, request=TEXT, solution={"type": "array", "items": ACTION}), 2200, 1200)
        page = {"job": job, **(json.loads(got["text"]) if "text" in got else {"error": got["error"]})}
        page["dropped"] = page.get("error") or works(page)
        file.write_text(json.dumps(page, indent=1))
        print(n, "dropped: " + page["dropped"][:80] if page["dropped"] else "kept", flush=True)  # nothing of what the page is like


if __name__ == "__main__":
    main()
