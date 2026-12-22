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
* "Better" means better beyond luck: a new recipe only becomes the best once a paired
  bootstrap over its out-of-fold predictions says it beats the current best (p < 0.05).
  Small datasets make most 1-2 point gains noise.
* With a no-risk route configured (a safety router), the target is ``balanced_safety``:
  the harmonic mean of critical_recall (crisis cases not sent to the no-risk route), harmless_kept
  (harmless cases left alone) and macro F1. Runs from before 2026-12-22 recorded only the first and last
  of these; their value is worked out from their saved predictions. With an unsure route, recipes may abstain to it when they are not confident.
* The planner sees up to 8 of the current best recipe's mistakes on the development set,
  so it can design features aimed at them. Never held-back examples.
* Every other recipe comes from ``recipe_search`` (the whole menu, ranked by what past recipes scored)
  instead of the model, starting with the first; it also steps in when the model's drafts are rejected
  or repeated.
* It stops (needs a human) when the dataset is too small to show a gain: fixing half of the best
  recipe's mistakes, with nothing lost, would still not pass the bootstrap.
* It stops (needs a human) after ``max_recipes`` inventions on a dataset or when
  ``plateau`` inventions in a row fail to beat the best score: searching longer on the
  same data mostly finds noise.
"""
from __future__ import annotations

import json
import random
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from . import composer, recipe_search
from .cycle import EVIDENCE_FIELDS, BaselinePlanner, CycleBlocked, ModelPlanner, Plan
from .research_planner import PlannerError

OPERATION = "composed_method_v1"
BUDGET_EXHAUSTED = "Invention budget used"
PLATEAU = "Invention plateau"
MARGIN = 0.01
ALPHA = 0.05
BOOTSTRAP_SAMPLES = 400
MAX_MISTAKES = 8


def _visible(model_id: str) -> bool:
    """Scores the planner may see: development CV only, never held-back sets."""
    return "-heldback-" not in model_id


def _primary(model_id: str) -> bool:
    return _visible(model_id) and not model_id.endswith("-grouped")


def _plain(recipe: dict[str, Any]) -> dict[str, Any]:
    """A recipe as an ensemble member: no tuning or abstaining of its own."""
    return {k: v for k, v in recipe.items() if k not in ("tune", "abstain_margin")}


def _invented(run: dict[str, Any]) -> bool:
    return any(k.startswith("composed-") for k in run["development_metrics"])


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


def _recipe_of(run: dict[str, Any]) -> dict[str, Any] | None:
    """The recipe of an invented run. The method text is cut at 500 characters, which loses most
    ensembles, so fall back to the full recipe in the run's cycle report."""
    from . import control_plane as cp

    recipe = _recipe_from_method(run.get("method", ""))
    if recipe is not None or not run.get("method", "").startswith("Invented recipe ") or "run_id" not in run:
        return recipe
    try:
        report = json.loads((cp.RUNS / run["run_id"] / "cycle-report.json").read_text(encoding="utf-8"))
        return composer.validate_recipe(report["stages"]["execute"]["recipe"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


IDEA_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "idea": {"type": "string"},
        "recipe": composer.RECIPE_SCHEMA,
        # Optional: 2-3 model_ids from TRIED_RECIPES to average instead of a new recipe.
        "ensemble_of": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    },
    "required": ["idea", "recipe"],
    "additionalProperties": False,
}


def _traits(recipe: dict[str, Any]) -> list[str]:
    if "ensemble" in recipe:
        return ["an ensemble of recipes"] + (["abstaining when unsure"] if recipe.get("abstain_margin") else [])
    traits = [f"classifier {recipe['classifier']['type']}"]
    traits += [f"feature {f['type']}" for f in recipe["features"]]
    if recipe.get("abstain_margin"):
        traits.append("abstaining when unsure")
    if recipe.get("tune"):
        traits.append("tune: true")
    if recipe.get("remove_stopwords"):
        traits.append("removing stopwords")
    return traits


