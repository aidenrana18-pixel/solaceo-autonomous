"""Check timestamped quiet or audible annotations against a PCM WAV recording."""
from __future__ import annotations

import argparse
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite, sqrt
from pathlib import Path
from struct import iter_unpack
import wave


MAX_AUDIO_BYTES = 16 * 1024 * 1024


def check_annotations(raw: bytes, annotations: list[dict], *, threshold: float = 0.02) -> dict:
    """Score whole-window RMS amplitude against the supplied threshold."""
    if len(raw) > MAX_AUDIO_BYTES:
        raise ValueError("Recording exceeds the byte limit")
    if type(threshold) not in (int, float) or not isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("Threshold must be greater than 0 and at most 1")
    if not isinstance(annotations, list) or not 1 <= len(annotations) <= 32:
        raise ValueError("Provide 1 to 32 annotations")
    results = []
    with wave.open(BytesIO(raw), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getcomptype() != "NONE":
            raise ValueError("Expected a mono 16-bit PCM WAV")
        rate, frames = wav.getframerate(), wav.getnframes()
        if not rate or frames > rate * 120 or frames > MAX_AUDIO_BYTES // 2:
            raise ValueError("Expected at most two minutes of PCM audio")
        if len(wav.readframes(frames)) != frames * 2:
            raise ValueError("Recording contains a truncated audio payload")
        for annotation in annotations:
            if not isinstance(annotation, dict) or annotation.keys() != {"start_ms", "end_ms", "claim"}:
                raise ValueError("Annotations require start_ms, end_ms, and claim")
            start, end, claim = annotation["start_ms"], annotation["end_ms"], annotation["claim"]
            if (type(start) is not int or type(end) is not int or not 0 <= start < end <= 120_000
                    or claim not in ("quiet", "audible")):
                raise ValueError("Invalid annotation range or claim")
            result = dict(annotation)
            first, last = start * rate // 1000, end * rate // 1000
            if last > frames or first == last:
                result.update(status="unmeasured", rms=None, observed=None)
            else:
                wav.setpos(first)
                signal = wav.readframes(last - first)
                rms = sqrt(sum(sample**2 for (sample,) in iter_unpack("<h", signal)) / (last - first)) / 32768
                observed = "audible" if rms >= threshold else "quiet"
                result.update(status="supported" if observed == claim else "contradicted",
                              rms=rms, observed=observed)
            results.append(result)
    return {"audio_sha256": sha256(raw).hexdigest(), "sample_rate": rate,
            "threshold": threshold, "annotations": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("annotations", type=Path)
    parser.add_argument("--threshold", type=float, default=.02)
    args = parser.parse_args()
    try:
        with args.audio.open("rb") as stream:
            raw = stream.read(MAX_AUDIO_BYTES + 1)
        result = check_annotations(raw, json.loads(args.annotations.read_text()), threshold=args.threshold)
    except (OSError, ValueError, EOFError, wave.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
