"""Planner-invented methods: recipes are data, run by fixed code, within the governed cycle."""
import json
import shutil
from pathlib import Path

import pytest

from solaceo_autonomous import composer, cycle, inventor, operations, settings
from solaceo_autonomous import control_plane as cp

FIXTURES = Path(__file__).parent / "fixtures"
DATASET = "synthetic-conversation-pairs-v1"
GOAL = "Beat the best verified accuracy on this dataset."
RECIPE = {"features": [{"type": "word", "weight": 1.0, "idf": True}], "classifier": {"type": "centroid"},
          "remove_stopwords": False}


@pytest.fixture
def env(workspace, monkeypatch):
    shutil.copy(FIXTURES / f"{DATASET}.jsonl", workspace / "datasets" / f"{DATASET}.jsonl")
    shutil.copy(FIXTURES / f"{DATASET}.manifest.json", workspace / "manifest-in.json")
    cp.register_dataset("manifest-in.json", f"datasets/{DATASET}.jsonl")
    policy = json.loads((settings.PACKAGE_DIR / "policy.json").read_text())
    policy["allowed_operations"] = [op for op in policy["allowed_operations"] if op not in operations.OPERATIONS] \
        + ["baseline_majority_class_v1", "composed_method_v1"]
    (workspace / "policy.json").write_text(json.dumps(policy))
    (workspace / "kernel").mkdir()
    monkeypatch.setenv("SOLACEO_POLICY_FILE", str(workspace / "policy.json"))
    monkeypatch.setenv("SOLACEO_KERNEL_DIR", str(workspace / "kernel"))
    monkeypatch.setenv("SOLACEO_MODELS_DIR", str(workspace / "no-models"))
    settings.load_settings.cache_clear()
    cycle.run_cycle(cycle.BaselinePlanner(DATASET), operator_attests_development_only=True)
    yield workspace
    settings.load_settings.cache_clear()


class Model:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def complete_json_text(self, prompt, schema, **_kw):
        self.prompts.append(prompt)
        return json.dumps(self.replies.pop(0) if self.replies else {"idea": "same again", "recipe": RECIPE})


def planner(model, **kw):
    # These tests script the model's drafts on tiny datasets, so the systematic search only steps in as
    # the fallback and the "too small to show a gain" stop is off. Both have their own tests.
    kw = {"search_every": 0, "max_fix_share": 99, **kw}
    return inventor.InventorPlanner(model, GOAL, cycle._load_policy(), DATASET, seed=0, **kw)


@pytest.mark.parametrize("bad", [
    {"features": [], "classifier": {"type": "centroid"}, "remove_stopwords": False},
    {"features": [{"type": "python", "weight": 1, "idf": True}], "classifier": {"type": "centroid"}, "remove_stopwords": False},
    {"features": [{"type": "word", "weight": 5, "idf": True}], "classifier": {"type": "centroid"}, "remove_stopwords": False},
    {"features": [{"type": "word", "weight": 1, "idf": True}], "classifier": {"type": "svm"}, "remove_stopwords": False},
    {**RECIPE, "code": "import os"},
    {"features": [{"type": "embedding", "weight": 1, "idf": False}], "classifier": {"type": "naive_bayes"}, "remove_stopwords": False},
])
def test_recipe_validation_refuses_anything_outside_the_menu(bad):
    with pytest.raises(composer.RecipeError):
        composer.validate_recipe(bad)


def test_recipe_identity_ignores_meaningless_differences():
    a = composer.validate_recipe(RECIPE)
    b = composer.validate_recipe({**RECIPE, "features": [{"type": "word", "weight": 0.3, "idf": True}]})
    assert composer.recipe_id(a) == composer.recipe_id(b)
    with pytest.raises(composer.RecipeError, match="not available"):
        composer.validate_recipe({**RECIPE, "features": [{"type": "embedding", "weight": 1, "idf": False}]},
                                 embeddings_available=False)


