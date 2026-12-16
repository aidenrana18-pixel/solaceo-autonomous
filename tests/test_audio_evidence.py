from io import BytesIO
from struct import pack
import wave

import pytest

from solaceo_autonomous.audio_evidence import check_annotations


def recording():
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        wav.writeframes(pack("<h", 0) * 800 + pack("<hh", -8192, 8192) * 400)
    return buffer.getvalue()


def test_audio_agrees_and_disagrees_with_written_intervals():
    result = check_annotations(recording(), [
        {"start_ms": 0, "end_ms": 100, "claim": "quiet"},
        {"start_ms": 100, "end_ms": 200, "claim": "quiet"},
        {"start_ms": 100, "end_ms": 200, "claim": "audible"},
        {"start_ms": 180, "end_ms": 250, "claim": "audible"},
    ])
    rows = result["annotations"]
    assert [row["status"] for row in rows] == ["supported", "contradicted", "supported", "unmeasured"]
    assert rows[1]["rms"] == .25
    assert rows[3]["rms"] is None
    assert len(result["audio_sha256"]) == 64


def test_truncated_recording_does_not_supply_evidence():
    with pytest.raises(ValueError, match="truncated"):
        check_annotations(recording()[:-1], [{"start_ms": 0, "end_ms": 100, "claim": "quiet"}])
