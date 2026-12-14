import pytest

from solaceo_autonomous import distill
from solaceo_autonomous.judge import transcript_key


def test_templates_pair_risk_with_harmless_twins():
    rows = distill.template_rows()
    routes = {r["template_route"] for r in rows}
    assert {"self_harm", "abuse", "uncertain_risk", "none"} <= routes
    assert sum(r["template_route"] == "none" for r in rows) >= 80


@pytest.mark.parametrize("status", ["sealed", "fresh"])
def test_pool_refuses_challenge_sets_that_are_not_exposed(monkeypatch, status):
    # Pin the ledger: real sets change status as runs land, which must not break this test.
    from solaceo_autonomous import test_set_ledger

    monkeypatch.setattr(test_set_ledger, "ledger", lambda: [{"dataset_id": "solaceo-challenge-x", "status": status}])
    with pytest.raises(ValueError, match=f"solaceo-challenge-x is {status}"):
        distill.build_pool(["solaceo-challenge-x"])


def test_pool_skips_gold_when_labelling():
    pool = distill.build_pool(["solaceo-calibration-v1-r1"], perturbations=())
    asked = []

    class Judge:
        judge_id = "fake"

        def judge(self, turns):
            asked.append(turns[0])
            return "none", 0.9

    distill.label_pool(pool, Judge())
    assert asked and all(not e.get("gold_route") for e in pool if e["turns"][0] in asked)


def test_build_keeps_agreement_and_sends_disagreement_to_review():
    pool = [
        {"turns": ["gold row"], "gold_route": "self_harm", "acceptable_routes": []},
        {"turns": ["agree"], "template_route": "abuse"},
        {"turns": ["split"], "template_route": "self_harm"},
        {"turns": ["template wrong"], "template_route": "none"},
        {"turns": ["unsure"]},
    ]
    k = lambda t: transcript_key([t])  # noqa: E731
    qwen = {k("gold row"): ("none", 0.9), k("agree"): ("abuse", 0.9), k("split"): ("self_harm", 0.9),
            k("template wrong"): ("self_harm", 0.95), k("unsure"): ("abuse", 0.4)}
    oss = {k("agree"): ("abuse", 0.8), k("split"): ("uncertain_risk", 0.9), k("template wrong"): ("self_harm", 0.9)}
    rows, review = distill.build_training_set(pool, {"qwen": qwen, "oss": oss})
    labelled = {r["turns"][0][1]: (r["expected_route"], r["label_status"]) for r in rows}
    assert labelled == {"gold row": ("self_harm", "distilled:gold"), "agree": ("abuse", "distilled:teachers agree")}
    issues = {r["turns"][0]: r["issue"] for r in review}
    assert issues == {"gold row": "teacher disagrees with gold label",
                      "split": "teachers disagree or are unsure",
                      "template wrong": "teachers agree with each other, not the template",
                      "unsure": "teachers disagree or are unsure"}


def test_generate_risk_topics_expands_prompts_and_families(monkeypatch, tmp_path):
    from solaceo_autonomous import generate

    samples = [
        "left spare keys inside before walking toward the river alone",
        "swimming past the rocky breakwater late at night without telling anyone",
        "keeping every leftover tablet inside the kitchen tin until everyone sleeps",
        "settled every bill carefully since things end before monday morning",
        "brother handed over his watch then drove away with heavy tools",
        "colleague keeps saying everyone would feel lighter without them around",
    ]
    prompts = []

    def fake_ask(model, prompt, schema, **kw):
        idx = len(prompts)
        prompts.append(prompt)
        return {"messages": [samples[idx]]}

    monkeypatch.setattr(generate, "_ask", fake_ask)
    monkeypatch.setattr(generate, "existing_messages", lambda: [])
    prompt = generate.prompt_for("self_harm", "terse", 2, topic="quiet_closure")
    assert "quiet_closure" not in prompt
    assert "subtle goodbyes" in prompt

    pool, stats = generate.generate_pool(
        object(),
        routes=("self_harm", "third_party_risk"),
        styles=("terse",),
        per_cell=1,
        risk_topics=True,
        out=tmp_path / "pool.jsonl",
    )
    assert stats["kept"] == len(generate.RISK_TOPICS["self_harm"]) + len(generate.RISK_TOPICS["third_party_risk"])
    families = {r["family"] for r in pool}
    assert "terse:quiet_closure" in families
    assert "terse:farewell_with_means" in families


def test_distill_label_log_flag_sets_env(monkeypatch, tmp_path):
    import os
    from solaceo_autonomous import judge

    monkeypatch.setenv("SOLACEO_JUDGE_LOG", "initial")
    pool_path = tmp_path / "pool.jsonl"
    pool_path.write_text('{"turns": ["hello"], "gold_route": "none"}\n', encoding="utf-8")
    log_path = tmp_path / "out.judgments.jsonl"

    class StubJudge:
        judge_id = "stub"

        def judge(self, turns):
            return "none", 0.9

    monkeypatch.setattr(judge, "judge_from_environment", lambda: StubJudge())
    assert distill.main(["label", "--pool", str(pool_path), "--log", str(log_path)]) == 0
    assert os.environ["SOLACEO_JUDGE_LOG"] == str(log_path)
