# Research track: intent pathways (v1.3 / v1.4)

The earlier "neural pathway" work, reduced to its latest generation. The v0.1 to v0.13 pathway, concept-graph and contextual-dialogue iterations were dropped because each was superseded by the next; the original zip remains the archive.

Kept:
- `src/v1_3_evidence_arbiter.py`, `src/v1_4_evidence_representation.py`, `src/v1_4_clause_evidence_frame.py` with their tests (kept beside the modules, which they load by path). Typed, provenance-bearing evidence atoms and conservative clause frames. This is the reusable idea.
- `src/run_v1_4_gate3b_clean_cell3.py` (+ its base `run_v1_4_gate3_2x2_task_balance_ablation.py` and `build_v1_4_gate3b_clean_dataset.py`) and `evidence/` with the clean dataset and reports, so the best result can be reproduced.
- `protocols/` the natural-language evaluation protocol, rubric, QC framework and the Gate 4 readiness audit.

Frozen experiment code is unchanged. It still points at the old `/Users/aiden/Downloads/...` paths and the MiniLM weights, which were not in the zip. Record any path change as a separate patch.

Where it stands: Gate 3B clean Cell 3 cost 0.448 vs 0.892 (LoRA baseline) on 288 synthetic held-out examples, with 160/288 abstentions and weak Pivot recall in some classes. Gate 4 (natural-language evaluation) is CLOSED: no model scoring until authoring QC, independent two-pass annotation and adjudication are complete.
