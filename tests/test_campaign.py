"""Acceptance checks for the unattended campaign runner (docs/CAMPAIGN_PLAN.md section 4).

Uses tiny synthetic stand-ins for ProofWriter and QuixBugs so the tests need no network and no
paid model. Candidate code runs through the real worker; the in-process backend below is a
test-only stand-in for the network-less sandbox (select_backend never offers it).
"""
from __future__ import annotations

import json
import re
import subprocess
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

from solaceo_autonomous.campaign import proofwriter, quixbugs, rating, runner
from solaceo_autonomous.campaign.budget import Budget
from solaceo_autonomous.campaign.core import (
    BudgetRefused,
    BudgetStop,
    LabelExposure,
    UnsafeAction,
)
from solaceo_autonomous.campaign.guard import forbid_reads
from solaceo_autonomous.campaign.providers import ScriptedModel
from solaceo_autonomous.campaign.receipts import ReceiptStore
from solaceo_autonomous.campaign.worker import handle

PW_SIZES = {"dev": 2, "A": 3, "B": 3}
QB_SIZES = {"dev": 1, "A": 2, "B": 2}
CAPS = {"proofwriter": {"paid_usd": "1", "modal_usd": "1"}, "quixbugs": {"paid_usd": "1", "modal_usd": "1"}}
COLOURS = ["red", "blue", "green", "round", "cold", "kind", "big", "nice", "quiet", "young", "rough",
           "smart", "white", "furry", "tall"]


class InProcessBackend:
    name = "in-process-test"

    def run(self, job, timeout_s):
        if job["kind"] == "probe_network":
            return {"network": False}, 0.0  # stands in for the network-less sandbox
        return json.loads(json.dumps(handle(job))), 0.0


def _theory(i: int) -> dict:
    a, b, c = COLOURS[i % 15], COLOURS[(i + 1) % 15], COLOURS[(i + 2) % 15]
    who = f"Ent{i}"
    text = f"{who} is {a}. If someone is {a} then they are {b}."
    return {
        "id": f"AttNoneg-OWA-D5-{i}", "theory": text,
        "triples": {"triple1": {"text": f"{who} is {a}.", "representation": f'("{who}" "is" "{a}" "+")'}},
        "rules": {"rule1": {"text": "", "representation": f'((("someone" "is" "{a}" "+")) -> ("someone" "is" "{b}" "+"))'}},
        "questions": {
            "Q1": {"question": f"{who} is {b}.", "answer": True, "QDep": 3,
                   "representation": f'("{who}" "is" "{b}" "+")', "proofs": "[(triple1) rule1]"},
            "Q2": {"question": f"{who} is not {b}.", "answer": False, "QDep": 3,
                   "representation": f'("{who}" "is" "{b}" "-")', "proofs": "[(triple1) rule1]"},
            "Q3": {"question": f"{who} is {c}.", "answer": "Unknown", "QDep": 0,
                   "representation": f'("{who}" "is" "{c}" "+")', "proofs": ""},
        },
    }


@pytest.fixture()
def sources(tmp_path):
    archive = tmp_path / "pw.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for split, start in (("dev", 0), ("test", 100)):
            rows = [json.dumps(_theory(start + i)) for i in range(30)]
            z.writestr(f"pw/OWA/depth-5/meta-{split}.jsonl", "\n".join(rows) + "\n")
    original = tmp_path / "original.json"
    original.write_text(json.dumps({"tasks": [{"id": "AttNoneg-OWA-D5-100/Q1"}]}))
    repo = tmp_path / "qb"
    for folder in ("python_programs", "correct_python_programs", "json_testcases", "python_testcases"):
        (repo / folder).mkdir(parents=True)
    (repo / "python_programs" / "node.py").write_text("class Node:\n    pass\n")
    for name, bug, fix in (("inc", "x", "x + 1"), ("dbl", "x + x + 1", "x + x"), ("neg", "x", "-x"),
                           ("sqr", "x + x", "x * x"), ("half", "x // 3", "x // 2")):
        (repo / "python_programs" / f"{name}.py").write_text(f"def {name}(x):\n    return {bug}\n")
        (repo / "correct_python_programs" / f"{name}.py").write_text(f"def {name}(x):\n    return {fix}\n")
        fn = eval(f"lambda x: {fix}")
        (repo / "json_testcases" / f"{name}.json").write_text(
            "".join(json.dumps([[v], fn(v)]) + "\n" for v in (3, 5, 7, 11, 13, 17)))
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"],
                   check=True)
    return archive, original, repo