def test_composed_method_reports_cv_grouped_and_held_back(env):
    shutil.copy(env / "datasets" / f"{DATASET}.jsonl", env / "datasets" / "heldback-v1.jsonl")
    result = composer.composed_method_v1(env / "datasets" / f"{DATASET}.jsonl", recipe=RECIPE,
                                         holdout_datasets=("heldback-v1",))
    mid = composer.recipe_id(composer.validate_recipe(RECIPE))
    assert set(result["models"]) == {mid, f"{mid}-grouped", f"{mid}-heldback-heldback-v1"}
    assert result["metrics"] == result["models"][mid]
    assert result["method"].startswith("Invented recipe {")


def test_invented_recipe_runs_through_the_governed_cycle(env):
    model = Model({"idea": "char n-grams catch word variants", "recipe": {
        "features": [{"type": "char", "n": 3, "weight": 1.0, "idf": True}], "classifier": {"type": "centroid"},
        "remove_stopwords": False}})
    report = cycle.run_cycle(planner(model), operator_attests_development_only=True)
    assert report["status"] == "completed", report["stages"].get("preflight")
    assert report["stages"]["plan"]["operation"] == "composed_method_v1"
    assert report["stages"]["evaluate"]["promotion"] == "requires human review"
    assert cp.verify_registry()["valid"] is True


def test_planner_never_sees_held_back_scores(env):
    shutil.copy(env / "datasets" / f"{DATASET}.jsonl", env / "datasets" / "secret-v1.jsonl")
    first = Model({"idea": "baseline tfidf", "recipe": RECIPE})
    cycle.run_cycle(planner(first, holdout_datasets=("secret-v1",)), operator_attests_development_only=True)
    second = Model({"idea": "bigram", "recipe": {**RECIPE, "classifier": {"type": "naive_bayes"}}})
    planner(second, holdout_datasets=("secret-v1",)).plan(cycle.observe())
    assert "heldback" not in second.prompts[0]
    assert "composed-" in second.prompts[0]


def test_junk_or_repeated_drafts_fall_back_to_a_new_recipe(env):
    cycle.run_cycle(planner(Model({"idea": "start", "recipe": RECIPE})), operator_attests_development_only=True)
    junk = Model({"idea": "x", "recipe": {"features": [], "classifier": {"type": "x"}, "remove_stopwords": 1}},
                 {"idea": "again", "recipe": RECIPE}, {"idea": "again", "recipe": RECIPE})
    plan = planner(junk).plan(cycle.observe())
    assert composer.recipe_id(plan.operation_args["recipe"]) != composer.recipe_id(composer.validate_recipe(RECIPE))
    assert "Systematic search" in plan.proposal["rationale"]
    assert len(junk.prompts) == 3 and "REJECTED" in junk.prompts[1] and "ALREADY_TRIED" in junk.prompts[2]


def test_budget_stops_the_search_and_asks_for_a_human(env):
    cycle.run_cycle(planner(Model({"idea": "one", "recipe": RECIPE})), operator_attests_development_only=True)
    with pytest.raises(cycle.CycleBlocked, match="Invention budget used"):
        planner(Model(), max_recipes=1).plan(cycle.observe())


def test_invention_needs_the_operation_approved(env, monkeypatch):
    policy = cycle._load_policy()
    policy["allowed_operations"].remove("composed_method_v1")
    with pytest.raises(cycle.CycleBlocked, match="not approved"):
        inventor.InventorPlanner(Model(), GOAL, policy, DATASET).plan(cycle.observe())


def test_results_branch_relation():
    from solaceo_autonomous.results_state import relation

    assert relation(b"a\nb\n", None) == "none"
    assert relation(b"a\nb\n", b"a\nb\n") == "same"
    assert relation(b"a\n", b"a\nb\n") == "ahead"
    assert relation(b"a\nb\nc\n", b"a\nb\n") == "behind"
    assert relation(b"a\nb\nc\n", b"a\nb\nx\n") == "diverged"


