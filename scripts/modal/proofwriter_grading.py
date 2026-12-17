"""Grade the frozen public ProofWriter sample in isolated Modal CPU compute."""
from pathlib import Path
import json
import sys

import modal

app = modal.App("solaceo-proofwriter-grading")
image = modal.Image.debian_slim(python_version="3.12")
if modal.is_local():
    ROOT = Path(__file__).resolve().parents[2]
    image = image.add_local_file(
        ROOT / "scripts/proofwriter_trial.py", "/study/scripts/proofwriter_trial.py"
    )
    for name in ("__init__", "general_benchmark_stats", "general_capability_scorecard",
                 "planner_provider", "control_plane", "schema_validation", "research_planner", "horn_logic"):
        relative = f"src/solaceo_autonomous/{name}.py"
        image = image.add_local_file(ROOT / relative, f"/study/{relative}")


@app.function(image=image, block_network=True, restrict_modal_access=True, cpu=1, timeout=120)
def score_on_modal(manifest: bytes, labels: dict, answers: dict, sha: str) -> dict:
    sys.path.insert(0, "/study/scripts")
    from proofwriter_trial import classify, grade

    assert classify({"facts": ["wet(eli)"], "rules": [
        {"if": ["wet(?)"], "then": "-dry(?)"},
        {"if": ["-dry(?)"], "then": "damp(?)"},
    ], "query": "damp(eli)"}) == "true"
    assert classify({"facts": ["-dry(eli)"], "rules": [], "query": "dry(eli)"}) == "false"
    assert classify({"facts": ["wet(eli)"], "rules": [], "query": "dry(eli)"}) == "unknown"
    return grade(manifest, labels, answers, sha)


@app.local_entrypoint()
def main(study: str, expected_sha256: str, out: str) -> None:
    directory = Path(study)
    result = score_on_modal.remote(
        (directory / "manifest.json").read_bytes(), json.loads((directory / "labels.json").read_text()),
        json.loads((directory / "answers.json").read_text()), expected_sha256,
    )
    with Path(out).open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