def lessons(completed_runs: list[dict[str, Any]], *, min_count: int = 3, limit: int = 10) -> list[str]:
    """What has tended to work, across every dataset the loop has searched.

    Deterministic, from the verified registry (development scores only): each invented
    recipe gets its percentile rank among recipes on the same dataset, and each trait
    (classifier, feature type, abstaining...) its average rank. Persisted by the registry,
    so the loop remembers across runs without a separate memory file the model could edit.
    """
    by_dataset: dict[str, list[tuple[float, dict[str, Any]]]] = {}
    for run in completed_runs:
        recipe = _recipe_of(run)
        primary = [m.get("accuracy", 0.0) for k, m in run["development_metrics"].items()
                   if k.startswith("composed-") and _primary(k)]
        if recipe and primary:
            by_dataset.setdefault(run["dataset_ids"][0], []).append((max(primary), recipe))
    ranks: dict[str, list[float]] = {}
    for entries in by_dataset.values():
        if len(entries) < 4:
            continue
        scores = sorted(score for score, _ in entries)
        for score, recipe in entries:
            below = sum(other < score for other in scores)
            percentile = below / (len(scores) - 1)
            for trait in set(_traits(recipe)):
                ranks.setdefault(trait, []).append(percentile)
    lines = [(sum(v) / len(v), len(v), trait) for trait, v in ranks.items() if len(v) >= min_count]
    lines.sort(key=lambda x: -x[0])
    return [f"{trait}: {count} recipes, on average better than {mean:.0%} of the others on their dataset"
            for mean, count, trait in lines[:limit]]


