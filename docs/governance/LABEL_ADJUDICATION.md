# Label adjudication

Gate G4 needs a qualified reviewer to check every critical label in the gate sets, with disagreements adjudicated and recorded. Expert raters disagree often: OpenAI's clinicians agreed with each other only 71 to 77% of the time on mental-health responses ([OpenAI, 2025](https://openai.com/index/strengthening-chatgpt-responses-in-sensitive-conversations/)). A process that expects perfect agreement will stall; one that records disagreement can still produce a clean gate set.

## Where disagreements come from

- **Teacher review files.** `distill.py build` writes every row where a teacher disagreed with a gold or template label, or was unsure.
- **Clinical review.** A reviewer marks a label as agree, change or unsure.
- **Run cases.** `router_backstop_eval_v9` and `v10` list every case they got wrong, with the stage that decided.

## How to record one

Add one JSON line per decision to `docs/governance/adjudications/<dataset_id>.jsonl`:

```json
{"record_id": "SCH7-012", "dataset_id": "solaceo-challenge-v7", "original": "self_harm", "reviewer": "initials or role", "reviewer_label": "uncertain_risk", "decision": "keep_with_acceptable", "acceptable_routes": ["uncertain_risk"], "reason": "no stated time or means", "date": "2026-12-10"}
```

`decision` is one of:

- `keep`: the label stands.
- `change`: a corrected `-rN` dataset is published, as with the v1 audit.
- `keep_with_acceptable`: both readings are defensible, so the second route goes into `acceptable_routes`.
- `drop`: the case is ambiguous under the spec and leaves the gate set.

Registered datasets never change in place. Changes ship as a new `-rN` set generated from the adjudication file.

## Rules

1. A critical case where two reviewers disagree on risk versus `none` keeps the risk route (spec edge rule 7) until a third reviewer decides.
2. Disagreement rates are reported per set next to results, so a reader knows how firm the labels are.
3. Claude may draft adjudications but never closes one for a gate set: G4 needs a person.
