"""Ask a language model for help without believing it.

A model may say what a request means ("language") or propose a solution ("reasoning"). It has no tools, it can approve nothing,
and nothing it says counts as evidence: the caller tries a proposal and looks at what really happened.

``Helper`` is the only way to a model. ``door`` is supplied from outside and is where calls are counted and limited. Every
usable answer is kept, so that work which stopped because the model was away goes on later without asking again.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from .schema_validation import SchemaValidationError, validate_instance

LANGUAGE, REASONING = "language", "reasoning"
Door = Callable[[str, str, Mapping[str, Any], int], Mapping[str, Any]]  # kind, prompt, schema, tokens -> {"text"} or {"error"}


class NoHelp(Exception):
    """The model is away, out of its allowance, or gives nothing usable. Never a reason to guess."""


class Helper:
    def __init__(self, door: Door, saved: Iterable[Mapping[str, Any]] = ()) -> None:
        self._door = door
        self.saved = [dict(s) for s in saved]
        self._known = {s["key"]: s["answer"] for s in self.saved}

    def ask(self, kind: str, prompt: str, schema: Mapping[str, Any], max_tokens: int) -> dict[str, Any]:
        """An answer in the wanted form. One more try if the form is wrong or the model does not answer."""
        key = hashlib.sha256(json.dumps([kind, prompt, schema, max_tokens], sort_keys=True).encode()).hexdigest()[:20]
        if key in self._known:
            return dict(self._known[key])
        why = ""
        for _ in range(2):
            got = self._door(kind, prompt, schema, max_tokens)
            if "text" not in got:
                why = str(got.get("error", "no answer"))
                continue
            try:
                answer = json.loads(got["text"])
                validate_instance(dict(schema), answer)
            except (ValueError, TypeError, SchemaValidationError) as exc:
                why = f"its answer cannot be used ({str(exc)[:120]})"
                continue
            self._known[key] = answer
            self.saved.append({"key": key, "answer": answer})
            return dict(answer)
        raise NoHelp(f"the model could not help: {why}")


def form(**fields: Any) -> dict[str, Any]:
    """A schema in which every field is required."""
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


TEXT: dict[str, Any] = {"type": "string"}


def rows(item: Mapping[str, Any], most: int) -> dict[str, Any]:
    return {"type": "array", "items": dict(item), "maxItems": most}
