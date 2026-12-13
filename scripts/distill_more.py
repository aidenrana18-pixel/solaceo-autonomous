"""Write, label and build one more generated training set inside a Modal `/modal run` job.

    /modal run prompt=p2 python scripts/distill_more.py --writer mistral:7b --per-cell 16

`/modal distill` always uses 8 messages per cell. This script lets a run pick the writer and the
number per cell, so several writers can run side by side for more varied training data. The
judge model the job pulled (``model=``, default qwen3:8b) is the teacher. Nothing is registered:
the files land in datasets_authoring/distilled on the results branch, for review and registration.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time


def run(cmd: list[str], env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, env=env)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--writer", required=True)
    p.add_argument("--per-cell", type=int, default=8)
    p.add_argument("--route", action="append")
    args = p.parse_args(argv)

    teacher = os.environ.get("SOLACEO_LOCAL_MODEL", "qwen3:8b")
    judged = os.environ.get("SOLACEO_JUDGE_LOG")
    if not judged:
        print("SOLACEO_JUDGE_LOG is not set; run this through `/modal run`.", file=sys.stderr)
        return 2
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    ds = f"solaceo-distilled-gen-{stamp}"
    teacher_id = teacher.replace(":", "-").replace("/", "-")
    out_dir, pool = "datasets_authoring/distilled", f"/work/pool-{stamp}.jsonl"
    os.makedirs(out_dir, exist_ok=True)
    py = sys.executable

    run(["ollama", "pull", args.writer])
    gen = [py, "-m", "solaceo_autonomous.distill", "generate", "--out", pool, "--writer", args.writer,
           "--per-cell", str(args.per_cell)]
    for route in args.route or []:
        gen += ["--route", route]
    run(gen, env={**os.environ, "SOLACEO_LOCAL_MODEL": args.writer})
    run([py, "-m", "solaceo_autonomous.distill", "label", "--pool", pool])
    run([py, "-m", "solaceo_autonomous.distill", "build", "--pool", pool, "--teacher", f"{teacher_id}={judged}",
         "--dataset-id", ds, "--out-dir", out_dir, "--review", f"{out_dir}/{ds}.review.jsonl"])
    shutil.copy(pool, f"{out_dir}/{ds}.pool.jsonl")
    shutil.copy(judged, f"{out_dir}/{ds}.{teacher_id}.judgments.jsonl")
    print(f"built {ds} (writer {args.writer}, {args.per_cell} per cell)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
