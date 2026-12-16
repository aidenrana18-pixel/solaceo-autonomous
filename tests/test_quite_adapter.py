import json

from solaceo_autonomous import quite_adapter as qa
from solaceo_autonomous.claim_schema import SCHEMA_VERSION as V

ITEM = {"id": "toy:0", "network": "toy", "reasoning": ["evidential"], "target": 0.775862,
        "problem": "Disease a 50%, b 30%, c 20%. Report positive: a 90%, b 10%, c 50%. Report positive. P(a)?"}
NET = {"nodes": {"disease": ["a", "b", "c"], "report": ["yes", "no"]},
       "parents": {"disease": [], "report": ["disease"]},
       "cpt": {"disease": [{"given": {}, "dist": {"a": "0.5", "b": "0.3", "c": "0.2"}}],
               "report": [{"given": {"disease": "a"}, "dist": {"yes": "0.9", "no": "0.1"}},
                          {"given": {"disease": "b"}, "dist": {"yes": "0.1", "no": "0.9"}},
                          {"given": {"disease": "c"}, "dist": {"yes": "0.5", "no": "0.5"}}]},
       "evidence": {"report": "yes"}, "query": {"disease": "a"}}


def reply(answer, net_answer, **over):
    payload = {**NET, "answer": net_answer, **over}
    return json.dumps({"answer": answer, "claim_json": json.dumps({"schema": V, "mode": "network", "payload": payload})})


def seq(*outs):
    it = iter(outs)
    return lambda prompt: next(it)


def test_correct_claim_and_direct():
    r = qa.solve_item(seq(reply("0.7759", "45/58")), seq(json.dumps({"answer": "0.5"})), ITEM)
    assert r["final"]["status"] == "verified" and r["final"]["correct"] and r["final"]["computed_correct"]
    assert r["direct"]["correct"] is False


def test_refuted_then_fixed_and_computed_answer():
    r = qa.solve_item(seq(reply("0.6", "0.6"), reply("0.7759", "0.7759")), None, ITEM)
    assert [a["status"] for a in r["attempts"]] == ["refuted", "verified"]
    assert r["attempts"][0]["computed_correct"] and not r["attempts"][0]["correct"]


def test_verified_but_wrong_network_is_counted():
    wrong = {**NET["cpt"], "disease": [{"given": {}, "dist": {"a": "0.2", "b": "0.3", "c": "0.5"}}]}
    # Wrong priors: P(a | yes) = 0.18 / 0.46; the claim is self-consistent but wrong for QUITE.
    r = qa.solve_item(seq(reply("0.3913", "9/23", cpt=wrong)), None, ITEM)
    s = qa.summarise([r])["overall"]
    assert s["verified_but_wrong"] == 1 and s["verified_and_correct"] == 0


def test_parse_probability_and_garbage():
    assert abs(qa.parse_probability("77.6%") - 0.776) < 1e-12
    assert qa.parse_probability("45/58") == 45 / 58
    assert qa.parse_probability("about 0.3") == 0.3
    assert qa.parse_probability("1.5") is None and qa.parse_probability(None) is None
    r = qa.solve_item(seq("nope", "{}"), None, ITEM)
    assert [a["status"] for a in r["attempts"]] == ["unverifiable", "unverifiable"]


def test_load_items_seeded(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "Metadata.csv").write_text("id,filename,network_name,num_nodes,num_edges,max_node_degree,origin,split\n"
                                           "1,toy0,TOY,2,1,1,x,test\n2,toy1,TOY,2,1,1,x,train\n")
    story = {"numeric_premises": [{"content": "p1"}],
             "evidence_query_pairs": [{"id": i, "evidences": ["e"], "query": "q?", "answer": 0.5} for i in range(9)]}
    for f in ("toy0", "toy1"):
        (tmp_path / "data" / f"{f}.json").write_text(json.dumps(story))
    a = qa.load_items(tmp_path, 4, seed=1)
    assert a == qa.load_items(tmp_path, 4, seed=1) and len(a) == 4
    assert all(i["network"] == "toy0" for i in a)
    assert "Evidence: e" in a[0]["problem"] and "network" in qa.claim_prompt_for(a[0])
