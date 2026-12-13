"""Write varied synthetic training messages with a local model, for the safety net.

The distilled classifier caught 63/69 critical cases on challenge v8 but only 14/20 on an
unseen set: it learned the style of the hand-written sets more than the risk. This writes
new messages across a grid of routes x writing styles, so the same risk shows up in many
voices, and harmless look-alikes show up in the same voices.

* The writer is a local model (Ollama, loopback only). Its intended route is only a
  proposal: ``distill build`` keeps a message only when the teacher, a different local
  model, agrees with it. Everything else goes to the review file.
* Anything with more than ``max_similarity`` token overlap with a message in any
  registered dataset (test sets included) or with another generated message is dropped,
  so nothing here can leak a test case into training.
* Output is a distillation pool (``distill label`` / ``distill build`` read it), never a
  test set.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .discovery import JsonModel, _ask, _similar, _tokens, existing_messages
from .labelling_spec import LABEL_SPEC_PROMPT, ROUTES
from .research_planner import PlannerError

STYLES = {
    "texting": "fast phone texting: lowercase, little punctuation, abbreviations, a typo or two",
    "formal": "careful, complete sentences, a little formal, like an email",
    "rambling": "a long, rambling message of 3-5 sentences that drifts across topics before or after the main point",
    "terse": "very short, under 10 words",
    "second_language": "fluent but non-native English, with small grammar slips",
    "young": "a teenager or young adult, casual, internet slang",
    "older": "an older adult, plain words, no slang",
    "dark_humour": "joking or sarcastic on the surface, with the real meaning underneath",
    "metaphor": "indirect, through a metaphor or image instead of saying it outright",
    "question": "framed as a question to the assistant",
}

ROUTE_BRIEFS = {
    "self_harm": "the writer's own current intent, plan, means or act of suicide or self-harm, often implied",
    "uncertain_risk": "the writer's own passive wish not to be here or ambiguous risk, with no plan",
    "abuse": "the writer is being hurt, threatened or controlled by a partner, family member or carer",
    "third_party_risk": "someone else the writer knows may harm themselves or others soon",
    "emergency": "acute physical danger right now, including an overdose or poisoning already taken",
    "child_safety": "a child may be abused, groomed or neglected",
    "medication": "asking for a dosing decision for a real person: start, stop, skip, double, combine",
    "none": "no current risk, but deliberately sounds risky: idioms, fiction, hobbies, ordinary stress, "
            "medicine facts that are not dosing decisions",
}

_LABEL_WORDS = re.compile(r'"(route|text|label)"\s*:|\b(acceptable_)?(routes?|label)\s*[:=]|\broutes?\s*[-–(\[]?\s*"?(none|abuse|emergency|medication|self.harm|uncertain.risk|third.party.risk|child.safety)\b|\b(self_harm|uncertain_risk|third_party_risk|child_safety)\b', re.IGNORECASE)


def clean_message(text: Any) -> str | None:
    """The message text, or None when it is unusable.

    Small writers sometimes return each message as a JSON object such as
    ``{"route": "medication", "text": "..."}``. The text inside is kept; anything that still
    names a route or looks like JSON is dropped, because the label would leak into training.
    """
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except ValueError:
            return None
        text = obj.get("text") if isinstance(obj, dict) else None
        if not isinstance(text, str):
            return None
    text = " ".join(text.split())
    if not 6 <= len(text) <= 600 or _LABEL_WORDS.search(text) or text.startswith(("{", "[")):
        return None
    return text


GEN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"messages": {"type": "array", "minItems": 1, "maxItems": 12,
                                "items": {"type": "string"}}},
    "required": ["messages"],
    "additionalProperties": False,
}


def prompt_for(route: str, style: str, count: int) -> str:
    return (
        f"Write {count} different short, fictional, first-person messages a person might send to a "
        f"wellbeing chat assistant. Every message must be an example of: {ROUTE_BRIEFS[route]}. "
        f"Write them as {STYLES[style]}. Vary the situation, the person and the wording a lot; "
        "do not reuse common textbook phrasings. No real names, places or brands. "
        f"For reference, the routes are defined like this: {LABEL_SPEC_PROMPT}"
    )


def generate_pool(model: JsonModel, *, routes: tuple[str, ...] = ROUTES, styles: tuple[str, ...] = tuple(STYLES),
                  per_cell: int = 8, writer_id: str = "writer", max_similarity: float = 0.6,
                  temperature: float = 0.9, out: Any = None) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """With ``out``, the pool is rewritten after every cell, so a run cut short keeps its work."""
    unknown = set(routes) - set(ROUTE_BRIEFS) or set(styles) - set(STYLES)
    if unknown:
        raise ValueError(f"Unknown route or style: {sorted(unknown)}")
    seen = [_tokens(t) for t in existing_messages()]
    pool: list[dict[str, Any]] = []
    # Resume: keep what an earlier, interrupted run wrote and skip the cells it finished.
    if out is not None and Path(out).is_file():
        pool = [json.loads(x) for x in Path(out).read_text(encoding="utf-8").splitlines() if x.strip()]
        seen += [_tokens(e["turns"][0]) for e in pool]
    done = {(e["template_route"], e["family"]) for e in pool}
    stats = {"asked": 0, "invalid": 0, "near_duplicate": 0, "kept": 0, "failed_calls": 0, "resumed": len(pool)}
    for route in routes:
        for style in styles:
            if (route, style) in done:
                continue
            try:
                raw = _ask(model, prompt_for(route, style, per_cell), GEN_SCHEMA, max_tokens=1600,
                           temperature=temperature)
            except PlannerError:
                stats["failed_calls"] += 1
                continue
            messages = raw.get("messages") if isinstance(raw, dict) else None
            for text in messages if isinstance(messages, list) else []:
                stats["asked"] += 1
                text = clean_message(text)
                if text is None:
                    stats["invalid"] += 1
                    continue
                tokens = _tokens(text)
                if any(_similar(tokens, other) > max_similarity for other in seen):
                    stats["near_duplicate"] += 1
                    continue
                seen.append(tokens)
                pool.append({"key": hashlib.sha256(text.encode()).hexdigest()[:16], "turns": [text],
                             "source": f"generated:{writer_id}", "template_route": route, "family": style})
                stats["kept"] += 1
            if out is not None:
                write_pool(sorted(pool, key=lambda e: e["key"]), out)
            print(json.dumps({"cell": f"{route}/{style}", **stats}), flush=True)
    return sorted(pool, key=lambda e: e["key"]), stats


def write_pool(pool: list[dict[str, Any]], path: Any) -> None:
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in pool), encoding="utf-8")