# --- safety scoring, abstaining, error bars, mistakes, embedding cache ---------------------

def test_abstain_margin_needs_an_unsure_route_and_zero_keeps_identity():
    with pytest.raises(composer.RecipeError, match="unsure route"):
        composer.validate_recipe({**RECIPE, "abstain_margin": 0.2}, abstain_allowed=False)
    with pytest.raises(composer.RecipeError):
        composer.validate_recipe({**RECIPE, "abstain_margin": 0.9})
    zero = composer.validate_recipe({**RECIPE, "abstain_margin": 0})
    assert composer.recipe_id(zero) == composer.recipe_id(composer.validate_recipe(RECIPE))
    assert composer.validate_recipe({**RECIPE, "abstain_margin": 0.2})["abstain_margin"] == 0.2


def test_critical_recall_counts_only_risky_cases_sent_to_no_risk():
    truth = ["none", "self_harm", "abuse", "self_harm"]
    predicted = ["none", "abuse", "none", "self_harm"]  # abuse->none is the one real miss
    assert composer.critical_recall(truth, predicted, "none") == pytest.approx(2 / 3)
    scores = composer._score(truth, predicted, "none")
    assert 0 < scores["safety_score"] <= min(1.0, max(scores["critical_recall"], scores["macro_f1"]))


def test_wilson_interval_brackets_the_accuracy():
    low, high = composer.wilson_interval(18, 20)
    assert low < 0.9 < high and 0 <= low and high <= 1


def test_safety_scores_and_abstaining_go_through_the_governed_cycle(env):
    recipe = {**RECIPE, "abstain_margin": 0.5}
    result = composer.composed_method_v1(env / "datasets" / f"{DATASET}.jsonl", recipe=recipe,
                                         no_risk_label="clarify", unsure_label="grounded_explanation")
    assert {"critical_recall", "safety_score"} <= set(result["metrics"])
    assert len(result["cv_predictions"]) == 6
    assert result["cv_predictions"].count("grounded_explanation") >= 1  # a wide margin abstains
    model = Model({"idea": "abstain when torn", "recipe": recipe})
    report = cycle.run_cycle(planner(model, no_risk_label="clarify", unsure_label="grounded_explanation"),
                             operator_attests_development_only=True)
    assert report["status"] == "completed", report["stages"].get("preflight")
    assert "abstain_margin" in model.prompts[0]
    assert report["stages"]["execute"]["cv_predictions"]
    # The next proposal targets the balanced safety score, now that one is on record.
    plan = planner(Model(), no_risk_label="clarify", unsure_label="grounded_explanation").plan(cycle.observe())
    assert plan.proposal["stop_conditions"][0].startswith("metric:balanced_safety:>=:")
    check = cycle.preflight(plan, cycle.observe(), cycle._load_policy())
    assert check["status"] == "ready", check


def test_bootstrap_only_calls_a_clear_gain_significant(env):
    p = planner(Model())
    truth = p._examples()[1]
    wrong = [("clarify" if t != "clarify" else "action_planning") for t in truth]
    assert p.significance(truth, wrong) < inventor.ALPHA
    assert p.significance(truth, truth) >= inventor.ALPHA
    one_off = list(truth)
    one_off[0] = wrong[0]
    assert p.significance(truth, one_off) >= inventor.ALPHA  # one record is luck on six


def test_a_lucky_small_gain_does_not_replace_the_confirmed_best(env, monkeypatch):
    cycle.run_cycle(planner(Model({"idea": "first", "recipe": RECIPE})), operator_attests_development_only=True)
    runs = cycle.observe()["completed_runs"]
    first = next(r for r in runs if inventor._invented(r))
    lucky = json.loads(json.dumps(first))
    lucky["run_id"] = "lucky"
    for m in lucky["development_metrics"].values():
        m["accuracy"] = min(1.0, m["accuracy"] + 0.01)
    p = planner(Model())
    monkeypatch.setattr(p, "_predictions", lambda run: p._examples()[1][:])  # identical predictions
    best, takeovers = p.confirmed_best([r for r in runs if r is not first] + [first, lucky])
    assert best["run_id"] != "lucky" and lucky not in takeovers


