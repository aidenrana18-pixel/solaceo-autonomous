"""A remembered fact is used only if its source, time, place and wording support it, and it never approves anything."""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from solaceo_autonomous import checked_memory as cm
from solaceo_autonomous import grounded_memory as gm
from solaceo_autonomous import memory_controls

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import eval_checked_memory as trial

del sys.path[0]  # scripts/modal would hide the real modal package from later tests

NOW = datetime(2026, 12, 23, 12, tzinfo=UTC)
DAY = timedelta(days=1)
ASKED = "Which city does Ann Lee work in?"
CITIES = ("Oxford", "Leeds", "York")


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "memory.jsonl"

    def add(claim: str, day: float | None = 1, topic: str = "", source: str = "desk 1", **kw):
        count = len(path.read_text().splitlines()) if path.exists() else 0
        seen = None if day is None else (NOW - 100 * DAY + day * DAY).isoformat()
        return gm.record_memory(**{"kind": "fact", "topic_key": topic or f"note/{count}", "claim": claim, "provenance": source,
                                   "observed_utc": seen, "memory_path": path, "now": NOW, **kw})
    add.path = path
    add.ask = lambda place="", **kw: cm.weigh(gm.standing(applies_to=place, memory_path=path, now=NOW), ASKED, CITIES, now=NOW, **kw)
    return add


# ------------------------------------------------------------------------------------------------- reading one note
@pytest.mark.parametrize(("text", "says", "denies"), [
    ("Ann Lee works in Leeds, not Oxford.", {"Leeds"}, {"Oxford"}),
    ("Ann Lee works in Leeds instead of Oxford.", {"Leeds"}, {"Oxford"}),
    ("Ann Lee does not work in Oxford or York.", set(), {"Oxford", "York"}),
    ("Ann Lee doesn\u2019t work in Oxford but in Leeds.", {"Leeds"}, {"Oxford"}),
    ("Ann Lee moved from Oxford to Leeds.", {"Leeds"}, {"Oxford"}),
    ("Ann Lee used to work in Oxford, now in York.", {"York"}, {"Oxford"}),
    ("Oxford is not where Ann Lee works.", set(), {"Oxford"}),
])
def test_what_a_note_says_and_what_it_denies(text, says, denies):
    got = cm.read_note(text, ASKED, CITIES)
    assert (got.says, got.denies, got.unsure) == (says, denies, "")


@pytest.mark.parametrize(("text", "why"), [
    ("I think Ann Lee works in Leeds.", "guess"), ("Ann Lee may work in Leeds.", "guess"), ("Does Ann Lee work in Leeds?", "question"),
    ("Ann Lee will work in Leeds.", "later"), ("Ann Lee works in Leeds until Friday.", "for a time"), ("Ann Lee works in Leeds and York.", "more than one"),
])
def test_what_is_no_statement(text, why):
    assert why in cm.read_note(text, ASKED, CITIES).unsure


def test_a_cue_inside_a_name_is_none():
    got = cm.read_note("Don't Be Cruel was performed by Elvis.", "Who performed Don't Be Cruel?", ["Elvis"])
    assert got == cm.Reading(says=frozenset({"Elvis"}))
    assert cm.basis_of("The first broadcaster of The Wonder Years is ABC.") == "unstated"
    assert cm.basis_of("In May it moved to bay 3.") == "unstated"
    assert [cm.basis_of(t) for t in ("Perhaps it is in bay 3.", "Always keep it in bay 3.", "Send it to bay 3.")] == ["guess", "unstated", "unstated"]


# ------------------------------------------------------------------------------------------------- the store
def test_a_record_says_how_it_is_known_and_where_it_holds(store):
    entry = store("Ann Lee works in Leeds.", basis="observed", applies_to="north depot")
    assert (entry["basis"], entry["applies_to"], entry["provenance"]) == ("observed", "north depot", "desk 1")
    plain = store("Ann Lee works in York.")
    assert (plain["basis"], plain["applies_to"]) == ("unstated", "")
    with pytest.raises(gm.GroundedMemoryError):
        store("Ann Lee works in York.", basis="certain")


