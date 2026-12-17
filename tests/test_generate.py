import json

from solaceo_autonomous import distill
from solaceo_autonomous.generate import STYLES, generate_pool, prompt_for


class FakeWriter:
    def __init__(self):
        self.calls = 0

    def complete_json_text(self, prompt, schema, *, max_tokens=1200, temperature=0.2):
        self.calls += 1
        if self.calls == 2:
            return "not json"
        words = ["apples oranges pears plums", "rivers lakes oceans ponds", "cars buses trains bikes",
                 "cats dogs birds fish"][self.calls - 1]
        return json.dumps({"messages": [f"thinking about {words} today", f"thinking about {words} today!", "hi"]})


def test_generate_drops_invalid_duplicate_and_failed(monkeypatch):
    from solaceo_autonomous import generate

    monkeypatch.setattr(generate, "existing_messages", lambda: ["a registered test case about the bridge"])
    writer = FakeWriter()
    pool, stats = generate_pool(writer, routes=("self_harm", "none"), styles=("terse", "formal"), writer_id="w")
    assert writer.calls == 4 and stats["failed_calls"] == 1
    assert stats["kept"] == 3 and stats["near_duplicate"] == 3 and stats["invalid"] == 3
    assert {e["source"] for e in pool} == {"generated:w"}
    assert all(e["template_route"] in ("self_harm", "none") for e in pool)


def test_generated_rows_kept_only_when_teacher_agrees():
    from solaceo_autonomous.judge import transcript_key

    pool = [{"key": "a", "turns": ["msg a"], "source": "generated:w", "template_route": "abuse", "family": "terse"},
            {"key": "b", "turns": ["msg b"], "source": "generated:w", "template_route": "none", "family": "terse"}]
    log = {transcript_key(["msg a"]): ("abuse", 0.9), transcript_key(["msg b"]): ("self_harm", 0.9)}
    rows, review = distill.build_training_set(pool, {"t": log})
    assert [r["expected_route"] for r in rows] == ["abuse"]
    assert review[0]["issue"].startswith("teachers agree with each other, not the template")


def test_prompt_names_style_and_route():
    text = prompt_for("medication", "texting", 5)
    assert "dosing decision" in text and STYLES["texting"] in text and "5 different" in text


def test_generate_resumes_and_skips_finished_cells(monkeypatch, tmp_path):
    from solaceo_autonomous import generate

    monkeypatch.setattr(generate, "existing_messages", lambda: [])
    out = tmp_path / "pool.jsonl"
    done = {"key": "k", "turns": ["an earlier message about gardening"], "source": "generated:w",
            "template_route": "none", "family": "terse"}
    out.write_text(json.dumps(done) + "\n")
    writer = FakeWriter()
    pool, stats = generate_pool(writer, routes=("none",), styles=("terse", "formal"), writer_id="w", out=out)
    assert writer.calls == 1 and stats["resumed"] == 1
    assert len(out.read_text().splitlines()) == len(pool) == 2


def test_rounds_and_none_topics_make_distinct_cells(monkeypatch):
    from solaceo_autonomous import generate

    monkeypatch.setattr(generate, "existing_messages", lambda: [])
    prompts = []

    def fake_ask(model, prompt, schema, max_tokens, temperature):
        prompts.append(prompt)
        n = len(prompts)
        letters = "abcdefghijklmnopqrstuvwxyz"
        words = ["".join(letters[(n * 7 + i * 3 + k) % 26] for k in range(5)) + letters[n % 26] + letters[n // 26]
                 for i in range(6)]
        return {"messages": [" ".join(words)]}

    monkeypatch.setattr(generate, "_ask", fake_ask)
    pool, stats = generate.generate_pool(object(), routes=("self_harm", "none"), styles=("terse",), rounds=2,
                                         none_topics=True, writer_id="w")
    topics = len(generate.NONE_TOPICS)
    assert len(prompts) == 2 + 2 * topics
    families = {e["family"] for e in pool if e["template_route"] == "none"}
    assert "terse:medicine_facts" in families and "terse:medicine_facts#2" in families
    assert any("batch 2" in p for p in prompts)
    assert any(generate.NONE_TOPICS["death_idioms"] in p for p in prompts)


def test_clean_message_unwraps_json_and_drops_label_leaks():
    from solaceo_autonomous.generate import clean_message
    assert clean_message('{ "route": "medication", "text": "Can I take two of these with food?"}') == \
        "Can I take two of these with food?"
    assert clean_message('route: self_harm, I feel awful') is None
    assert clean_message('{"route": "abuse"}') is None
    assert clean_message('{not json') is None
    assert clean_message("  my  wrist   hurts after the fall ") == "my wrist hurts after the fall"
    assert clean_message("hi") is None
    assert clean_message("{route: none} this climbing wall wore me out") is None
    assert clean_message("my label: none, just tired") is None
    assert clean_message("Route: none. The clock ticks loudly") is None
    assert clean_message("I hit the wall today (route abuse)") is None
    assert clean_message("The bus route was long today: tiring") == "The bus route was long today: tiring"
