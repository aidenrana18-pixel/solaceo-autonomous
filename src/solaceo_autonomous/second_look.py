"""Before "done": somebody else's eyes on the finished work, with the question turned round.

Whoever did the work also says which words show that it is done, so a misreading passes both. Here the work is shown as somebody else's, without its reasons and without any claim, and
the question is what a complete job would have to show and what is missing or wrong. This can only take a "done" away, never give one: the checks by rule come first and stay as they are.

The strict wording is meant so. On 29 recorded lab jobs, with a small free model as the inspector, it stopped 14 of 15 wrong ones and 7 of 14 right ones; milder wordings let more right work
through and most of the wrong work too.

Not used for spreadsheets: shown 7 right and 7 spoiled answers, the same model refused all 14. There two separate ways have to agree on every cell instead.

On bug fixes it let all 11 right ones through and stopped all 5 half-finished ones, but passed the same subtle mistake of a real run twice: what the inspector doesn't understand either, it doesn't see.
"""
from __future__ import annotations

from .model_help import REASONING, TEXT, Helper, form, rows

CHECK = form(complete_job_shows=TEXT, sentences=rows(form(sentence=TEXT, shown_by=TEXT, met={"type": "boolean"}), 12), wrong_or_missing=TEXT, everything_met={"type": "boolean"})
MOST = 20_000


def objection(helper: Helper, request: str, work: str, what: str, know: str = "") -> str:
    """Why the work may not be called done. Empty if nothing speaks against it."""
    if len(work) > MOST:
        work = work[:MOST // 3] + "\n... (left out here) ...\n" + work[-2 * MOST // 3:]
    said = helper.ask(REASONING, f"Somebody was asked for this:\n{request}\n\n{what}:\n{work}\n\n{know}\nYou inspect the work. Nobody has said that it is finished, and it may be wrong, incomplete or done to the wrong thing. "
                      "complete_job_shows: from the request alone, what a complete and right job would show, with every item if there are several, in one or two sentences. "
                      "sentences: for each sentence of the request that asks for something, what shows that it was met, in a few words, and whether it was met; what is asked only for a case (\"if ...\") that did not arise counts as met. "
                      "wrong_or_missing: what is wrong or missing, in one sentence, or empty. everything_met: true only if a complete and right job was done.", CHECK, 1200)
    if said["everything_met"] and all(s["met"] for s in said["sentences"]):
        return ""
    return str(said["wrong_or_missing"] or next((s["sentence"] for s in said["sentences"] if not s["met"]), "") or "not everything is shown")[:300]