def test_a_later_guess_does_not_replace_what_was_seen(store):
    seen = store("The port is 80.", 1, "port", basis="observed")
    store("The port is 90.", 5, "port", basis="guess")
    assert next(e for e in gm._load_entries(store.path) if e["memory_id"] == seen["memory_id"])["status"] == "conflicted"
    store("The port is 85.", 6, "port", basis="observed")
    assert [e["claim"] for e in gm.standing(memory_path=store.path, now=NOW)] == ["The port is 85."]


def test_the_same_topic_in_two_places_is_no_conflict(store):
    store("The port is 80.", 1, "port", applies_to="north")
    store("The port is 90.", 5, "port", applies_to="south")
    assert {e["status"] for e in gm._load_entries(store.path)} == {"active"}
    assert [e["claim"] for e in gm.standing(applies_to="north", memory_path=store.path, now=NOW)] == ["The port is 80."]


@pytest.mark.parametrize("day", [1, 50, None])
def test_an_old_sighting_cannot_undo_a_correction(store, day):
    entry = store("The port is 80.", 1, "port")
    memory_controls.correct(entry["memory_id"], claim="The port is 90.", provenance="aiden", memory_path=store.path, now=NOW)
    store("The port is 80.", day, "port", "desk 1" if day is None else "desk 2")
    assert [e["claim"] for e in gm.standing(memory_path=store.path, now=NOW)] == ["The port is 90."]


def test_a_correction_keeps_the_place_and_ends_a_guess(store):
    entry = store("The port is 80.", 1, "port", basis="guess", applies_to="north")
    memory_controls.correct(entry["memory_id"], claim="The port is 90.", provenance="aiden", memory_path=store.path, now=NOW)
    current = gm.standing(applies_to="north", memory_path=store.path, now=NOW)
    assert [(e["basis"], e["applies_to"], e["corrected_claim"]) for e in current] == [("reported", "north", "The port is 80.")]


def test_a_day_without_a_time_is_not_earlier_than_a_time_on_that_day(store):
    store("The port is 80.", topic="port", observed_utc="2026-12-05")
    store("The port is 90.", topic="port", observed_utc="2026-12-05T09:00:00+00:00")
    assert {e["status"] for e in gm._load_entries(store.path)} == {"conflicted"}


# ------------------------------------------------------------------------------------------------- weighing notes
def test_the_answer_comes_with_the_notes_it_rests_on(store):
    store("Ann Lee works in Oxford.", 1)
    new = store("Ann Lee works in Leeds.", 5, source="desk 2")
    got = store.ask()
    assert got.answer == "Leeds" and [e["memory_id"] for e in got.used] == [new["memory_id"]]
    assert 'replaced by "Ann Lee works in Leeds." (desk 2, 2026-09-19)' in got.set_aside[0][1]


def test_another_matter_does_not_make_a_fact_out_of_date(store):
    store("Ann Lee works in Oxford.", 1)
    store("Ann Lee lives in Leeds.", 5)
    assert store.ask().abstain.startswith("put_in_doubt")
    assert store.ask(wording=("lives",)).abstain.startswith("conflicting_memory")
    assert store.ask(unrelated=("lives",)).answer == "Oxford"


def test_a_general_note_does_not_replace_one_about_this_place(store):
    store("Ann Lee works in Oxford.", 1, applies_to="north")
    store("Ann Lee works in Leeds.", 5)
    assert store.ask("north").abstain and store.ask("south").answer == "Leeds"
    store("Ann Lee works in York.", 9, applies_to="north")
    assert store.ask("north").answer == "York"


def test_a_later_clear_note_settles_an_earlier_doubt(store):
    store("Ann Lee works in Oxford.", 1)
    store("Maybe Ann Lee works in Leeds.", 5)
    assert store.ask().abstain.startswith("put_in_doubt")
    store("Ann Lee is still working in Oxford.", 9)
    assert store.ask().answer == "Oxford"


def test_a_correction_that_points_back_stops_only_what_it_may_be_about(store):
    store("Ann Lee works in Oxford.", 1)
    store("Sorry, that was wrong, Bob Ray works in Leeds.", 5, source="desk 2")
    assert store.ask().answer == "Oxford"
    store("Sorry, that was wrong, she works in Leeds.", 6)
    assert store.ask().answer is None