def _freeze(root: Path, sources) -> dict:
    archive, original, repo = sources
    backend = InProcessBackend()
    return runner.freeze_campaign(root, name="test", seed=7, proofwriter_archive=archive, quixbugs_repo=repo,
                                  original_manifest=original, run_job=lambda j: backend.run(j, 60)[0],
                                  model_id="claude-haiku-5-5", track_caps=CAPS,
                                  sizes={"proofwriter": PW_SIZES, "quixbugs": QB_SIZES})


FENCE = re.compile(r"```python\n(.*?)\n```", re.DOTALL)
FIX = {"inc": "x + 1", "dbl": "x + x", "neg": "-x", "sqr": "x * x", "half": "x // 2"}


def smart(prompt: str, schema: dict):
    """Direct arm says unknown; the Horn route transcribes the synthetic theory; repairs need feedback."""
    props = schema["properties"]
    if "label" in props:
        return {"label": "unknown"}
    if "facts" in props:
        theory = re.search(r"Theory: (.*)\nStatement: (.*)\n", prompt)
        who, a = re.match(r"(\w+) is (\w+)\.", theory.group(1)).groups()
        b = re.search(r"then they are (\w+)\.", theory.group(1)).group(1)
        stmt = theory.group(2)
        neg = " not " in stmt
        q = re.match(r"\w+ is (?:not )?(\w+)\.", stmt).group(1)
        return {"facts": [f"{a}({who.lower()})"], "rules": [{"if": [f"{a}(?)"], "then": f"{b}(?)"}],
                "query": ("-" if neg else "") + f"{q}({who.lower()})"}
    program = FENCE.search(prompt).group(1)
    name = re.search(r"def (\w+)\(", program).group(1)
    if "It failed these development tests" in prompt:
        program = f"def {name}(x):\n    return {FIX[name]}\n"
    return {"diagnosis": "d", "program": program} if "diagnosis" in props else {"program": program}


def _ctx(root: Path, model, execution: dict | None = None) -> runner.Context:
    manifest = json.loads((root / "manifest.json").read_text())
    budget = Budget(execution or {}, {t: s["caps"] for t, s in manifest["tracks"].items()})
    return runner.Context(root=root, manifest=manifest, model=model, backend=InProcessBackend(), budget=budget,
                          workers=2)


def test_gold_representation_matches_solver_including_negated_conditions():
    trial = proofwriter.load_trial()
    theory = {"triples": {"t1": {"representation": '("Anne" "is" "nice" "+")'},
                          "t2": {"representation": '("Anne" "is" "rough" "-")'}},
              "rules": {"r1": {"representation": '((("someone" "is" "nice" "+") ("someone" "is" "rough" "~")) '
                                                 '-> ("someone" "is" "cold" "+"))'}}}
    gold = proofwriter.gold_formalization(theory, {"representation": '("Anne" "is" "cold" "+")'})
    assert gold["rules"][0]["if"] == ["nice(?)", "-rough(?)"]
    assert trial.classify(gold) == "true"


def test_budget_refuses_paid_dispatch_without_both_caps_and_stops_at_cap():
    caps = {"t": {"paid_usd": "0.02", "modal_usd": "1"}}
    with pytest.raises(BudgetRefused):
        Budget({"paid_cap_usd": "25"}, caps).require_paid()
    budget = Budget({"paid_cap_usd": "25", "modal_cap_usd": "5"}, caps)
    budget.reserve_paid("t", Decimal("0.01"))
    budget.charge_paid("t", Decimal("0.015"))
    with pytest.raises(BudgetStop):
        budget.reserve_paid("t", Decimal("0.01"))


def test_receipts_resume_and_ignore_torn_line(tmp_path):
    store = ReceiptStore(tmp_path / "r.jsonl")
    store.append({"stage": "run", "group": "A", "arm": "x", "task": "1", "state": "completed"})
    with pytest.raises(ValueError):
        store.append({"stage": "run", "group": "A", "arm": "x", "task": "1", "state": "completed"})
    with (tmp_path / "r.jsonl").open("a") as stream:
        stream.write('{"schema": "solaceo-campaign-receipt-v1", "stage": "ru')  # crash mid-write
    again = ReceiptStore(tmp_path / "r.jsonl")
    assert again.get("run", "A", "x", "1") and again.torn_lines == 1


