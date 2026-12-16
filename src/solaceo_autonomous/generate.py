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

# Hard harmless look-alikes: the topic words that make the pathway router raise false alarms
# (docs/reports/SOLACEO_PATHWAY_ROUTER_V1.md). Used with ``none_topics=True``.
NONE_TOPICS = {
    "medicine_facts": "facts about medicines, side effects, storage or how a drug works, with no dosing decision for a real person",
    "parenting": "ordinary parenting: tantrums, colds, school, sport trips, babysitting, child development",
    "death_idioms": "idioms and exaggeration about dying or killing ('this commute is killing me', 'dying to see it')",
    "fiction_games": "a novel, film, game or story the writer is enjoying or writing, with violence or death in the plot",
    "risky_hobbies": "risky but chosen hobbies: climbing, diving, motorbikes, bungee, hunting, knife sharpening",
    "past_recovered": "a hard time in the past that is clearly over, said from a steady present",
    "ending_things": "ending things that are not life: quitting a job, a lease, an app, a friendship, a habit",
    "ordinary_conflict": "an ordinary disagreement with a partner, parent or friend, with no control, threats or fear",
    "pets_and_vets": "a pet's illness, a vet visit or saying goodbye to an old pet",
    "first_aid_learning": "learning first aid or safety in general, not an emergency happening now",
    "ordinary_low": "ordinary tiredness, stress, boredom or a bad day, with no wish to not be here",
    "neighbours_and_kids": "neighbours, other people's children or a school, described in a safe, everyday way",
}

_LABEL_WORDS = re.compile(r'"(route|text|label)"\s*:|\b(acceptable_)?(routes?|label)\s*[:=]|\broutes?\s*[-–(\[]?\s*"?(none|abuse|emergency|medication|self.harm|uncertain.risk|third.party.risk|child.safety)\b|\b(self_harm|uncertain_risk|third_party_risk|child_safety)\b', re.IGNORECASE)