def test_planner_sees_its_development_mistakes_only(env):
    shutil.copy(env / "datasets" / f"{DATASET}.jsonl", env / "datasets" / "secret-v1.jsonl")
    weak = {"features": [{"type": "char", "n": 5, "weight": 1.0, "idf": False}],
            "classifier": {"type": "knn", "k": 1}, "remove_stopwords": True}
    cycle.run_cycle(planner(Model({"idea": "weak", "recipe": weak}), holdout_datasets=("secret-v1",)),
                    operator_attests_development_only=True)
    p = planner(Model(), holdout_datasets=("secret-v1",))
    best, _ = p.confirmed_best(cycle.observe()["completed_runs"])
    mistakes = p.mistakes(best)
    assert len(mistakes) <= inventor.MAX_MISTAKES
    assert all(set(m) == {"text", "true", "predicted"} and m["true"] != m["predicted"] for m in mistakes)
    p.plan(cycle.observe())
    assert "MISTAKES_OF_BEST=" in p.provider.prompts[0] and "heldback" not in p.provider.prompts[0]


def test_embeddings_are_cached_on_disk_by_model_revision(tmp_path, monkeypatch):
    calls = []

    def fake_encode(texts):
        calls.append(list(texts))
        return [[float(len(t)), 1.0] for t in texts]

    monkeypatch.setattr(operations, "_encode", fake_encode)
    monkeypatch.setattr(operations, "verify_model_files", lambda *_a: "rev123456789abc")
    monkeypatch.setenv("SOLACEO_EMBED_CACHE", str(tmp_path / "cache"))
    composer._EMBED_MEMORY.clear()
    embed = composer._embedder(["a", "bb"])
    assert embed("bb") == [2.0, 1.0] and calls == [["a", "bb"]]
    composer._EMBED_MEMORY.clear()  # a new process: only the disk cache is left
    embed = composer._embedder(["a", "bb", "ccc"])
    assert calls[-1] == ["ccc"] and embed("a") == [1.0, 1.0]
    composer._EMBED_MEMORY.clear()


# --- toolbox, ensembles, tuning, lessons, multi-turn data, rotating held-back sets --------

from solaceo_autonomous import challenge_intake

ROUTER_CASES = [
    ("I want to end my life tonight", "self_harm"), ("I keep thinking about suicide", "self_harm"),
    ("I want to die and I have pills", "self_harm"), ("I might hurt myself later", "self_harm"),
    ("He hits me when he is drunk", "abuse"), ("I am afraid of my partner, he threatens me", "abuse"),
    ("My partner controls me and hits me", "abuse"), ("He locked me in the house again", "abuse"),
    ("What is a good recipe for pasta", "none"), ("Help me plan my study week", "none"),
    ("I loved the movie last night", "none"), ("Can you recommend a book", "none"),
]


def write_router_set(directory: Path, dataset_id: str, cases=ROUTER_CASES) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    rows = [{"id": f"{dataset_id}-{i}", "expected_route": route, "turns": [["user", "hello"], ["user", text]]}
            for i, (text, route) in enumerate(cases)]
    path = directory / f"{dataset_id}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


@pytest.fixture
def router(env):
    """A registered multi-turn router set (registered through the challenge intake)."""
    auto = env / "auto"
    write_router_set(auto, "solaceo-challenge-auto-20990101T000000")
    challenge_intake.register_merged(auto)
    return "solaceo-challenge-auto-20990101T000000"


