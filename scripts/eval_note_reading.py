"""How well are guesses and denials noticed in sentences that other people wrote and marked? No model, no cost.

    PYTHONPATH=src python scripts/eval_note_reading.py FILE.parquet [...]

The files are BioScope (Vincze et al. 2008, CC BY 2.0): sentences from biology papers in which linguists marked every word of
speculation and negation. Get them from huggingface.co/datasets/tasksource/bioscope-spans, revision 042825641b80. The train part
of the abstracts was used while building ``checked_memory``; the papers were not. Needs pyarrow.
"""
from __future__ import annotations

import json
import sys

import pyarrow.parquet as pq

from solaceo_autonomous import checked_memory as cm


def noticed(kind: str, text: str) -> bool:
    if kind == "speculation_cues":
        return cm.basis_of(text) == "guess"
    return bool(cm.cues(cm.DENIES, text) or cm.cues(cm.CONTRACTED, text))


def main() -> None:
    for path in sys.argv[1:]:
        rows = [(json.loads(r["metadata"])["field"], r) for r in pq.read_table(path).to_pylist()]
        print(path)
        for kind in ("speculation_cues", "negation_cues"):
            got = [(bool(r["answers"]["text"]), noticed(kind, r["context"])) for k, r in rows if k == kind]
            marked, hit, false = sum(m for m, _ in got), sum(m and n for m, n in got), sum(n and not m for m, n in got)
            print(f"  {kind}: {len(got)} sentences, {marked} marked, noticed {hit} ({hit / marked:.1%}); "
                  f"false alarms {false} of {len(got) - marked} ({false / (len(got) - marked):.1%})")


if __name__ == "__main__":
    main()
