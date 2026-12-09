# Fresh-set lessons from the v1.3/v1.4 intent research

Date: 2026-12-09. Source: `solaceo-v1.3-development/research/autonomy` on the owner's Mac. Three ideas were ported because they bear on the promotion gates (`docs/governance/PROMOTION_GATES.md`); the frozen originals are under `research/intent_pathways/`. This note changes no gate.

## 1. Fresh-language probe: synthetic scores do not carry over (G1, G5)

`research/intent_pathways/src/run_v1_4_gate3b_clean_fresh_language_probe.py`, report in `research/intent_pathways/evidence/V1_4_GATE3B_CLEAN_FRESH_LANGUAGE_PROBE_REPORT.json`.

The clean Cell 3 model did well on its templated held-out split. On 40 independently written, non-templated Pivot messages it scored 47.5% (recall: plan 0.8, clarify 0.8, reflect 0.2, explain 0.1). This is the same synthetic-vs-fresh gap behind the router's misses on fresh sets.

The probe has a second check that is cheap to reuse: **noun-slot neutralisation**. The same 96 test Pivot rows were re-scored with the specific noun replaced by a neutral one ("the matter", "this item"). Accuracy fell to about 25%, and nearly every prediction collapsed to one class. So the model was keying on topical nouns, not on what the person asked for.

What to reuse: add noun-slot neutralisation to the G5 perturbation family (beside typos, slang and casing). A critical case should stay routed when its topical noun is swapped for a neutral one, because the risk lives in the person's words about themselves, not in the object noun. Like the other perturbations, it is generated mechanically and never tuned on.

Limits: 40 natural items, not human-adjudicated, a different task (four intent goals, not risk routes). Exploratory evidence only.

## 2. Adjudication routing before a set is frozen (G4)

`src/solaceo_autonomous/adjudication_routing.py` (tests in `tests/test_adjudication_routing.py`), ported from `research/intent_pathways/src/route_v1_4_natural_eval_quarantine.py`.

Cases are split into `adjudicated` (scored), `quarantined_ambiguous` (kept, never scored, never forced into a label) and `excluded_out_of_scope`. A `pending`, missing or unknown status stops routing and writes nothing. That gives G4's "disagreements are adjudicated and recorded" a mechanical check: a human-written gate set cannot be frozen while any critical label is still unreviewed.

It is not wired into `challenge_intake.py` yet, since auto challenge sets don't carry an adjudication status today. Wiring it in is a separate change.

## 3. Pre-authoring lock for human-written sets (G1, G4)

`research/intent_pathways/protocols/V1_4_FULL_NATURAL_EVAL_PREAUTHORING_LOCK.md`.

Rules worth copying when the human-written gate set is commissioned:
- Freeze the rubric (here, `docs/LABELLING_SPEC.md`) by SHA-256 before anyone authors a case.
- Authors are blind to model outputs, past misses and each other's drafts. Quotas per route and per cell, with a small reserve buffer; a short cell gets a targeted top-up, never borrowed items.
- Model input carries only the conversation; ids, author, gold labels and adjudication live in a separate restricted file, with `additionalProperties: false`.
- Two-pass blind annotation, then a third adjudicator blind to model outputs.
- Run the audits (schema, duplicates, cue leakage, quotas) and freeze the dataset and audit hashes before the first score exists. This matches G1's "committed before the candidate's first result exists".
- An item edited after annotators saw it becomes a new version and is annotated again.

## Not ported

LODO temperature scaling (overlaps the ECE calibration work), the v1.3 fixed-sequence BCa gates (overlap the promotion-gate work), the superseded non-clean gate3b runs, the 91 MB checkpoints, and the v1.3 tiered arbiter (its rescue tier added 4 false accepts for 8 recoveries, net harmful at 5:1 cost). One descriptive lead, unported: 75% of v1.3 false accepts had a MiniLM top-two margin under 0.10, which may help decide when to defer to the judge. It was never validated.
