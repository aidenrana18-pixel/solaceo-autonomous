"""Choose one tool out of 199 on MetaTool's public requests (github.com/HowieHwong/MetaTool, MIT).

``all`` shows a model every tool, as the Phase 8 loop does. ``shortlist`` shows it the ten that
``tool_reliability.shortlist`` picks from the descriptions plus 12 past requests per tool. Requests
are de-duplicated and split per tool with a fixed seed: 12 past, 3 dev, 3 held out.

    python scripts/eval_tool_choice.py --metatool DIR --split dev               # shortlist recall, no model
    python scripts/eval_tool_choice.py --metatool DIR --split held_out --model FILE.gguf --arm all --sample 150 --out F
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import time
from collections import defaultdict
from pathlib import Path

from solaceo_autonomous.tool_reliability import shortlist

SEED = 20261222
PAST, EACH = 12, 3


def load(root: Path) -> tuple[dict[str, str], dict[str, list[str]], dict[str, list[tuple[str, str]]]]:
    tools = json.loads((root / "dataset" / "plugin_des.json").read_text(encoding="utf-8"))
    seen, by_tool = set(), defaultdict(list)
    with (root / "dataset" / "data" / "all_clean_data.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            key = re.sub(r"\W+", " ", row["Query"].lower()).strip()
            if key not in seen:
                seen.add(key)
                by_tool[row["Tool"]].append(row["Query"])
    rng = random.Random(SEED)
    past, splits = {}, {"dev": [], "held_out": []}
    for tool in sorted(by_tool):
        rng.shuffle(by_tool[tool])
        past[tool] = by_tool[tool][:PAST]
        for i, split in enumerate(splits):
            splits[split] += [(q, tool) for q in by_tool[tool][PAST + i * EACH:PAST + (i + 1) * EACH]]
    return dict(sorted(tools.items())), past, splits


def _plain(name: str) -> str:
    return re.sub(r"\W+", "", name).lower()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--metatool", type=Path, required=True)
    p.add_argument("--split", choices=("dev", "held_out"), default="dev")
    p.add_argument("--model")
    p.add_argument("--arm", choices=("all", "shortlist"), default="shortlist")
    p.add_argument("--sample", type=int, default=150)
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    tools, past, splits = load(a.metatool)
    rows = splits[a.split]
    if not a.model:
        for label, uses in (("descriptions only", None), ("with past requests", past)):
            ranks = [shortlist(q, tools, uses, 20) for q, _ in rows]
            print(label, len(rows), {k: round(sum(t in r[:k] for r, (_, t) in zip(ranks, rows, strict=True)) / len(rows), 3)
                                     for k in (1, 5, 10, 20)})
        return
    from llama_cpp import Llama
    llm = Llama(a.model, n_ctx=8192, n_threads=a.threads, verbose=False, seed=0)
    rows = random.Random(SEED).sample(rows, min(a.sample, len(rows)))
    out, began = [], time.time()
    for request, want in rows:
        names = list(tools) if a.arm == "all" else shortlist(request, tools, past, 10)
        prompt = ("Pick the one tool that best fits the request.\n" + "\n".join(f"- {n}: {tools[n]}" for n in names) +
                  f"\n\nRequest: {request}\nAnswer with the tool's exact name and nothing else.")
        got = llm.create_chat_completion([{"role": "user", "content": prompt}], temperature=0.0, max_tokens=24)
        text = re.sub(r"[`*\"'.]", "", got["choices"][0]["message"]["content"] or "").strip().split("\n")[0]
        out.append({"request": request, "want": want, "got": text, "offered": want in names, "correct": _plain(text) == _plain(want)})
        if a.out:
            a.out.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(a.arm, a.split, sum(r["correct"] for r in out), "of", len(out), f"{(time.time() - began) / len(out):.1f}s each")


if __name__ == "__main__":
    main()