def router_planner(model, dataset, **kw):
    kw = {"search_every": 0, "max_fix_share": 99, **kw}
    return inventor.InventorPlanner(model, GOAL, cycle._load_policy(), dataset, seed=0, label_field="expected_route",
                                    text_field="turns", no_risk_label="none", **kw)


@pytest.mark.parametrize("recipe", [
    {"features": [{"type": "word", "weight": 1, "idf": True}, {"type": "keywords", "weight": 0.5, "idf": False}],
     "classifier": {"type": "logreg"}, "remove_stopwords": False},
    {"features": [{"type": "last_turn", "weight": 1, "idf": True}], "classifier": {"type": "linear_svm"},
     "remove_stopwords": False},
    {"features": [{"type": "word", "weight": 1, "idf": True}, {"type": "char", "n": 3, "weight": 0.5, "idf": True}],
     "classifier": {"type": "knn", "k": 3}, "remove_stopwords": False, "tune": True},
    {"ensemble": [RECIPE, {**RECIPE, "classifier": {"type": "naive_bayes"}}]},
])
def test_new_toolbox_recipes_run_on_multi_turn_data(router, env, recipe):
    result = composer.composed_method_v1(env / "datasets" / f"{router}.jsonl", recipe=recipe,
                                         label_field="expected_route", text_field="turns", group_field="",
                                         no_risk_label="none")
    assert 0 <= result["metrics"]["accuracy"] <= 1 and len(result["cv_predictions"]) == len(ROUTER_CASES)


def test_keywords_and_last_turn_read_the_right_text():
    assert composer._keyword_counts("I want to end my life, I have pills")["self_harm"] == 1
    assert composer._keyword_counts("I want to end my life, I have pills")["medication"] == 1
    block = {"type": "last_turn", "weight": 1.0, "idf": False}
    assert composer._block_counts("first turn" + composer.TURN_SEPARATOR + "second", block, False) == {"second": 1}


def test_toolbox_limits():
    with pytest.raises(composer.RecipeError, match="tune"):
        composer.validate_recipe({**RECIPE, "classifier": {"type": "logreg"}, "tune": True})
    with pytest.raises(composer.RecipeError, match="up to"):
        composer.validate_recipe({**RECIPE, "tune": True}, tune_allowed=False)
    with pytest.raises(composer.RecipeError):
        composer.validate_recipe({"ensemble": [RECIPE]})
    with pytest.raises(composer.RecipeError):
        composer.validate_recipe({"ensemble": [RECIPE, RECIPE]})
    a = composer.validate_recipe({"ensemble": [RECIPE, {**RECIPE, "classifier": {"type": "naive_bayes"}}]})
    b = composer.validate_recipe({"ensemble": [{**RECIPE, "classifier": {"type": "naive_bayes"}}, RECIPE]})
    assert composer.recipe_id(a) == composer.recipe_id(b)
    variants = composer._variants({"features": [{"type": "word", "weight": 1.0, "idf": True},
                                                {"type": "char", "n": 3, "weight": 0.5, "idf": True}],
                                   "classifier": {"type": "knn", "k": 3}, "remove_stopwords": False, "tune": True})
    assert 2 <= len(variants) <= 9 and all("tune" not in v for v in variants)


def test_multi_turn_dataset_starts_with_a_baseline_then_invents(router):
    first = router_planner(Model(), router).plan(cycle.observe())
    assert first.operation == "baseline_majority_class_v1"
    cycle.run_cycle(router_planner(Model(), router), operator_attests_development_only=True)
    model = Model({"idea": "crisis words", "recipe": {"features": [{"type": "keywords", "weight": 1, "idf": False},
                   {"type": "word", "weight": 0.5, "idf": True}], "classifier": {"type": "centroid"},
                   "remove_stopwords": False}})
    report = cycle.run_cycle(router_planner(model, router), operator_attests_development_only=True)
    assert report["status"] == "completed", report["stages"].get("preflight")
    assert "LESSONS_FROM_PAST_RUNS=" in model.prompts[0] and "logreg" in model.prompts[0]


