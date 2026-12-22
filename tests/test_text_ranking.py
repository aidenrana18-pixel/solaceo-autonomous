"""BM25 ranking for research memory (text_ranking.py) and its use in grounded_memory."""
from __future__ import annotations

from solaceo_autonomous import grounded_memory as gm
from solaceo_autonomous.text_ranking import bm25_scores


def _record(path, topic, claim, **kw):
    return gm.record_memory(kind="fact", topic_key=topic, claim=claim, provenance="synthetic",
                            memory_path=path, **{"confidence": 0.8, **kw})["memory_id"]


def test_rare_words_outweigh_common_ones_and_endings_match():
    scores = bm25_scores("which planner solved the cats puzzle", [
        "the planner ran and the planner stopped", "a cat puzzle was finished", "planner notes", "nothing here"])
    assert scores[1] == max(scores) and scores[3] == 0.0


def test_scores_are_positive_in_a_store_of_one_and_empty_inputs_are_safe():
    assert bm25_scores("planner", ["planner notes"])[0] > 0
    assert bm25_scores("planner", []) == []
    assert bm25_scores("", ["planner"]) == [0.0]
    assert bm25_scores("the of", ["the of"]) == [0.0]
    assert bm25_scores("planner", ["", "the"]) == [0.0, 0.0]


def test_memory_search_puts_the_specific_entry_above_long_wordy_ones(tmp_path):
    path = tmp_path / "m.jsonl"
    _record(path, "notes/general", "What did we do when the loop was on and what was in the plan for the week",
            confidence=0.99)
    wanted = _record(path, "loop/plateau", "Plateau: eight recipes failed, so the inventor stopped")
    found = gm.retrieve_memories("what did we do when the loop had a plateau", memory_path=path)
    assert found["entries"][0]["memory_id"] == wanted and found["count"] == 2


def test_hidden_entries_do_not_influence_scores_or_results(tmp_path):
    path = tmp_path / "m.jsonl"
    wanted = _record(path, "a/one", "The planner uses a heuristic")
    before = gm.retrieve_memories("planner heuristics", memory_path=path)
    _record(path, "b/two", "planner heuristic planner heuristic", scope="research_internal")
    assert gm.retrieve_memories("planner heuristics", memory_path=path) == before
    assert [e["memory_id"] for e in before["entries"]] == [wanted]
