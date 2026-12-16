import pytest

from solaceo_autonomous.prediction_ledger import Ledger, LedgerError, score


def test_predict_resolve_and_open_list(tmp_path):
    ledger = Ledger(tmp_path / "sub" / "ledger.jsonl")
    a = ledger.predict("suite", "full suite passes on head abc", 0.9)
    b = ledger.predict("patch", "patch applies cleanly", 0.2)
    assert {r["id"] for r in ledger.open_predictions()} == {a, b}
    ledger.resolve(a, True)
    assert [r["id"] for r in ledger.open_predictions()] == [b]
    report = ledger.report()
    assert report["resolved"] == 1 and report["open"] == 1
    assert report["brier"] == pytest.approx(0.01)


def test_cannot_resolve_twice_or_unknown_or_non_bool(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    a = ledger.predict("suite", "x", 0.5)
    ledger.resolve(a, False)
    with pytest.raises(LedgerError):
        ledger.resolve(a, True)
    with pytest.raises(LedgerError):
        ledger.resolve("p-nope", True)
    b = ledger.predict("suite", "y", 0.5)
    with pytest.raises(LedgerError):
        ledger.resolve(b, 1)


@pytest.mark.parametrize("kind,text,p", [("Bad Kind", "x", 0.5), ("k", "", 0.5), ("k", "x" * 501, 0.5),
                                         ("k", "x", 1.2), ("k", "x", -0.1), ("k", "x", True),
                                         ("k", "x", float("nan")), ("k", "x", "0.5"), (5, "x", 0.5)])
def test_invalid_predictions_are_rejected(tmp_path, kind, text, p):
    with pytest.raises(LedgerError):
        Ledger(tmp_path / "l.jsonl").predict(kind, text, p)


def test_report_by_kind_and_calibration_and_worst(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    for p, outcome in [(0.9, True), (0.9, True), (0.9, False), (0.1, False), (0.1, True)]:
        ledger.resolve(ledger.predict("suite", f"p={p}", p), outcome)
    ledger.resolve(ledger.predict("other", "o", 0.5), True)
    report = ledger.report("suite")
    assert report["resolved"] == 5 and report["base_rate"] == pytest.approx(0.6)
    high = next(b for b in report["calibration"] if b["range"][0] == 0.8)
    assert high["n"] == 3 and high["observed_rate"] == pytest.approx(2 / 3)
    assert {w["text"] for w in report["worst"]} <= {"p=0.9", "p=0.1"}
    assert ledger.report("none")["brier"] is None


def test_baseline_shows_when_predictions_add_nothing():
    rows = [{"p": 0.5, "outcome": o, "id": str(i), "kind": "k", "text": "t"} for i, o in enumerate([True, False] * 4)]
    out = score(rows)
    assert out["brier"] == pytest.approx(out["baseline_brier"])
    perfect = [{"p": 1.0 if o else 0.0, "outcome": o, "id": "x", "kind": "k", "text": "t"} for o in (True, False)]
    assert score(perfect)["brier"] == 0.0


def test_corrupt_ledger_is_reported_not_ignored(tmp_path):
    path = tmp_path / "l.jsonl"
    path.write_text("not json\n")
    with pytest.raises(LedgerError):
        Ledger(path).report()


def test_prospective_baseline_does_not_use_future_or_other_kind_resolutions(tmp_path):
    ledger = Ledger(tmp_path / "predictions.jsonl")
    other = ledger.predict("other", "Other result", .2)
    ledger.resolve(other, False)
    a = ledger.predict("test", "First run", .7)
    b = ledger.predict("test", "Overlapping run", .7)
    ledger.resolve(a, True)
    c = ledger.predict("test", "Later run", .7)
    ledger.resolve(b, True)
    ledger.resolve(c, True)
    ledger.predict("test", "Open run", .5)
    result = ledger.prospective_report()["test"]
    # The first two calls started with no known outcomes. The third knew one success.
    assert abs(result["prospective_baseline_brier"] - ((.5 ** 2) * 2 + (1 / 3) ** 2) / 3) < 1e-12
    assert result["resolved"] == 3
    assert result["open"] == 1
    assert result["status"] == "insufficient_observations"
