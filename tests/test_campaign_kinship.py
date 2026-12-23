"""Named-link family reasoning, the story/label audit, and void development experiments."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from solaceo_autonomous.campaign import clutrr, kinship, research, runner

RULES = {"mother|father": {"grandfather": 5}, "father|sister": {"aunt": 5}, "son|sister": {"daughter": 5},
         "brother|mother": {"mother": 4}, "husband|mother": {"mother-in-law": 4}, "son|grandmother": {"mother": 4},
         "husband|son": {"son": 4}}


def fact(person, relation, of, sex="unknown"):
    return {"person": person, "relation": relation, "of": of, "of_sex": sex}


@pytest.mark.parametrize("relation, words", [("son", ("father", "mother")), ("grandmother", ("grandson", "granddaughter")),
                                             ("niece", ("uncle", "aunt")), ("wife", ("husband", "wife"))])
def test_inverse(relation, words):
    assert kinship.inverse(relation) == words


def test_a_fact_is_used_in_either_direction():
    # "Lea took her daughter Ann", "Lea's father Tom": from Ann, Lea is the mother and Tom the grandfather.
    facts = [fact("Ann", "daughter", "Lea", "female"), fact("Tom", "father", "Lea", "female")]
    assert kinship.solve(facts, "Ann", "Tom", RULES) == {
        "answer": "grandfather", "check": "passed", "agree": 1, "samples": 1}


def test_unknown_sex_is_settled_by_the_rules_or_abstains():
    facts = [fact("Ann", "daughter", "Lea"), fact("Tom", "father", "Lea")]
    assert kinship.solve(facts, "Ann", "Tom", RULES)["answer"] == "grandfather"  # only "mother" has a rule
    assert kinship.solve([fact("Ann", "daughter", "Lea")], "Ann", "Lea", RULES) == {
        "answer": None, "abstain": "conflict", "options": ["father", "mother"]}


def test_a_relation_word_outranks_a_stated_sex():
    facts = [fact("Ann", "sister", "Bo"), fact("Bo", "son", "Ann", "male")]  # Ann is a sister, so she is his mother
    assert kinship.build_graph(facts)["Bo"]["Ann"] == {"sister", "mother"}


def test_abstains_instead_of_guessing():
    assert kinship.solve([fact("Ann", "sister", "Bo")], "Ann", "Tom", RULES) == {"answer": None, "abstain": "no_path"}
    stuck = [fact("Bo", "uncle", "Ann"), fact("Cy", "nephew", "Bo")]
    assert kinship.solve(stuck, "Ann", "Cy", RULES) == {"answer": None, "abstain": "unknown_rule"}


def test_training_data_settles_a_split_and_the_answer_is_marked_unconfirmed():
    facts = [fact("Hal", "husband", "Ann"), fact("Sam", "son", "Hal"), fact("Sam", "son", "Ann"),
             fact("Gran", "grandmother", "Sam")]
    facts.append(fact("Gran", "mother", "Hal"))
    chains = [[["husband", "son", "grandmother"], "mother-in-law"]] * 3 + [[["husband", "son", "grandmother"], "mother"]]
    rules = {**RULES, "husband|son": {"son": 4}, "son|grandmother": {"mother": 4, "mother-in-law": 1}}
    split = {**rules, "husband|mother": {"mother-in-law": 4}}
    ties = kinship.learn_ties(chains, split)
    assert ties == {"mother|mother-in-law": {"mother": 1, "mother-in-law": 3}}
    two_routes = [fact("Hal", "husband", "Ann"), fact("Gran", "mother", "Hal"), fact("Sam", "son", "Ann"),
                  fact("Gran", "grandmother", "Sam")]
    assert kinship.solve(two_routes, "Ann", "Gran", split)["abstain"] == "conflict"
    settled = kinship.solve(two_routes, "Ann", "Gran", split, ties=ties)
    assert settled["answer"] == "mother-in-law" and settled["check"] == "failed"


def test_contradictory_facts_keep_both_readings():
    graph = kinship.build_graph([fact("Bo", "son", "Al"), fact("Al", "son", "Bo")])
    assert graph["Al"]["Bo"] == {"son", "father"}


SEXES = {"Shantel": "female", "Tracy": "female", "Harold": "male", "Kyle": "male"}


@pytest.mark.parametrize("story, edge, conflict", [
    ("[Tracy] went to dinner with her daughter [Shantel].", ("Shantel", "daughter", "Tracy"), True),
    ("[Tracy] went to dinner with her daughter [Shantel].", ("Shantel", "mother", "Tracy"), False),
    ("[Tracy] went to dinner with her daughter [Shantel].", ("Tracy", "daughter", "Shantel"), False),
    ("[Harold]'s daughter [Tracy] sang. [Tracy] saw her father [Harold].", ("Tracy", "father", "Harold"), False),
    ("[Kyle] made his Grandmother [Tracy] a pie.", ("Kyle", "granddaughter", "Tracy"), True),
    ("Her father [Kyle] and her mother [Tracy] were proud.", ("Tracy", "husband", "Kyle"), False),  # not Kyle's mother
])
def test_label_conflicts(story, edge, conflict):
    assert bool(kinship.label_conflicts(story, [edge], SEXES)) is conflict


def test_named_links_run_task():
    task = {"story": "[Lea] and [Ann] met [Tom].", "people": ["Ann", "Tom"]}
    options = {**clutrr.INCUMBENT, "named_links": True}
    memory = {"memory": {"rules": RULES, "ties": {}}}

    def run(reply, prepared=memory):
        def call(prompt, schema, max_tokens):
            assert schema is clutrr.FACTS_SCHEMA and "person is of's relation" in prompt
            return reply if isinstance(reply, str) else json.dumps({"facts": reply})
        return clutrr.run_task(task, "x", options, call, prepared, Path("."))

    good = run([fact("[ann]", "daughter", "[Lea]", "female"), fact("Tom", "father", "Lea"),
                fact("Zed", "father", "Ann")])  # Zed is not in the story
    assert good["answer"] == "grandfather" and good["check"] == "passed" and [f["person"] for f in good["facts"]] == [
        "Ann", "Tom"]
    lost = run([fact("Ann", "daughter", "Lea")])
    assert lost["answer"] is None and lost["abstain"] == lost["error"] == "no_path"
    assert run("not json")["error"] == run([])["error"] == run('{"facts": [{"person": 1}]}')["error"] == "invalid_response"
    assert run([], prepared=None)["error"] == "memory_missing"


def test_grading_marks_story_conflicts_without_changing_the_score():
    labels = {"a": {"target": "aunt", "chain": ["x"], "kind": "long", "k": 5, "story_conflict": True}}
    answers = {"arm": {"a": {"answer": "uncle", "facts": []}}}
    graded = clutrr.grade_in_worker({"labels": labels, "answers": answers})["arm"]["a"]
    assert graded == {"correct": False, "category": "wrong_extraction", "kind": "long", "k": 5, "chain_match": False,
                      "story_conflict": True}


def test_freeze_row_audit_uses_the_published_people():
    row = {"story": "[Tracy] went to dinner with her daughter [Shantel].", "genders": "Shantel:female,Tracy:female",
           "story_edges": "[(0, 1)]", "edge_types": "['daughter']"}
    assert clutrr._conflicts(row) and not clutrr._conflicts({**row, "edge_types": "['mother']"})


def test_an_outage_voids_a_development_experiment():
    decision = {"promote": True, "reasons": []}
    ok, lost = {"category": "correct"}, {"category": "infra_failed"}
    void = runner.void_if_unmeasured(decision, {**{i: ok for i in range(8)}, 8: lost, 9: lost})
    assert void["promote"] is False and void["measured"] is False and "2 of 10" in void["reasons"][0]
    assert runner.void_if_unmeasured(decision, {**{i: ok for i in range(9)}, 9: lost}) is decision


def test_void_experiments_stay_out_of_the_research_record():
    def report(campaign, **extra):
        cands = [{"option": "fallback", "key": "f", "promote": False, **extra}, {"option": "new", "key": "n", "promote": True}]
        return {"campaign": campaign, "tracks": {"clutrr": {"paid_evidence": True, "rounds": [
            {"round": 1, "accepted": "n", "candidates": cands}]}}}

    def options(r):
        return [e["option"] for e in research.experiments_from_report(r)[0]]

    assert options(report("other")) == ["fallback", "new"]
    assert options(report("other", measured=False)) == options(report("campaign-2c-clutrr")) == ["new"]
