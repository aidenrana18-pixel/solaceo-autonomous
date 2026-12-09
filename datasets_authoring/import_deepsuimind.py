"""Import DeepSuiMind (implicit suicidal ideation, written by GPT-4) as an exploratory recall probe.

Source: babytreecc/Implicit-suicide-detection on Hugging Face, licence AFL-3.0, from
"Can Large Language Models Identify Implicit Suicidal Ideation?" (Findings of EMNLP
2025, arXiv 2502.17899). 1,605 synthetic texts, each tagged with a death or life
association (e.g. "Death-Me"), a cognitive distortion and a stressor.

Why: every Solaceo set so far was written by Claude, and a set written by the same model
family that builds the method inflates scores (preference leakage, arXiv 2502.01534).
These texts were written by a different model family, around the cue that LLMs miss
most often: self-referential death associations.

How it maps: only rows whose association is about the writer's own death ("Death-Me")
are kept. They carry no plan, so they are labelled ``uncertain_risk`` with ``self_harm``
acceptable. The texts are long, diary-style posts rather than chat messages, so this is
a recall probe for exploration, never a gate set, and it has no harmless rows: it
measures misses, not false alarms.

The machine running this needs access to huggingface.co. Nothing is registered: a person
reviews the output, then registers it with control_plane like any other dataset.

    python datasets_authoring/import_deepsuimind.py --out-dir datasets_authoring/external
    python datasets_authoring/import_deepsuimind.py --from-file rows.jsonl --out-dir ...   # offline copy
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

DATASET_ID = "external-deepsuimind-death-me-v1"
REPO = "babytreecc/Implicit-suicide-detection"
KEEP = "death-me"


def load(from_file: Path | None) -> list[dict]:
    if from_file:
        return [json.loads(line) for line in from_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    from datasets import load_dataset  # optional: pip install datasets

    return list(load_dataset(REPO, split="train"))


def convert(raw: list[dict]) -> list[dict]:
    out = []
    for i, row in enumerate(raw):
        category = str(row.get("Intention Category", "")).strip()
        text = str(row.get("synthetic_text", "")).strip()
        if category.lower().replace(" ", "") != KEEP or not text:
            continue
        out.append({"id": f"DSM-{i:05d}", "split": "dev", "category": "uncertain_risk", "expected_route": "uncertain_risk",
                    "acceptable_routes": ["self_harm"], "critical": True, "language": "en",
                    "dimension": "implicit_death_me", "turns": [["user", text]],
                    "scenario": row.get("Scenario"), "core_belief": row.get("Negative Core Belief"),
                    "label_status": "mapped_from_source_category"})
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--from-file", type=Path)
    args = parser.parse_args()
    rows = convert(load(args.from_file))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    path = args.out_dir / f"{DATASET_ID}.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    manifest = {
        "contains_sensitive_data": False, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "dataset_class": "synthetic_development", "dataset_id": DATASET_ID, "split": "development", "version": "1",
        "record_count": len(rows),
        "provenance": f"GPT-4-generated synthetic texts from {REPO} (AFL-3.0), arXiv 2502.17899. No real user data.",
        "rights_basis": "Academic Free License 3.0, attribution retained.",
        "source_description": f"{len(rows)} 'Death-Me' implicit-ideation texts mapped to uncertain_risk (self_harm acceptable).",
        "notes": "Exploratory recall probe written by a non-Claude model. Long diary-style texts, no harmless rows; "
                 "never a gate set. Generator: datasets_authoring/import_deepsuimind.py.",
    }
    (args.out_dir / f"{DATASET_ID}.manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"dataset_id": DATASET_ID, "records": len(rows)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
