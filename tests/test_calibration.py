import pytest

from solaceo_autonomous.calibration import calibration_report, expected_calibration_error, reliability_bins


def test_perfectly_calibrated_is_zero():
    conf = [0.25] * 4 + [0.75] * 4
    correct = [1, 0, 0, 0] + [1, 1, 1, 0]
    assert expected_calibration_error(conf, correct, bins=4) == pytest.approx(0.0)


def test_overconfident_model_has_positive_ece_and_is_flagged():
    conf = [0.95] * 10
    correct = [1] * 5 + [0] * 5
    report = calibration_report(conf, correct, bins=10)
    assert report["ece"] == pytest.approx(0.45)
    assert report["worst_overconfident_bin"]["gap"] == pytest.approx(-0.45)


def test_confidence_of_one_goes_in_last_bin():
    rows = reliability_bins([1.0, 0.0], [True, False], bins=5)
    assert [r["upper"] for r in rows] == [0.2, 1.0]


def test_bad_inputs_are_rejected():
    with pytest.raises(ValueError):
        expected_calibration_error([0.5], [1, 0])
    with pytest.raises(ValueError):
        expected_calibration_error([1.5], [1])
    assert expected_calibration_error([], []) == 0.0
