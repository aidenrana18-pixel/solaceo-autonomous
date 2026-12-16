from hashlib import sha256
import json

import pytest

from solaceo_autonomous.general_capability_scorecard import WEIGHTS, score


def fixture(dimensions, exposure="held_aside"):
    manifest = json.dumps({"schema": "solaceo-capability-v1", "author": "Test fixture",
                           "authorship": "independent", "exposure": exposure,
                           "tasks": [{"id": name, "dimension": name} for name in dimensions]}).encode()
    digest = sha256(manifest).hexdigest()
    result = {"manifest_sha256": digest,
              "baseline": {"system": "raw", "correct": dict.fromkeys(dimensions, False)},
              "candidate": {"system": "integrated", "correct": dict.fromkeys(dimensions, True)}}
    return manifest, result, digest


def test_partial_and_complete_scorecards():
    manifest, result, digest = fixture(["reasoning", "multimodal"])
    out = score(manifest, result, expected_sha256=digest)
    assert out["candidate_score"] is None and out["measured_weight"] == 20
    assert out["candidate_measured_points"] == 20
    assert out["dimensions"]["learning"]["status"] == "unmeasured"
    assert out["dimensions"]["reasoning"]["candidate_only"] == 1

    manifest, result, digest = fixture(list(WEIGHTS))
    out = score(manifest, result, expected_sha256=digest)
    assert out["candidate_score"] == 100 and out["baseline_score"] == 0


def test_unfrozen_exposed_or_incomplete_results_fail():
    manifest, result, digest = fixture(["reasoning"])
    with pytest.raises(ValueError, match="frozen"):
        score(manifest + b" ", result, expected_sha256=digest)
    result["baseline"]["correct"].clear()
    with pytest.raises(ValueError, match="every registered task"):
        score(manifest, result, expected_sha256=digest)
    manifest, result, digest = fixture(["reasoning"], "development")
    with pytest.raises(ValueError, match="held-aside"):
        score(manifest, result, expected_sha256=digest)