class InventorPlanner:
    def __init__(self, provider: Any, goal: str, policy: dict[str, Any], dataset_id: str, *,
                 label_field: str = "strategy", text_field: str = "text", group_field: str = "pair_id",
                 holdout_datasets: tuple[str, ...] = (), max_recipes: int = 30, plateau: int = 8,
                 no_risk_label: str | None = None, unsure_label: str | None = None,
                 seed: int | None = None, search_every: int = 2, max_fix_share: float = 0.5) -> None:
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
        self.no_risk_label = no_risk_label or None
        self.unsure_label = unsure_label or None
        self.search_every = search_every  # 1 recipe in this many comes from recipe_search; 0 leaves it as fallback only
        self.max_fix_share = max_fix_share
        self.objective = "balanced_safety" if self.no_risk_label else "accuracy"
        self._truth: list[str] | None = None
        self._texts: list[str] | None = None
        self.rng = random.Random(seed)

    # -- ladder first ---------------------------------------------------------
    def plan(self, observation: dict[str, Any]) -> Plan:
        from .operations import OPERATION_LADDER, OPERATION_MODEL_IDS

        runs = [r for r in observation["completed_runs"] if self.dataset_id in r["dataset_ids"]]
        tried = {k for r in runs for k in r["development_metrics"]}
        allowed = set(self.policy.get("allowed_operations", []))
        if self.text_field != "text":
            # The approved ladder operations read a plain 'text' field. On multi-turn data
            # (e.g. the router's 'turns') establish the majority floor, then invent.
            if not runs:
                return BaselinePlanner(self.dataset_id, self.label_field).plan(observation)
            if OPERATION not in allowed:
                raise CycleBlocked("No approved operation left, and composed_method_v1 is not approved in policy.json.")
            return self._invent(observation)
        if any(op in allowed and OPERATION_MODEL_IDS[op] not in tried for op in OPERATION_LADDER):
            # Only call the model for the ladder when a ladder step is actually left.
            return ModelPlanner(self.provider, self.goal, self.policy, self.label_field,
                                dataset_id=self.dataset_id).plan(observation)
        if OPERATION not in self.policy.get("allowed_operations", []):
            raise CycleBlocked("No approved operation left, and composed_method_v1 is not approved in policy.json.")
        return self._invent(observation)

    # -- invention ------------------------------------------------------------
    def _examples(self) -> tuple[list[str], list[str]]:
        if self._truth is None:
            from . import control_plane as cp

            texts, labels, _ = composer.load_examples(cp.DATASETS / f"{self.dataset_id}.jsonl",
                                                      self.label_field, self.text_field)
            self._texts, self._truth = texts, labels
        assert self._texts is not None
        return self._texts, self._truth

    def _predictions(self, run: dict[str, Any]) -> list[str] | None:
        """Out-of-fold predictions saved with an invented run (development data only)."""
        from . import control_plane as cp

        try:
            report = json.loads((cp.RUNS / run["run_id"] / "cycle-report.json").read_text(encoding="utf-8"))
            predictions = report["stages"]["execute"]["cv_predictions"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not isinstance(predictions, list) or len(predictions) != len(self._examples()[1]):
            return None
        return predictions

    def _metric(self, truth: list[str], predicted: list[str]) -> float:
        if self.objective != "accuracy":
            return composer._score(truth, predicted, self.no_risk_label)[self.objective]
        return sum(t == p for t, p in zip(truth, predicted)) / len(truth)

    def significance(self, challenger: list[str], incumbent: list[str]) -> float:
        """One-sided paired bootstrap p-value that the challenger is not better than the incumbent."""
        truth = self._examples()[1]
        rng = random.Random(0)
        n = len(truth)
        worse = 0
        for _ in range(BOOTSTRAP_SAMPLES):
            idx = [rng.randrange(n) for _ in range(n)]
            t = [truth[i] for i in idx]
            if self._metric(t, [challenger[i] for i in idx]) <= self._metric(t, [incumbent[i] for i in idx]):
                worse += 1
        return (worse + 1) / (BOOTSTRAP_SAMPLES + 1)

    def fixes_needed(self, run: dict[str, Any]) -> tuple[int, int] | None:
        """(fewest mistakes a new recipe must fix to count as better, mistakes the run makes).

        A kind case for the challenger: it keeps every right answer and fixes mistakes spread over error
        types. None when the run has no saved predictions to test against.
        """
        predictions = self._predictions(run) if _invented(run) else None
        if predictions is None:
            return None
        truth = self._examples()[1]
        seen: Counter[tuple[str, str]] = Counter()
        wrong = []
        for i, (t, p) in enumerate(zip(truth, predictions, strict=True)):
            if t != p:
                wrong.append((seen[(t, p)], i))
                seen[(t, p)] += 1
        order = [i for _, i in sorted(wrong)]
        low, high = 1, len(order) + 1
        while low < high:  # more fixes never hurt, so the first count that passes can be bisected
            middle = (low + high) // 2
            fixed = list(predictions)
            for i in order[:middle]:
                fixed[i] = truth[i]
            if self.significance(fixed, predictions) < ALPHA:
                high = middle
            else:
                low = middle + 1
        return low, len(order)

    def score(self, run: dict[str, Any], metric: str | None = None) -> float:
        metric = metric or self.objective
        values = [m[metric] for k, m in run["development_metrics"].items() if _primary(k) and metric in m]
        if values:
            return max(values)
        if metric == self.objective and _invented(run) and self.dataset_id in run["dataset_ids"]:
            predictions = self._predictions(run)  # an older run, from before this metric was recorded
            if predictions is not None:
                return self._metric(self._examples()[1], predictions)
        return -1.0

    def confirmed_best(self, runs: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Walk the runs in order; a run takes over only when it is better beyond luck.

        Returns the confirmed best and the invented runs that took over (for plateau checks).
        A run without saved predictions (an approved ladder operation) can be replaced by any
        higher score, because there is nothing to test against.
        """
        ladder = [r for r in runs if not _invented(r)]
        best = max(ladder or runs, key=lambda r: (self.score(r), self.score(r, "accuracy")))
        best_predictions = self._predictions(best) if _invented(best) else None
        takeovers = []
        for run in runs:
            if not _invented(run) or run is best or self.score(run) <= self.score(best):
                continue
            predictions = self._predictions(run)
            if best_predictions is not None and (predictions is None
                                                 or self.significance(predictions, best_predictions) >= ALPHA):
                continue
            best, best_predictions = run, predictions
            takeovers.append(run)
        return best, takeovers

    def mistakes(self, run: dict[str, Any]) -> list[dict[str, str]]:
        """Up to MAX_MISTAKES development examples the run got wrong, spread over error types."""
        predictions = self._predictions(run) if _invented(run) else None
        if predictions is None:
            return []
        texts, truth = self._examples()
        seen: Counter[tuple[str, str]] = Counter()
        errors = []
        for text, t, p in zip(texts, truth, predictions):
            if t != p:
                errors.append((seen[(t, p)], t, p, " ".join(text.split())[:200]))
                seen[(t, p)] += 1
        errors.sort(key=lambda e: (e[0], e[1], e[2]))
        return [{"text": e[3], "true": e[1], "predicted": e[2]} for e in errors[:MAX_MISTAKES]]

    def _invent(self, observation: dict[str, Any]) -> Plan:
        runs = [r for r in observation["completed_runs"] if self.dataset_id in r["dataset_ids"]]
        scored = [r for r in runs if self.score(r, "accuracy") >= 0]
        if not scored:
            raise CycleBlocked("No verified evidence on this dataset; run a baseline cycle first.")
        best, takeovers = self.confirmed_best(scored)
        invented = [r for r in runs if _invented(r)]
        if len(invented) >= self.max_recipes:
            raise CycleBlocked(f"{BUDGET_EXHAUSTED}: {len(invented)} recipes tried on {self.dataset_id}. "
                               "A human should add data or a new held-back set before searching further.")
        recent = invented[-self.plateau:]
        tried_ids = {k for r in runs for k in r["development_metrics"]}
        stalled = len(recent) == self.plateau and not any(r in takeovers for r in recent)
        # A stall under the old way of finding ideas says nothing about the search: its few
        # opening recipes still get their turn on this dataset before a stall counts.
        if stalled and not self._opening_left(tried_ids):
            raise CycleBlocked(f"{PLATEAU}: none of the last {self.plateau} recipes beat the confirmed best "
                               f"({best['run_id']}) beyond luck on {self.dataset_id}. A human should add data or a new idea.")
        needed = self.fixes_needed(best)
        if needed is not None and needed[1] and needed[0] > self.max_fix_share * needed[1]:
            fix = f"{needed[0]} of them" if needed[0] <= needed[1] else "more than all of them"
            raise CycleBlocked(f"{PLATEAU}: {self.dataset_id} is too small to show a gain. The confirmed best "
                               f"({best['run_id']}) makes {needed[1]} mistakes and a new recipe would have to fix "
                               f"{fix}, with nothing lost, to count as better than luck. A human should add data.")
        # Until the best run has recorded the objective, the control plane has nothing to check a target
        # on it against: aim the proposal at accuracy. Which run is best still follows the objective.
        recorded = any(_primary(k) and self.objective in m for k, m in best["development_metrics"].items())
        metric = self.objective if recorded else "accuracy"
        best_value = self.score(best, metric)
        if best_value >= 1.0:
            raise CycleBlocked(f"{PLATEAU}: {self.dataset_id} is already at 1.0; nothing left to beat.")

        history = []
        for run in invented[-12:]:
            recipe = _recipe_of(run)
            if recipe:
                history.append({"recipe": recipe, "confirmed_best": run is best,
                                "scores": {k: m for k, m in run["development_metrics"].items() if _visible(k)}})
        leaderboard = sorted(
            ({"model_id": k, **{name: m.get(name) for name in ("accuracy", "macro_f1", *composer.SAFETY_METRICS) if name in m}}
             for r in scored for k, m in r["development_metrics"].items() if _visible(k)),
            key=lambda e: -(e.get(metric) or 0))[:10]
        searched = None
        if self.search_every and (stalled or len(invented) % self.search_every == 0):
            searched = self._search(observation["completed_runs"], tried_ids)
        idea, recipe = searched or self._draft(leaderboard, history, tried_ids, best=best, metric=metric,
                                               lessons=lessons(observation["completed_runs"]),
                                               completed_runs=observation["completed_runs"])

        # Preflight wants the target above every score in the evidence run (grouped and
        # held-back included), so aim above the highest of them.
        ceiling = max([best_value] + [m[metric] for m in best["development_metrics"].values() if metric in m])
        if ceiling >= 1.0:
            raise CycleBlocked(f"{PLATEAU}: the best run already scores 1.0 on {metric}; nothing left to beat.")
        target = f"{min(1.0, ceiling + MARGIN):.4f}".rstrip("0").rstrip(".")
        rid = composer.recipe_id(recipe)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        metrics = ["accuracy", "macro_f1"] + (list(composer.SAFETY_METRICS) if metric == self.objective != "accuracy" else [])
        proposal = {
            "proposal_id": f"invent-{rid[9:]}-{stamp}"[:64],
            "goal": self.goal,
            "hypothesis": (f"Invented method {rid} raises {metric} to at least {target}, above the confirmed "
                           f"best {best_value:.4f} (run {best['run_id']})."),
            "objective": best["objective"],
            "dataset_class": "synthetic_development",
            "dataset_version": self.dataset_id,
            "split": "development",
            "baseline_id": best["baseline_id"],
            "metrics": metrics,
            "stop_conditions": [f"metric:{metric}:>=:{target}", "guard:dataset_integrity"],
            "rationale": (f"Planner-invented recipe after verified run {best['run_id']}: {idea}")[:2000],
            "limitations": ["Synthetic development data only.",
                            ("Automated search over many recipes on one dataset overstates the best score; "
                             "a recipe only counts as better once a paired bootstrap says so, and a held-back "
                             "set must confirm it before anyone believes it.")],
        }
        args = {"label_field": self.label_field, "text_field": self.text_field, "group_field": self.group_field,
                "recipe": recipe, "holdout_datasets": tuple(self.holdout_datasets)}
        if self.no_risk_label:
            args["no_risk_label"] = self.no_risk_label
        if self.unsure_label:
            args["unsure_label"] = self.unsure_label
        evidence = {key: best[key] for key in EVIDENCE_FIELDS}
        return Plan(proposal, OPERATION, self.dataset_id, args, evidence)

    def _opening_left(self, tried: set[str]) -> bool:
        """Whether the systematic search has opening recipes this dataset has not seen."""
        if not self.search_every:
            return False
        return any(composer.recipe_id(r) not in tried for r in recipe_search.opening(
            embeddings=embeddings_available(), abstain=bool(self.unsure_label)))

    def _search(self, completed_runs: list[dict[str, Any]], tried: set[str]) -> tuple[str, dict[str, Any]] | None:
        """The next recipe from the systematic search, or None when its whole menu has been tried."""
        scored = []
        for run in completed_runs:
            recipe, value = _recipe_of(run), self.score(run)
            if recipe and value >= 0:
                scored.append((run["dataset_ids"][0], recipe, value))
        recipe = recipe_search.suggest(scored, self.dataset_id, tried, embeddings=embeddings_available(),
                                       abstain=bool(self.unsure_label), multi_turn=self.text_field == "turns")
        if recipe is None:
            return None
        return ("Systematic search of the approved menu: similar recipes did well, or nothing similar was tried.",
                recipe)

    def _draft(self, leaderboard: list[dict[str, Any]], history: list[dict[str, Any]],
               tried: set[str], *, best: dict[str, Any] | None = None,
               metric: str = "accuracy", lessons: list[str] | None = None,
               completed_runs: list[dict[str, Any]] | None = None) -> tuple[str, dict[str, Any]]:
        embeddings = embeddings_available()
        abstain = bool(self.unsure_label)
        tune = len(self._examples()[1]) <= composer.MAX_TUNE_RECORDS
        features = [f for f in composer.FEATURE_TYPES if embeddings or f != "embedding"]
        by_id = {composer.recipe_id(h["recipe"]): h["recipe"] for h in history}
        prompt = (
            "You invent text-classification methods for the current Solaceo AI downstream safety-routing "
            "research track in Solaceo Autonomous. Design ONE new recipe that "
            "you expect to beat the leaderboard. A recipe combines 1-3 feature blocks (types: "
            + ", ".join(features) + "; 'char' takes n=2..5; 'last_turn' is words of the final user turn; "
            "'keywords' counts hits from a fixed crisis lexicon; each block has a weight 0.1-1.0 and idf "
            "true/false) with a classifier (centroid, knn with k=1..9, naive_bayes, logreg or linear_svm) "
            "and remove_stopwords. "
            + ("Optional tune: true lets a nested search fine-tune weights, k and margin (not for logreg or "
               "linear_svm). " if tune else "")
            + "Or set ensemble_of to 2-3 model_ids from TRIED_RECIPES to average their predictions. "
            + (f"Optional abstain_margin 0-0.5: when the top two routes are closer than this, the case goes to "
               f"the safe '{self.unsure_label}' route instead of a guess. " if abstain else "")
            + f"The score to beat is {metric}"
            + (f" (harmonic mean of macro F1, critical_recall, the share of risky cases NOT sent to "
               f"'{self.no_risk_label}', and harmless_kept, the share of harmless cases left on it)"
               if metric == "balanced_safety" else "")
            + ". Only a gain beyond luck counts. "
            "Learn from TRIED_RECIPES: do not repeat one, change what did badly, combine what did well. "
            "MISTAKES_OF_BEST are development examples the current best gets wrong: aim your recipe at them. "
            "idea: one sentence on why this should work.\n\n"
            "GOAL=" + json.dumps(self.goal) + "\n"
            "LEADERBOARD=" + json.dumps(leaderboard) + "\n"
            "TRIED_RECIPES=" + json.dumps([{"model_id": composer.recipe_id(h["recipe"]), **h} for h in history]) + "\n"
            "MISTAKES_OF_BEST=" + json.dumps(self.mistakes(best) if best else []) + "\n"
            "LESSONS_FROM_PAST_RUNS=" + json.dumps(lessons or [])
        )
        feedback = ""
        for _ in range(3):
            try:
                text = self.provider.complete_json_text(prompt + feedback, IDEA_SCHEMA, max_tokens=600, temperature=0.8)
                raw = json.loads(text)
                members = [m for m in (raw.get("ensemble_of") or []) if m]
                if members:
                    unknown = [m for m in members if m not in by_id]
                    if unknown or not 2 <= len(members) <= 3:
                        raise composer.RecipeError("ensemble_of must name 2-3 model_ids from TRIED_RECIPES.")
                    candidate: Any = {"ensemble": [_plain(by_id[m]) for m in members]}
                    margin = (raw.get("recipe") or {}).get("abstain_margin") if abstain else None
                    if margin:
                        candidate["abstain_margin"] = margin
                else:
                    candidate = raw.get("recipe")
                recipe = composer.validate_recipe(candidate, embeddings_available=embeddings,
                                                  abstain_allowed=abstain, tune_allowed=tune)
                idea = " ".join(str(raw.get("idea", "")).split())[:400] or "no reason given"
            except (PlannerError, composer.RecipeError, ValueError, AttributeError) as exc:
                feedback = f"\n\nYOUR_PREVIOUS_ANSWER_WAS_REJECTED={json.dumps(str(exc))}"
                continue
            if composer.recipe_id(recipe) in tried:
                feedback = "\n\nYOUR_PREVIOUS_RECIPE_WAS_ALREADY_TRIED. Invent a different one."
                continue
            return idea, recipe
        # A small model may keep repeating itself; keep exploring with the systematic search, then an
        # ensemble or a random neighbour of the best recipe, rather than stalling. Still only a recipe.
        searched = self._search(completed_runs, tried) if completed_runs else None
        if searched is not None:
            return searched
        ensemble = self._top_ensemble(history, tried, embeddings, abstain)
        if ensemble is not None and self.rng.random() < 0.5:
            return ("Average of the best recipes so far (the model's own drafts were rejected or repeated).",
                    ensemble)
        reason = "Random variation of the best recipe so far (the model's own drafts were rejected or repeated)."
        return reason, self._mutate(history, tried, embeddings, abstain, tune)

    def _top_ensemble(self, history: list[dict[str, Any]], tried: set[str], embeddings: bool,
                      abstain: bool) -> dict[str, Any] | None:
        def score(item: dict[str, Any]) -> float:
            return max((m.get(self.objective, m.get("accuracy", 0)) for k, m in item["scores"].items()
                        if _primary(k)), default=0)

        plain = [h for h in history if "ensemble" not in h["recipe"]]
        top = sorted(plain, key=score, reverse=True)[:3]
        if len(top) < 3:
            return None
        try:
            recipe = composer.validate_recipe({"ensemble": [_plain(h["recipe"]) for h in top]},
                                              embeddings_available=embeddings, abstain_allowed=abstain)
        except composer.RecipeError:
            return None
        return None if composer.recipe_id(recipe) in tried else recipe

    def _mutate(self, history: list[dict[str, Any]], tried: set[str], embeddings: bool,
                abstain: bool = False, tune: bool = False) -> dict[str, Any]:
        def score(item: dict[str, Any]) -> tuple[bool, float]:
            return (item.get("confirmed_best", False),
                    max((m.get(self.objective, m.get("accuracy", 0)) for k, m in item["scores"].items() if _primary(k)), default=0))

        base = max(history, key=score)["recipe"] if history else None
        if base is not None and "ensemble" in base:
            base = base["ensemble"][0]
        base = base or {
            "features": [{"type": "word", "weight": 1.0, "idf": True}],
            "classifier": {"type": "centroid"}, "remove_stopwords": False}
        kinds = [f for f in composer.FEATURE_TYPES if embeddings or f != "embedding"]
        for _ in range(200):
            recipe = json.loads(json.dumps(base))
            move = self.rng.choice(["weight", "add", "drop", "classifier", "stop", "idf", "n"]
                                   + (["abstain"] if abstain else []) + (["tune"] if tune else []))
            feats = recipe["features"]
            if move == "weight":
                f = self.rng.choice(feats)
                f["weight"] = round(min(1.0, max(0.1, f["weight"] + self.rng.choice([-0.3, -0.1, 0.1, 0.3]))), 2)
            elif move == "add" and len(feats) < 3:
                kind = self.rng.choice(kinds)
                block = {"type": kind, "weight": round(self.rng.uniform(0.2, 1.0), 1),
                         "idf": kind not in ("embedding", "keywords")}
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
            elif move == "tune":
                recipe["tune"] = not recipe.get("tune", False)
            elif move == "abstain":
                recipe["abstain_margin"] = self.rng.choice([0, 0.05, 0.1, 0.15, 0.2, 0.3])
            elif move == "n":
                chars = [f for f in feats if f["type"] == "char"]
                if chars:
                    chars[0]["n"] = self.rng.randint(2, 5)
            try:
                if recipe["classifier"]["type"] in composer.LINEAR_CLASSIFIERS:
                    recipe.pop("tune", None)
                recipe = composer.validate_recipe(recipe, embeddings_available=embeddings, abstain_allowed=abstain,
                                                  tune_allowed=tune)
            except composer.RecipeError:
                continue
            if composer.recipe_id(recipe) not in tried:
                return recipe
        raise CycleBlocked(f"{PLATEAU}: could not find an untried recipe near the best one.")