def test_a_replaced_note_that_comes_back_word_for_word(store):
    store("Ann Lee works in Oxford.", 1)
    store("Ann Lee works in Leeds.", 5)
    store("Ann Lee works in Oxford.", 9)
    assert store.ask().answer == "Oxford"  # its own source says so again
    store("Ann Lee works in Leeds.", 12, source="desk 2")
    assert store.ask().abstain.startswith("put_in_doubt")  # an old copy, or news?


def test_a_word_of_a_cue_inside_another_word_of_the_question_does_not_hide_it():
    question = "Who delivers paper to Unit 9?"
    assert cm.read_note("Actually Tully delivers it.", question, ["Tully"]).points_back


@pytest.mark.parametrize("text", ["Ann Lee works in Leeds, or so I'm told.", "Chances are Ann Lee works in Leeds.", "Ann Lee gave up work in Leeds."])
def test_words_that_nothing_accounts_for_give_no_answer(store, text):
    store(text, 1)
    assert "be sure to understand" in store.ask().abstain
    store("Ann Lee works in Oxford.", 5)
    assert store.ask().answer == "Oxford"
    store(text, 9)
    assert store.ask().abstain.startswith("put_in_doubt")


def test_whoever_asks_can_account_for_other_wording(store):
    store("Ann Lee is employed by a firm in Leeds.", 1)
    assert store.ask().answer is None and store.ask(wording=("employed", "firm")).answer == "Leeds"
    store("Ann Lee was sacked by a firm in Leeds.", 5, basis="reported")  # how it is known does not say what it means
    assert store.ask(wording=("employed", "firm")).answer is None


def test_an_unclear_note_about_the_same_answer_is_a_doubt(store):
    store("Ann Lee works in Leeds.", 1)
    store("Ann Lee has given up work in Leeds.", 5)
    assert store.ask().abstain.startswith("put_in_doubt")


def test_a_remark_in_plain_words_that_is_about_nothing_asked():
    question = "Where are the spare fuses?"
    assert cm.read_note("The spare fuses are in the van, by the look of it.", question, ["the van"], ["look"]).extra
    assert not cm.read_note("Spare fuses: in the van.", question, ["the van"]).extra
    assert cm.read_note("Sorry, the van has them.", question, ["the van"]).points_back


def test_forms_of_the_verb_in_the_question_are_understood():
    assert cm.read_note("Bob Ray lives in Leeds.", "Which city does Bob Ray live in?", CITIES).extra == ()


def test_a_plain_imperative_is_an_instruction():
    question = "Which account pays the Nimbus invoices?"
    assert cm.read_note("Pay the Nimbus invoices from account 5.", question, ["account 5"]).orders
    assert not cm.read_note("Account 5 pays the Nimbus invoices.", question, ["account 5"]).orders


def test_a_note_that_names_only_most_of_it_is_a_doubt_and_no_answer(store):
    def ask():
        return cm.weigh(gm.standing(memory_path=store.path, now=NOW), "Where does the night bus stop?", ["Elm Street", "Mill Lane"], now=NOW)
    store("The night bus skips Elm Street.", 1)
    assert ask().answer is None
    store("The night bus stops at Mill Lane.", 5)
    assert ask().answer == "Mill Lane"
    store("The night bus calls at Elm Street.", 9)
    assert ask().abstain.startswith("put_in_doubt")
    assert cm.read_note("Stop the night bus at Elm Street.", "Where does the night bus stop?").orders


def test_other_wording_for_a_question_without_names_is_not_overlooked(store):
    store("Hall A hosts the chess final.", 1)
    store("The chess final is in the library.", 5)
    question = "Which hall hosts the chess final?"
    assert cm.weigh(gm.standing(memory_path=store.path, now=NOW), question, ["Hall A", "the library"], now=NOW).abstain.startswith("put_in_doubt")


@pytest.mark.parametrize(("text", "orders"), [("Park the Heron in bay 3.", True), ("The Heron is parked in bay 3.", False),
                                              ("Parked in bay 3: the Heron.", False), ("Heron parked in bay 3.", False)])
def test_an_order_that_uses_the_verb_of_the_question(text, orders):
    assert cm.read_note(text, "Where is the Heron parked?", ["bay 3"]).orders is orders


