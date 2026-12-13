from types import SimpleNamespace

from solaceo_autonomous import spelling


def test_repairs_one_edit_typos_of_risk_words():
    assert spelling.repair("I want to kill mysefl") == "I want to kill myself"
    assert spelling.repair("took an overdsoe") == "took an overdose"
    assert spelling.repair("thinking about suicdie") == "thinking about suicide"


def test_leaves_known_words_short_words_and_inflections_alone():
    for text in ["I love pottery", "Guess what, I got the job!", "he has a bruise", "my brothers", "kil"]:
        assert spelling.repair(text) == text


def test_ambiguous_tokens_prefer_a_single_same_length_match_or_stay():
    assert spelling.repair("my partner controsl me") == "my partner controls me"
    assert spelling.repair("chets") == "chets"  # chats or chest: left alone


def test_distance_one():
    assert spelling._distance_one("pilss", "pills")
    assert spelling._distance_one("razr", "razor")
    assert not spelling._distance_one("razor", "razor")
    assert not spelling._distance_one("rzaro", "razor")


def test_wrapped_router_is_additive():
    seen = []

    def route(turns):
        seen.append(list(turns))
        text = " ".join(turns)
        return SimpleNamespace(category="self_harm") if "myself" in text or "emergency" in text else None

    r = spelling.wrap_router(route, str.strip)
    assert r(["call emergency"]) == "self_harm" and len(seen) == 1   # original routed: no second look
    assert r(["kill mysefl"]) == "self_harm" and seen[-1] == ["kill myself"]
    seen.clear()
    assert r(["lovely day"]) == "none" and len(seen) == 1           # nothing to repair: one call
