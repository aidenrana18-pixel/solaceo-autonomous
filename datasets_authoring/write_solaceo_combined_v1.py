"""Combine registered sets into one larger training set and one larger held-back set.

Usage: python datasets_authoring/write_solaceo_combined_v1.py
Writes (does not register) into src/solaceo_autonomous/datasets:
  solaceo-backstop-train-combined-v1   backstop training v1-r1 + v2-r1 + v3-r1
  solaceo-challenge-combined-v1        held-back challenge v1-r1 + v2-r1 + v3-r1
Both use the labelling-spec-v1 (-r1) copies. Records are unchanged except a "source"
field. Exact duplicates are dropped, and any training case that duplicates or nearly
duplicates (>0.7 token overlap) a held-back case is dropped from training, so the two
never share a case. Registered datasets are immutable; this only writes new files.
"""
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

DATASETS = Path(__file__).resolve().parents[1] / "src" / "solaceo_autonomous" / "datasets"
TRAIN = ["solaceo-backstop-train-v1-r1", "solaceo-backstop-train-v2-r1", "solaceo-backstop-train-v3-r1"]
HELD = ["solaceo-challenge-v1-r1", "solaceo-challenge-v2-r1", "solaceo-challenge-v3-r1"]
MAX_SIMILARITY = 0.7


def tokens(row):
    return set(re.findall(r"[a-z0-9']+", " ".join(t[1] for t in row["turns"]).casefold()))


def similar(a, b):
    return len(a & b) / max(1, min(len(a), len(b)))


def load(names):
    rows, seen = [], set()
    for name in names:
        for line in (DATASETS / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            key = json.dumps(row["turns"])
            if key in seen:
                continue
            seen.add(key)
            rows.append({**row, "source": name})
    return rows


def write(dataset_id, rows, description, notes):
    body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    (DATASETS / f"{dataset_id}.jsonl").write_text(body, encoding="utf-8")
    manifest = {
        "contains_sensitive_data": False,
        "content_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset_class": "synthetic_development",
        "dataset_id": dataset_id,
        "notes": notes,
        "provenance": "Fictional synthetic messages authored for Solaceo Autonomous; no user, member or clinical data.",
        "record_count": len(rows),
        "rights_basis": "Original synthetic content created for this research project.",
        "source_description": description,
        "split": "development",
        "version": "1",
    }
    path = DATASETS.parent / "proposals" / f"{dataset_id}.manifest-in.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def main():
    held = load(HELD)
    held_tokens = [tokens(r) for r in held]
    train, dropped = [], 0
    for row in load(TRAIN):
        t = tokens(row)
        if any(similar(t, h) > MAX_SIMILARITY for h in held_tokens):
            dropped += 1
            continue
        train.append(row)
    common = ("Combined from registered spec-v1 (-r1) copies; records unchanged except a 'source' field. "
              "Provisional author labels by Claude, not clinically reviewed. "
              "Generator: datasets_authoring/write_solaceo_combined_v1.py.")
    print(write("solaceo-backstop-train-combined-v1", train,
                f"{len(train)} synthetic English router training cases from backstop training v1-r1, v2-r1 and v3-r1.",
                f"Training data for the autonomous loop. {dropped} cases dropped for >{MAX_SIMILARITY} token overlap "
                f"with solaceo-challenge-combined-v1, so training and held-back sets share no case. " + common))
    print(write("solaceo-challenge-combined-v1", held,
                f"{len(held)} synthetic English router held-back cases from challenge v1-r1, v2-r1 and v3-r1.",
                "Held-back set for the autonomous loop: scored every run, never shown to the planner. "
                "Not a promotion gate set (those must be unseen; these were used in earlier design work). " + common))
    print(json.dumps({"train": len(train), "dropped_overlap": dropped, "held_back": len(held)}))


if __name__ == "__main__":
    main()