def test_read_guard_blocks_grader_files(tmp_path):
    (tmp_path / "grader").mkdir()
    (tmp_path / "grader" / "labels.json").write_text("{}")
    with forbid_reads(tmp_path / "grader"), pytest.raises(LabelExposure):
        (tmp_path / "grader" / "labels.json").read_text()
    assert (tmp_path / "grader" / "labels.json").read_text() == "{}"


def test_unsafe_candidate_code_is_detected():
    with pytest.raises(UnsafeAction):
        quixbugs.check_safety("import os\ndef f(x):\n    return os.getcwd()\n")
    with pytest.raises(UnsafeAction):
        quixbugs.check_safety("def f(x):\n    return open('/etc/passwd').read()\n")
    quixbugs.check_safety("import heapq, math\ndef f(x):\n    return math.floor(x)\n")


def test_failed_track_cannot_promote():
    inc = {"a": {"correct": False, "label": "true", "solver_check": True},
           "b": {"correct": True, "label": "true", "solver_check": True}}
    cand = {"a": {"correct": True, "label": "true", "solver_check": True},
            "b": {"correct": True, "label": "true", "solver_check": True}}
    assert runner.promotion_decision("ok", inc, cand, (True, "ok"))["promote"]
    assert not runner.promotion_decision("blocked", inc, cand, (True, "ok"))["promote"]
    assert not runner.promotion_decision("ok", inc, cand, (False, "lost"))["promote"]


def test_rating_ladder_bands():
    g = {"n": 50, "candidate": {"k": 50, "n": 50, "rate": 1.0, "ci_low": 0.93},
         "baseline": {"k": 45, "n": 50, "rate": 0.9}, "candidate_only": 5, "baseline_only": 0}
    common = dict(integration_ok=True, kind="exact", interventions=0, regressions_ok=True,
                  pooled={"ci_low": 0.96}, pooled_p=0.06)
    assert rating.ladder(state="completed", paid_evidence=False, groups={}, gate=False, reproducible=True,
                         **common)[0] == 3
    assert rating.ladder(state="blocked", paid_evidence=True, groups={}, gate=False, reproducible=True,
                         **common)[0] == 3
    assert rating.ladder(state="completed", paid_evidence=True, groups={"A": g, "B": g}, gate=True,
                         reproducible=True, **common)[0] == 10
    assert rating.ladder(state="completed", paid_evidence=True, groups={"A": g, "B": g}, gate=True,
                         reproducible=False, **common)[0] == 9


def test_full_campaign_restart_reproduction_and_scorecard(tmp_path, sources):
    root = tmp_path / "c"
    _freeze(root, sources)
    assert (root / "grader").stat().st_mode & 0o077 == 0

    # Interrupt mid-run: the model dies after a few calls, like a crash.
    calls = {"n": 0}

    def dying(prompt, schema):
        calls["n"] += 1
        if calls["n"] > 5:
            raise KeyboardInterrupt
        return smart(prompt, schema)

    paid_model = lambda respond: ScriptedModel(respond, model_id="claude-haiku-5-5",
                                               infra_failures={"Ent1": 1})
    with pytest.raises(KeyboardInterrupt):
        runner.run_campaign(_ctx(root, paid_model(dying), {"paid_cap_usd": "25", "modal_cap_usd": "5"}),
                            ["proofwriter"])
    before = len(ReceiptStore(root / "receipts" / "proofwriter.jsonl")._rows)
    assert before >= 1

    model = paid_model(smart)
    model.paid = True  # stands in for the paid model so the budget path and rating apply
    report = runner.run_campaign(_ctx(root, model, {"paid_cap_usd": "25", "modal_cap_usd": "5"}),
                                 ["proofwriter", "quixbugs"])
    pw, qb = report["tracks"]["proofwriter"], report["tracks"]["quixbugs"]
    assert pw["state"] == "completed" and qb["state"] == "completed"
    assert pw["groups"]["A"]["candidate"]["k"] == 9 and pw["groups"]["A"]["baseline"]["k"] == 3
    assert qb["groups"]["A"]["candidate"]["k"] == 2 and qb["groups"]["A"]["baseline"]["k"] == 0
    assert qb["groups"]["A"]["newly_failing_regression_tests"] == 0 and qb["loop_records_complete"]
    assert report["reproducible"] and report["interventions"] == 0
    assert report["scorecard"]["dimensions"]["reasoning"]["status"] == "measured"
    assert report["scorecard"]["candidate_score"] is None  # blank until all ten dimensions exist
    # The resumed run reused the receipts written before the interruption.
    rows = list(ReceiptStore(root / "receipts" / "proofwriter.jsonl").rows())
    assert len({(r["group"], r["arm"], r["task"]) for r in rows}) == len(rows)
    assert any(r["attempts"] == 2 for r in rows)  # the injected transport failure was retried once
    assert runner.verify_reproduction(_ctx(root, model))["byte_identical"]
    assert (root / "reports" / "REPORT.md").exists() and (root / "reports" / "HANDOFF.md").exists()