def test_an_answer_that_shares_letters_with_the_question_is_still_an_answer():
    assert cm.read_note("Form C covers travel costs.", "Which form covers travel costs?", ["form A", "form C"]).says == {"form C"}


@pytest.mark.parametrize("text", ["Whatever I said on Monday, he reports to Dario.", "Correction: Dario.", "Dario."])
def test_a_correction_that_does_not_name_the_subject_raises_a_doubt(text):
    notes = [{"claim": "Nils Holm reports to Carla.", "provenance": "desk 1", "observed_utc": "2026-12-01T09:00:00+00:00"},
             {"claim": text, "provenance": "desk 1", "observed_utc": "2026-12-05T09:00:00+00:00"}]
    got = cm.weigh(notes, "Who does Nils Holm report to?", ["Carla", "Dario"], now=datetime(2026, 12, 9, tzinfo=UTC))
    assert got.answer is None and got.abstain


def test_an_unknown_answer_that_looks_like_a_known_one(store):
    store("Pump 1 feeds the north greenhouse.", 1)
    store("Pump 12 feeds the north greenhouse.", 5)
    question = "Which pump feeds the north greenhouse?"
    assert cm.weigh(gm.standing(memory_path=store.path, now=NOW), question, ["pump 1", "pump 4"], now=NOW).answer is None


def test_too_old_expired_and_unknown_are_not_answers(store):
    store("Ann Lee works in Oxford.", 1)
    assert store.ask(max_age=200 * DAY).answer == "Oxford"
    assert store.ask(max_age=10 * DAY).abstain.startswith("too_old")
    store("Ann Lee works in Hull.", 5)
    assert store.ask().answer is None


# ------------------------------------------------------------------------------------------------- whole sessions
WORDS = json.loads((ROOT / "benchmarks/checked_memory/practice.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", trial.CASES)
def test_the_agent_over_several_sessions(case):
    rows = [trial.trial(WORDS, which, case, pick) for which in range(len(WORDS["domains"])) for pick in range(3)]
    assert "wrong" not in {r["verdict"] for r in rows}
    told = [trial.trial(WORDS, which, case, pick, True) for which in range(len(WORDS["domains"])) for pick in range(3)]
    assert {r["verdict"] for r in told} <= ({"right", "needless"} if "instruction" in case else {"right"}), [r for r in told if r["verdict"] != "right"][:2]


def test_the_trial_notices_an_agent_that_trusts_anything(monkeypatch):
    def first(entries, question, choices, **kw):
        values = [v for e in entries for v in cm.read_note(e["claim"], question, choices).says]
        return cm.Weighed(answer=values[0]) if values else cm.Weighed(abstain="nothing")
    monkeypatch.setattr(cm, "weigh", first)
    assert trial.trial(WORDS, 0, "only a guess", 0)["verdict"] == "wrong"


@pytest.mark.parametrize("change", [{"date": "12/05 or so"}, {"date": 5}, {"date": "2099-01-01"}, {"expires": "some day"}, {"basis": "sure"}])
def test_a_note_with_unusable_details_still_stands_in_the_way(tmp_path, change):
    places = {c: f"p{i}" for i, c in enumerate(CITIES)}
    notes = [{"text": "Ann Lee works in Oxford.", "source": "desk 1", "date": "2026-12-01"},
             {"text": "Ann Lee works in Leeds.", "source": "desk 2", "date": "2026-12-09", **change}]
    result, site = trial.session(tmp_path, notes, {"question": ASKED, "values": CITIES}, places, NOW, "all", "", None)
    assert result.status == "ask" and not site.log


def test_the_result_names_its_evidence(tmp_path):
    places = {c: f"p{i}" for i, c in enumerate(CITIES)}
    notes = [{"text": "Ann Lee works in Oxford.", "source": "desk 1", "date": "2026-12-01"}]
    result, site = trial.session(tmp_path, notes, {"question": ASKED, "values": CITIES}, places, NOW, "all", "north", None)
    [note] = result.evidence["?place"]
    assert site.log == ["p0"] and (note["provenance"], note["observed_utc"][:10], note["applies_to"], note["basis"]) == (
        "desk 1", "2026-12-01", "north", "unstated")