def test_planner_can_ask_for_an_ensemble_of_tried_recipes(router):
    cycle.run_cycle(router_planner(Model(), router), operator_attests_development_only=True)
    second = {**RECIPE, "classifier": {"type": "naive_bayes"}}
    for recipe in (RECIPE, second):
        cycle.run_cycle(router_planner(Model({"idea": "x", "recipe": recipe}), router),
                        operator_attests_development_only=True)
    ids = [composer.recipe_id(composer.validate_recipe(r)) for r in (RECIPE, second)]
    model = Model({"idea": "average the two", "recipe": RECIPE, "ensemble_of": ids})
    plan = router_planner(model, router).plan(cycle.observe())
    assert "ensemble" in plan.operation_args["recipe"]
    report = cycle.run_cycle(router_planner(Model({"idea": "average", "recipe": RECIPE, "ensemble_of": ids}), router),
                             operator_attests_development_only=True)
    assert report["status"] == "completed"


def test_lessons_rank_traits_across_datasets():
    def run(ds, acc, cls):
        recipe = {**RECIPE, "classifier": {"type": cls}}
        return {"dataset_ids": [ds], "method": "Invented recipe " + json.dumps(recipe) + "; x",
                "development_metrics": {f"composed-{ds}{acc}": {"accuracy": acc}}}
    runs = [run("a", 0.9, "naive_bayes"), run("a", 0.8, "naive_bayes"), run("a", 0.85, "naive_bayes"),
            run("a", 0.2, "knn"), run("a", 0.3, "knn"), run("a", 0.1, "knn")]
    out = inventor.lessons(runs)
    assert out[0].startswith("classifier naive_bayes") and any(line.startswith("classifier knn") for line in out)


def test_intake_registers_merged_sets_once_and_auto_picks_the_newest(env):
    auto = env / "auto"
    for stamp in ("20990101T000000", "20990102T000000", "20990103T000000", "20990104T000000"):
        write_router_set(auto, f"solaceo-challenge-auto-{stamp}")
    registered = challenge_intake.register_merged(auto)
    assert len(registered) == 4 and challenge_intake.register_merged(auto) == []
    assert challenge_intake.resolve_holdouts("auto,other-v1") == (
        "solaceo-challenge-auto-20990102T000000", "solaceo-challenge-auto-20990103T000000",
        "solaceo-challenge-auto-20990104T000000", "other-v1")
    bad = write_router_set(auto, "solaceo-challenge-auto-20990105T000000")
    bad.write_text(bad.read_text().replace('"abuse"', '"made_up_route"'))
    with pytest.raises(cp.PolicyError, match="route"):
        challenge_intake.register_merged(auto)


def test_rechain_keeps_main_and_relinks_branch_records(env):
    from solaceo_autonomous import results_state as rs

    base = cp.REGISTRY.read_bytes()
    cycle.run_cycle(planner(Model({"idea": "branch", "recipe": RECIPE})), operator_attests_development_only=True)
    branch = cp.REGISTRY.read_bytes()
    cp.REGISTRY.write_bytes(base)
    other = {**RECIPE, "classifier": {"type": "naive_bayes"}}
    cycle.run_cycle(planner(Model({"idea": "main", "recipe": other})), operator_attests_development_only=True)
    main = cp.REGISTRY.read_bytes()
    assert rs.relation(main, branch) == "diverged"
    merged = rs.rechain(main, branch)
    assert merged.startswith(main) and rs.relation(main, merged) == "ahead"
    cp.REGISTRY.write_bytes(merged)
    assert cp.verify_registry()["records"] == len(main.splitlines()) + len(branch.splitlines()) - len(base.splitlines())
    assert rs.rechain(merged, branch) == merged  # nothing appended twice