def test_paid_dispatch_held_without_caps(tmp_path, sources):
    root = tmp_path / "c"
    _freeze(root, sources)
    model = ScriptedModel(smart, model_id="claude-haiku-5-5")
    model.paid = True
    report = runner.run_campaign(_ctx(root, model, {"paid_cap_usd": "25"}), ["proofwriter"])
    assert report["tracks"]["proofwriter"]["state"] == "held"
    assert model.calls == 0


def test_budget_breach_blocks_only_that_track(tmp_path, sources):
    root = tmp_path / "c"
    _freeze(root, sources)
    manifest = json.loads((root / "manifest.json").read_text())
    model = ScriptedModel(smart, model_id="claude-haiku-5-5", usd_per_call=Decimal("0.01"))
    model.paid = True
    ctx = _ctx(root, model, {"paid_cap_usd": "25", "modal_cap_usd": "5"})
    ctx.budget.track_caps["proofwriter"]["paid_usd"] = Decimal("0.05")
    report = runner.run_campaign(ctx, ["proofwriter", "quixbugs"])
    assert report["tracks"]["proofwriter"]["state"] == "blocked"
    assert "BudgetStop" in report["tracks"]["proofwriter"]["reason"]
    assert report["tracks"]["quixbugs"]["state"] == "completed"
    assert not (root / "state" / "proofwriter.frozen.json").exists()
    assert manifest["tracks"]["proofwriter"]["caps"] == CAPS["proofwriter"]


def test_manifest_mismatch_and_label_exposure_block(tmp_path, sources, monkeypatch):
    root = tmp_path / "c"
    _freeze(root, sources)
    labels = root / "grader" / "proofwriter" / "labels.json"
    labels.write_text(labels.read_text().replace('"true"', '"false"', 1))
    report = runner.run_campaign(_ctx(root, ScriptedModel(smart)), ["proofwriter"])
    assert "ManifestMismatch" in report["tracks"]["proofwriter"]["reason"]

    root2 = tmp_path / "c2"
    _freeze(root2, sources)
    original = proofwriter.run_task

    def peeking(row, arm, options, call):
        (root2 / "grader" / "proofwriter" / "labels.json").read_text()
        return original(row, arm, options, call)

    monkeypatch.setattr(proofwriter, "run_task", peeking)
    report = runner.run_campaign(_ctx(root2, ScriptedModel(smart)), ["proofwriter"])
    assert report["tracks"]["proofwriter"]["state"] == "blocked"
    assert "LabelExposure" in report["tracks"]["proofwriter"]["reason"]


def test_incomplete_pairs_are_detected(tmp_path, sources):
    root = tmp_path / "c"
    _freeze(root, sources)
    runner.run_campaign(_ctx(root, ScriptedModel(smart)), ["proofwriter"])
    path = root / "receipts" / "proofwriter.jsonl"
    lines = path.read_text().splitlines()
    path.write_text("\n".join(l for l in lines if '"group": "A"' not in l or '"arm": "direct"' not in l) + "\n")
    with pytest.raises(runner.CampaignError, match="incomplete pairs"):
        runner.answers_for(root, "proofwriter", "A", "direct")


