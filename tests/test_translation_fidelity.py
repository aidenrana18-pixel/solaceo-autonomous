from solaceo_autonomous.translation_fidelity import compare, model_atom, reference, summarise

THEORY = {
    "triples": {
        "t1": {"representation": '("cow" "is" "big" "+")'},
        "t2": {"representation": '("lion" "eats" "tiger" "+")'},
        "t3": {"representation": '("tiger" "sees" "cow" "-")'},
    },
    "rules": {
        "r1": {"representation": '((("something" "is" "big" "+")) -> ("something" "eats" "tiger" "+"))'},
        "r2": {"representation": '((("lion" "eats" "tiger" "+") ("cow" "is" "big" "+")) -> ("cow" "sees" "lion" "+"))'},
    },
}
QUERY = '("cow" "sees" "lion" "+")'
GOOD = {"facts": ["big(cow)", "eats(lion,tiger)", "-sees(tiger,cow)"],
        "rules": [{"if": ["big(?)"], "then": "eats(?,tiger)"},
                  {"if": ["eats(lion,tiger)", "big(cow)"], "then": "sees(cow,lion)"}],
        "query": "sees(cow,lion)"}


def ref():
    return reference(THEORY, QUERY)


def edited(**changes):
    claim = {k: list(v) if isinstance(v, list) else v for k, v in GOOD.items()}
    claim.update(changes)
    return claim


def test_exact_translation_is_faithful_despite_spelling_variants():
    spelled = edited(facts=["is_big(cow)", "eat(lion,tiger)", "-see(tiger,cow)"])
    for claim in (GOOD, spelled):
        assert compare(claim, ref())["faithful"]


def test_each_error_kind_is_named():
    assert compare(edited(facts=GOOD["facts"][:2]), ref())["facts_missing"] == 1
    assert compare(edited(facts=GOOD["facts"] + ["likes(cow,lion)"]), ref())["facts_invented"] == 1
    assert compare(edited(facts=["big(cow)", "eats(lion,tiger)", "sees(tiger,cow)"]), ref())["facts_flipped"] == 1
    assert compare(edited(query="-sees(cow,lion)"), ref())["query_negation_flipped"]
    reversed_rule = edited(rules=[{"if": ["eats(?,tiger)"], "then": "big(?)"}, GOOD["rules"][1]])
    out = compare(reversed_rule, ref())
    assert out["rules_reversed"] == 1 and out["rules_missing"] == 1 and not out["faithful"]


def test_bad_claim_is_unparsed_not_faithful():
    assert compare({"facts": ["not an atom"], "rules": [], "query": "x(y)"}, ref()) == {
        "parsed": False, "faithful": False}
    assert model_atom("-big(?)") == ("something", "is", "big", "-")


def test_summary_links_faithfulness_to_answer_correctness():
    ok = {**compare(GOOD, ref()), "answer_correct": True}
    bad = {**compare(edited(facts=GOOD["facts"][:2]), ref()), "answer_correct": True}
    summary = summarise([ok, bad, {"parsed": False, "faithful": False}])
    assert summary["faithful"] == 1 and summary["facts_missing"] == 1
    assert summary["correct_when_unfaithful"] == {"n": 1, "correct": 1}
