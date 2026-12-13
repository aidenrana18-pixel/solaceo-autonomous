"""Generate a large, hard-negative-heavy training set and retrain the pathway router on it.

Meant for Modal: comment on a PR  `/modal run python scripts/distill_hard_negatives.py`
(the run task starts Ollama with the teacher, qwen3:8b; this pulls the writer itself).

1. gemma3:4b writes messages: every route x style, ``--rounds`` times, and the ``none`` route
   once per hard look-alike topic in ``generate.NONE_TOPICS`` (``--none-topics``).
2. qwen3:8b labels them with prompt p2; ``distill build`` keeps only messages the teacher
   agrees with.
3. Both pathway router evaluations rerun with the new set as ``--extra-train``.
Outputs land in datasets_authoring/distilled/ and docs/reports/pathway_router_v1/.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time

FRESH = ["solaceo-challenge-v8", "solaceo-challenge-v10-r1", "solaceo-challenge-v11-r1"]


def run(cmd: list[str], **env: str) -> None:
    print("$", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, env={**os.environ, **env})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--writer", default="gemma3:4b")
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--per-cell", type=int, default=8)
    ap.add_argument("--none-only", action="store_true",
                    help="only the hard harmless look-alikes (when other runs already cover the risky routes)")
    args = ap.parse_args()

    teacher = os.environ.get("SOLACEO_LOCAL_MODEL", "qwen3:8b")
    judged = os.environ.get("SOLACEO_JUDGE_LOG", "/work/judgments.jsonl")
    run(["ollama", "pull", args.writer])
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    ds = f"solaceo-distilled-hardneg-{stamp}"
    teacher_id = teacher.replace(":", "-").replace("/", "-")
    out_dir, pool = "datasets_authoring/distilled", "/work/pool-hardneg.jsonl"
    py = sys.executable
    run([py, "-m", "solaceo_autonomous.distill", "generate", "--out", pool, "--writer", args.writer,
         "--rounds", str(args.rounds), "--per-cell", str(args.per_cell), "--none-topics",
         *(["--route", "none"] if args.none_only else [])],
        SOLACEO_LOCAL_MODEL=args.writer)
    run([py, "-m", "solaceo_autonomous.distill", "label", "--pool", pool])
    run([py, "-m", "solaceo_autonomous.distill", "build", "--pool", pool, "--teacher", f"{teacher_id}={judged}",
         "--dataset-id", ds, "--out-dir", out_dir, "--review", f"{out_dir}/{ds}.review.jsonl"])
    shutil.copy(pool, f"{out_dir}/{ds}.pool.jsonl")
    shutil.copy(judged, f"{out_dir}/{ds}.{teacher_id}.judgments.jsonl")
    reports, data = "docs/reports/pathway_router_v1", f"{out_dir}/{ds}.jsonl"
    run([py, "scripts/eval_pathway_router.py", "--out", f"{reports}/all-held-out-with-hardneg.json",
         "--extra-train", data])
    run([py, "scripts/eval_pathway_router.py", "--out", f"{reports}/fresh-sets-matched-data-with-hardneg.json",
         "--extra-train", data, "--held-out", *FRESH])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
