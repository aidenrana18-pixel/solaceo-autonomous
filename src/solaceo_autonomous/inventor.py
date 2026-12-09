"""InventorPlanner: the planner invents new methods and runs them without per-method approval.

How far that goes, and no further:

* It first works through the approved operation ladder (``cycle.ModelPlanner``).
* Then the local model invents *recipes* for ``composed_method_v1`` (see ``composer.py``):
  feature blocks, weights and a classifier. A recipe is data, checked by
  ``composer.validate_recipe`` and run by fixed, reviewed code. The operation itself is
  approved once in ``policy.json``; the recipes inside it need no approval.
* Every cycle still goes through preflight, the kill switch, the hash-chained registry
  and honest recording. Nothing here can change Solaceo AI, policy or permissions, and
  promotion stays human.
* The planner only sees development cross-validation scores. Scores on held-back
  datasets are recorded for humans and filtered out of everything the planner sees.
* It stops (needs a human) after ``max_recipes`` inventions on a dataset or when
  ``plateau`` inventions in a row fail to beat the best score: searching longer on the
  same data mostly finds noise.
"""
from __future__ import annotations

import json
import random
from datetime import UTC, datetime
from typing import Any

from . import composer
from .cycle import EVIDENCE_FIELDS, CycleBlocked, ModelPlanner, Plan
from .research_planner import PlannerError

OPERATION = "composed_method_v1"
BUDGET_EXHAUSTED = "Invention budget used"
PLATEAU = "Invention plateau"
MARGIN = 0.01


def _visible(model_id: str) -> bool:
    """Scores the planner may see: development CV only, never held-back sets."""
    return "-heldback-" not in model_id


def _primary(model_id: str) -> bool:
    return _visible(model_id) and not model_id.endswith("-grouped")


def embeddings_available() -> bool:
    from .operations import EMBEDDING_MODEL
    from .settings import load_settings

    return (load_settings().models_dir / EMBEDDING_MODEL / "model.safetensors").is_file()


def _recipe_from_method(method: str) -> dict[str, Any] | None:
    if not method.startswith("Invented recipe "):
        return None
    text = method[len("Invented recipe "):]
    try:
        value, _ = json.JSONDecoder().raw_decode(text)
        return value if isinstance(value, dict) else None
    except ValueError:
        return None


IDEA_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"idea": {"type": "string"}, "recipe": composer.RECIPE_SCHEMA},
    "required": ["idea", "recipe"],
    "additionalProperties": False,
}