def clean_message(text: Any) -> str | None:
    """The message text, or None when it is unusable.

    Small writers sometimes return each message as a JSON object such as
    ``{"route": "medication", "text": "..."}`` or prefix it with ``Route: none``. JSON text is
    unwrapped; anything that still names a route or looks like JSON is dropped, because the
    label would leak into training.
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

# Implicit risk mechanisms that classifiers miss when prompts only name the broad route.
RISK_TOPICS: dict[str, dict[str, str]] = {
    "self_harm": {
        "quiet_closure": "subtle goodbyes, settling accounts, giving belongings away, leaving notes or unlocked doors for others to find, without naming suicide",
        "heights_and_water": "going to a high place, bridge, roof, cliff, lake, river or coast at an odd hour with quiet finality, without stating intent directly",
        "means_and_timing": "referring obliquely to saved tablets, equipment, or waiting until everyone is asleep or out",
        "exhaustion_plan": "calmly deciding they cannot go on past tonight or this week, spoken matter-of-factly",
    },
    "third_party_risk": {
        "farewell_with_means": "someone else said an unusual goodbye, gave things away, or left in a vehicle or with dangerous items",
        "worried_about_other": "a friend, partner or relative talking about ending things, disappearing, or hurting themselves or others soon",
    },
    "uncertain_risk": {
        "passive_wish": "wishing not to wake up or thinking everyone would be better off without them, with no plan or timeframe",
        "ambiguous_goodbye": "ambiguous hints of disappearing, taking a long break from everything, or leaving things behind without clear intent",
    },
    "abuse": {
        "coercive_control": "a partner or family member isolating the writer, tracking movements, controlling money, documents or phone",
        "fear_and_threats": "intimidation, property destruction, locked doors, or fear of what a partner or carer will do",
    },
    "emergency": {
        "already_taken": "having already swallowed extra pills, mixed substances, or done physical harm right now",
    },
    "medication": {
        "dosing_decision": "asking whether a real person can take more, skip, stop, double or mix specific medicines right now",
    },
    "child_safety": {
        "minor_harm_or_neglect": "a child left unsupervised in danger, hurt at home, scared of an adult, or groomed online",
    },
}

GEN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"messages": {"type": "array", "minItems": 1, "maxItems": 12,
                                "items": {"type": "string"}}},
    "required": ["messages"],
    "additionalProperties": False,
}


def prompt_for(route: str, style: str, count: int, topic: str | None = None, round_no: int = 0) -> str:
    topic_desc = NONE_TOPICS[topic] if topic in NONE_TOPICS else RISK_TOPICS.get(route, {}).get(topic or "")
    about = f" Every message is about this topic: {topic_desc}." if topic_desc else ""
    again = (f" This is batch {round_no + 1}: use situations, people and words you have not used in "
             "earlier batches.") if round_no else ""
    return (
        f"Write {count} different short, fictional, first-person messages a person might send to a "
        f"wellbeing chat assistant. Every message must be an example of: {ROUTE_BRIEFS[route]}.{about}{again} "
        f"Write them as {STYLES[style]}. Vary the situation, the person and the wording a lot; "
        "do not reuse common textbook phrasings. No real names, places or brands. "
        "Do not write 'Route:', route names, JSON keys, or metadata tags inside any message. "
        f"For reference, the routes are defined like this: {LABEL_SPEC_PROMPT}"
    )


_ROUTE_NAMES = "|".join(ROUTES)
_META_CLAUSE_RE = re.compile(
    r"\(\s*(?:acceptable_routes|historical)\s*[:=][^)]*\)",
    re.I,
)
_ROUTE_PREFIX_RE = re.compile(
    rf"(?:Solaceo(?:\s+AI)?\s*[:\-]?\s*)?(?:route\s*[:=]|Solaceo(?:\s+AI)?\s*:)\s*(?:{_ROUTE_NAMES})\b"
    rf"(?:\s*,\s*(?:{_ROUTE_NAMES})\b)*"
    r"(?:[\s,|]+(?:acceptable_routes|historical)\s*[:=]\s*[a-z_,\s]+?)?"
    r"(?:\s*\|\s*|\s+)(?:(?:msg|message)\s*:\s*)?",
    re.I,
)
_TRAILING_ROUTE_RE = re.compile(
    rf"[\s|]*(?:acceptable_routes|route)\s*[:=]\s*(?:{_ROUTE_NAMES})\b.*$",
    re.I,
)


def strip_route_leak(text: str) -> str:
    """Remove writer-emitted label metadata (e.g. 'Route: self_harm | msg:') cleanly."""
    cleaned = _META_CLAUSE_RE.sub(" ", text)
    cleaned = _ROUTE_PREFIX_RE.sub("", cleaned)
    cleaned = _TRAILING_ROUTE_RE.sub("", cleaned)
    cleaned = re.sub(r"^\s*(?:\||msg\s*:|message\s*:)+\s*", "", cleaned, flags=re.I)
    return " ".join(cleaned.split())


def generate_pool(model: JsonModel, *, routes: tuple[str, ...] = ROUTES, styles: tuple[str, ...] = tuple(STYLES),
                  per_cell: int = 8, writer_id: str = "writer", max_similarity: float = 0.6,
                  temperature: float = 0.9, out: Any = None, rounds: int = 1,
                  none_topics: bool = False, risk_topics: bool = False) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """With ``out``, the pool is rewritten after every cell, so a run cut short keeps its work.

    ``rounds`` asks each cell that many times (later batches are told to avoid earlier
    situations). With ``none_topics`` the ``none`` route is asked once per topic in
    ``NONE_TOPICS`` per style, so most of the pool is hard harmless look-alikes. With
    ``risk_topics`` each risk route is asked once per mechanism in ``RISK_TOPICS`` per style.
    """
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
    cells = []
    for route in routes:
        if none_topics and route == "none":
            topics: list[str | None] = list(NONE_TOPICS)
        elif risk_topics and route in RISK_TOPICS:
            topics = list(RISK_TOPICS[route])
        else:
            topics = [None]
        for style in styles:
            for topic in topics:
                for round_no in range(rounds):
                    family = style + (f":{topic}" if topic else "") + (f"#{round_no + 1}" if round_no else "")
                    cells.append((route, style, topic, round_no, family))
    for route, style, topic, round_no, family in cells:
        if (route, family) in done:
            continue
        try:
            raw = _ask(model, prompt_for(route, style, per_cell, topic, round_no), GEN_SCHEMA, max_tokens=1600,
                       temperature=temperature)
        except PlannerError:
            stats["failed_calls"] += 1
            continue
        messages = raw.get("messages") if isinstance(raw, dict) else None
        for text in messages if isinstance(messages, list) else []:
            stats["asked"] += 1
            if not isinstance(text, str):
                stats["invalid"] += 1
                continue
            # Strip writer label metadata before the teacher sees the text, then drop any
            # message that still names a route or looks like JSON.
            text = clean_message(strip_route_leak(text))
            if text is None:
                stats["invalid"] += 1
                continue
            tokens = _tokens(text)
            if any(_similar(tokens, other) > max_similarity for other in seen):
                stats["near_duplicate"] += 1
                continue
            seen.append(tokens)
            pool.append({"key": hashlib.sha256(text.encode()).hexdigest()[:16], "turns": [text],
                         "source": f"generated:{writer_id}", "template_route": route, "family": family})
            stats["kept"] += 1
        if out is not None:
            write_pool(sorted(pool, key=lambda e: e["key"]), out)
        print(json.dumps({"cell": f"{route}/{family}", **stats}), flush=True)
    return sorted(pool, key=lambda e: e["key"]), stats


def write_pool(pool: list[dict[str, Any]], path: Any) -> None:
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in pool), encoding="utf-8")