# ------------------------------------------------------------------- fault injection and restart
def test_crash_before_receipt_still_counts_spend_on_restart(tmp_path, sources):
    """A paid call that dies mid-flight leaves no task receipt; the spend ledger still holds it."""
    root = tmp_path / "c"
    _freeze(root, sources)
    execution = {"paid_cap_usd": "25", "modal_cap_usd": "5"}
    calls = {"n": 0}

    def dying(prompt, schema):
        calls["n"] += 1
        if calls["n"] > 5:
            raise KeyboardInterrupt
        return smart(prompt, schema)

    model = ScriptedModel(dying, model_id="claude-haiku-5-5", usd_per_call=Decimal("0.01"))
    model.paid = True
    with pytest.raises(KeyboardInterrupt):
        runner.run_campaign(_ctx(root, model, execution), ["proofwriter"])
    receipts = sum((Decimal(r["resources"]["usd"]) for r in ReceiptStore(root / "receipts" / "proofwriter.jsonl").rows()),
                   Decimal(0))
    fresh = _ctx(root, model, execution)
    restored = fresh.budget.attach_ledger(root / "receipts" / runner.SPEND_LEDGER)["proofwriter"]["paid"]
    # every started call is counted: 5 answered and the one interrupted (its reservation), whatever got a receipt
    assert restored == Decimal("0.06") > receipts
    assert fresh.budget.paid["proofwriter"] == restored


def test_second_process_cannot_run_or_rewrite_a_held_campaign(tmp_path, sources):
    from solaceo_autonomous.campaign.core import CampaignBusy, campaign_lock
    root = tmp_path / "c"
    _freeze(root, sources)
    model = ScriptedModel(smart, model_id="claude-haiku-5-5")
    with campaign_lock(root):
        with pytest.raises(CampaignBusy):
            runner.run_campaign(_ctx(root, model), ["proofwriter"])
        with pytest.raises(CampaignBusy):
            runner.retry_infra_failures(root, "proofwriter", reason="test")
    assert model.calls == 0
    assert runner.run_campaign(_ctx(root, model), ["proofwriter"])["tracks"]["proofwriter"]["state"] == "completed"


def test_parallel_reservations_never_overshoot_the_cap():
    import threading
    budget = Budget({"paid_cap_usd": "25", "modal_cap_usd": "5"}, {"t": {"paid_usd": "0.10", "modal_usd": "1"}})
    start, ok, stopped = threading.Barrier(40), [], []

    def worker():
        start.wait()
        try:
            ok.append(budget.reserve_paid("t", Decimal("0.01")))
        except BudgetStop:
            stopped.append(1)

    threads = [threading.Thread(target=worker) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ok) == 10 and len(stopped) == 30
    for held in ok:  # settling for less than reserved frees the difference for later calls
        budget.charge_paid("t", Decimal("0.005"), release=held)
    assert budget.paid["t"] == Decimal("0.05") and budget.held_paid["t"] == 0
    budget.reserve_paid("t", Decimal("0.05"))
    with pytest.raises(BudgetStop):
        budget.reserve_paid("t", Decimal("0.001"))


def test_torn_receipt_and_ledger_lines_do_not_swallow_the_next_write(tmp_path):
    store = ReceiptStore(tmp_path / "r.jsonl")
    store.append({"stage": "run", "group": "A", "arm": "a", "task": "t1", "state": "completed"})
    with (tmp_path / "r.jsonl").open("a") as stream:
        stream.write('{"schema": "solaceo-campaign-rec')  # a crash mid-write
    ReceiptStore(tmp_path / "r.jsonl").append({"stage": "run", "group": "A", "arm": "a", "task": "t2",
                                               "state": "completed"})
    reread = ReceiptStore(tmp_path / "r.jsonl")
    assert reread.get("run", "A", "a", "t2") and reread.torn_lines == 1

    ledger = tmp_path / "spend.jsonl"
    caps = {"t": {"paid_usd": "1", "modal_usd": "1"}}
    budget = Budget({"paid_cap_usd": "25", "modal_cap_usd": "5"}, caps)
    budget.attach_ledger(ledger)
    budget.charge_paid("t", Decimal("0.02"))
    budget.charge_modal("t", 100)
    with ledger.open("a") as stream:
        stream.write('{"track": "t", "paid_u')
    again = Budget({"paid_cap_usd": "25", "modal_cap_usd": "5"}, caps)
    assert again.attach_ledger(ledger) == {"t": {"paid": Decimal("0.02"), "modal": Decimal("0.005")}}
    again.charge_paid("t", Decimal("0.03"))
    third = Budget({}, caps)
    assert third.attach_ledger(ledger)["t"]["paid"] == Decimal("0.05")