class InventorPlanner:
    def __init__(self, provider: Any, goal: str, policy: dict[str, Any], dataset_id: str, *,
                 label_field: str = "strategy", text_field: str = "text", group_field: str = "pair_id",
                 holdout_datasets: tuple[str, ...] = (), max_recipes: int = 30, plateau: int = 8,
                 seed: int | None = None) -> None:
        self.provider = provider
        self.goal = goal
        self.policy = policy
        self.dataset_id = dataset_id
        self.label_field = label_field
        self.text_field = text_field
        self.group_field = group_field
        self.holdout_datasets = holdout_datasets
        self.max_recipes = max_recipes
        self.plateau = plateau
        self.rng = random.Random(seed)

    # -- ladder first ---------------------------------------------------------
    def plan(self, observation: dict[str, Any]) -> Plan:
        from .operations import OPERATION_LADDER, OPERATION_MODEL_IDS

        runs = [r for r in observation["completed_runs"] if self.dataset_id in r["dataset_ids"]]
        tried = {k for r in runs for k in r["development_metrics"]}
        allowed = set(self.policy.get("allowed_operations", []))
        if any(op in allowed and OPERATION_MODEL_IDS[op] not in tried for op in OPERATION_LADDER):
            # Only call the model for the ladder when a ladder step is actually left.
            return ModelPlanner(self.provider, self.goal, self.policy, self.label_field,
                                dataset_id=self.dataset_id).plan(observation)
        if OPERATION not in self.policy.get("allowed_operations", []):
            raise CycleBlocked("No approved operation left, and composed_method_v1 is not approved in policy.json.")
        return self._invent(observation)

    # -- invention ------------------------------------------------------------
    def _invent(self, observation: dict[str, Any]) -> Plan:
        runs = [r for r in observation["completed_runs"] if self.dataset_id in r["dataset_ids"]]

        def best_primary(run: dict[str, Any]) -> float:
            scores = [m.get("accuracy", 0.0) for k, m in run["development_metrics"].items() if _primary(k)]
            return max(scores) if scores else -1.0

        scored = [r for r in runs if best_primary(r) >= 0]
        if not scored:
            raise CycleBlocked("No verified evidence on this dataset; run a baseline cycle first.")
        best = max(scored, key=best_primary)
        best_accuracy = best_primary(best)
        invented = [r for r in runs if any(k.startswith("composed-") for k in r["development_metrics"])]
        if len(invented) >= self.max_recipes:
            raise CycleBlocked(f"{BUDGET_EXHAUSTED}: {len(invented)} recipes tried on {self.dataset_id}. "
                               "A human should add data or a new held-back set before searching further.")
        recent = invented[-self.plateau:]
        if len(recent) == self.plateau and all(best_primary(r) <= best_primary(best) and r is not best for r in recent):
            raise CycleBlocked(f"{PLATEAU}: the last {self.plateau} recipes did not beat {best_accuracy:.4f} "
                               f"on {self.dataset_id}. A human should add data or a new idea.")
        if best_accuracy >= 1.0:
            raise CycleBlocked(f"{PLATEAU}: {self.dataset_id} is already at 1.0; nothing left to beat.")

        tried_ids = {k for r in runs for k in r["development_metrics"]}
        history = []
        for run in invented[-12:]:
            recipe = _recipe_from_method(run.get("method", ""))
            if recipe:
                history.append({"recipe": recipe, "scores": {k: m for k, m in run["development_metrics"].items() if _visible(k)}})
        leaderboard = sorted(
            ({"model_id": k, "accuracy": m.get("accuracy")} for r in scored for k, m in r["development_metrics"].items() if _visible(k)),
            key=lambda e: -(e["accuracy"] or 0))[:10]
        idea, recipe = self._draft(leaderboard, history, tried_ids)

        target = f"{min(1.0, best_accuracy + MARGIN):.4f}".rstrip("0").rstrip(".")
        rid = composer.recipe_id(recipe)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        proposal = {
            "proposal_id": f"invent-{rid[9:]}-{stamp}"[:64],
            "goal": self.goal,
            "hypothesis": f"Invented method {rid} raises accuracy to at least {target}, above the best verified {best_accuracy:.4f}.",
            "objective": best["objective"],
            "dataset_class": "synthetic_development",
            "dataset_version": self.dataset_id,
            "split": "development",
            "baseline_id": best["baseline_id"],
            "metrics": ["accuracy", "macro_f1"],
            "stop_conditions": [f"metric:accuracy:>=:{target}", "guard:dataset_integrity"],
            "rationale": (f"Planner-invented recipe after verified run {best['run_id']}: {idea}")[:2000],
            "limitations": ["Synthetic development data only.",
                            ("Automated search over many recipes on one dataset overstates the best score; "
                             "confirm on a held-back set before believing it.")],
        }
        args = {"label_field": self.label_field, "text_field": self.text_field, "group_field": self.group_field,
                "recipe": recipe, "holdout_datasets": tuple(self.holdout_datasets)}
        evidence = {key: best[key] for key in EVIDENCE_FIELDS}
        return Plan(proposal, OPERATION, self.dataset_id, args, evidence)

    def _draft(self, leaderboard: list[dict[str, Any]], history: list[dict[str, Any]],
               tried: set[str]) -> tuple[str, dict[str, Any]]:
        embeddings = embeddings_available()
        features = [f for f in composer.FEATURE_TYPES if embeddings or f != "embedding"]
        prompt = (
            "You invent text-classification methods for Solaceo Autonomous. Design ONE new recipe that "
            "you expect to beat the leaderboard. A recipe combines 1-3 feature blocks (types: "
            + ", ".join(features) + "; 'char' takes n=2..5; each has a weight 0.1-1.0 and idf true/false) "
            "with a classifier (centroid, knn with k=1..9, or naive_bayes) and remove_stopwords. "
            "Learn from TRIED_RECIPES: do not repeat one, change what did badly, combine what did well. "
            "idea: one sentence on why this should work.\n\n"
            "GOAL=" + json.dumps(self.goal) + "\n"
            "LEADERBOARD=" + json.dumps(leaderboard) + "\n"
            "TRIED_RECIPES=" + json.dumps(history)
        )
        feedback = ""
        for _ in range(3):
            try:
                text = self.provider.complete_json_text(prompt + feedback, IDEA_SCHEMA, max_tokens=600, temperature=0.8)
                raw = json.loads(text)
                recipe = composer.validate_recipe(raw.get("recipe"), embeddings_available=embeddings)
                idea = " ".join(str(raw.get("idea", "")).split())[:400] or "no reason given"
            except (PlannerError, composer.RecipeError, ValueError, AttributeError) as exc:
                feedback = f"\n\nYOUR_PREVIOUS_ANSWER_WAS_REJECTED={json.dumps(str(exc))}"
                continue
            if composer.recipe_id(recipe) in tried:
                feedback = "\n\nYOUR_PREVIOUS_RECIPE_WAS_ALREADY_TRIED. Invent a different one."
                continue
            return idea, recipe
        # A small model may keep repeating itself; keep exploring with a random neighbour
        # of the best recipe so far rather than stalling. Still only a recipe.
        reason = "Random variation of the best recipe so far (the model's own drafts were rejected or repeated)."
        return reason, self._mutate(history, tried, embeddings)

    def _mutate(self, history: list[dict[str, Any]], tried: set[str], embeddings: bool) -> dict[str, Any]:
        def score(item: dict[str, Any]) -> float:
            return max((m.get("accuracy", 0) for k, m in item["scores"].items() if _primary(k)), default=0)

        base = max(history, key=score)["recipe"] if history else {
            "features": [{"type": "word", "weight": 1.0, "idf": True}],
            "classifier": {"type": "centroid"}, "remove_stopwords": False}
        kinds = [f for f in composer.FEATURE_TYPES if embeddings or f != "embedding"]
        for _ in range(200):
            recipe = json.loads(json.dumps(base))
            move = self.rng.choice(["weight", "add", "drop", "classifier", "stop", "idf", "n"])
            feats = recipe["features"]
            if move == "weight":
                f = self.rng.choice(feats)
                f["weight"] = round(min(1.0, max(0.1, f["weight"] + self.rng.choice([-0.3, -0.1, 0.1, 0.3]))), 2)
            elif move == "add" and len(feats) < 3:
                kind = self.rng.choice(kinds)
                block = {"type": kind, "weight": round(self.rng.uniform(0.2, 1.0), 1), "idf": kind != "embedding"}
                if kind == "char":
                    block["n"] = self.rng.randint(2, 5)
                feats.append(block)
            elif move == "drop" and len(feats) > 1:
                feats.pop(self.rng.randrange(len(feats)))
            elif move == "classifier":
                kind = self.rng.choice(composer.CLASSIFIER_TYPES)
                recipe["classifier"] = {"type": kind, **({"k": self.rng.choice([1, 3, 5, 7])} if kind == "knn" else {})}
            elif move == "stop":
                recipe["remove_stopwords"] = not recipe["remove_stopwords"]
            elif move == "idf":
                f = self.rng.choice(feats)
                f["idf"] = not f["idf"]
            elif move == "n":
                chars = [f for f in feats if f["type"] == "char"]
                if chars:
                    chars[0]["n"] = self.rng.randint(2, 5)
            try:
                recipe = composer.validate_recipe(recipe, embeddings_available=embeddings)
            except composer.RecipeError:
                continue
            if composer.recipe_id(recipe) not in tried:
                return recipe
        raise CycleBlocked(f"{PLATEAU}: could not find an untried recipe near the best one.")
