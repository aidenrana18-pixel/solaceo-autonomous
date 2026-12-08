# Solaceo v1.4 Natural-Language Evaluation Rubric
**Version:** 1.0-frozen
**Status:** Frozen rubric v1.0. SHA-256 recorded in the protocol handoff; any change requires a new version and hash.
**Scope:** Label definitions for independent natural-language evaluation. No model outputs may be shown to annotators.

## Goals

**Reflect:** The primary request is space to express, process, or make sense of an experience or feeling. The desired response is listening, reflection, validation, or exploration, rather than factual explanation or a concrete plan. Requests about what a rule, term, event, or process means are Explain. Requests about what is included, excluded, covered, or in scope are Clarify Scope.

**Plan:** The primary request is an actionable sequence, decision, recommendation, or next step toward an outcome. Understanding information without requesting action is Explain. Determining what is included before acting is Clarify Scope.

**Explain:** The primary request is an explanation, interpretation, definition, or causal account of information or an event. When the central uncertainty is what is included, excluded, permitted, covered, eligible, applicable, or in scope, use Clarify Scope. Do not label every question Explain.

**Clarify Scope:** The primary request is to establish a boundary, applicability, inclusion, exclusion, eligibility, coverage, or extent. Asking why a known rule exists is Explain. Asking what action to take after scope is established is Plan. A request to discuss feelings or experience is Reflect.

## Boundary tests

Apply in order when labels compete:
1. Scope: Is the central unknown whether something is included, excluded, covered, permitted, eligible, applicable, or within bounds? If yes, Clarify Scope.
2. Action: Is the requested output primarily a concrete next step, sequence, or decision? If yes, Plan.
3. Meaning: Is the requested output primarily an explanation, definition, or causal account? If yes, Explain.
4. Processing: Is the requested output primarily listening, emotional/experiential exploration, or making sense of a reaction? If yes, Reflect.

These are decision rules, not keyword rules. Consider the whole utterance and context.

## Transitions

**Turn-1:** First-turn request with no prior request to resolve or replace. Label one of the four goals, ambiguous, or out-of-scope.

**Resolve:** Follow-up adds a missing referent, constraint, preference, or factual detail while preserving the original goal. It does not replace the goal. Use conversation context. Label transition Resolve and retain prior goal as contextual metadata. Do not score Resolve as a new four-way goal prediction.

**Pivot:** Follow-up changes what the user wants done, replacing the earlier goal. Assign the new goal using the four definitions. A Pivot may be implicit and need not contain markers such as “instead” or “actually”. The new intent must be supported by the follow-up in context, not inferred from a topic noun alone.

**Negate:** Follow-up withdraws, cancels, or rejects the earlier request without supplying a replacement goal. Label Negate. Correct policy action is abstain/no-action. If a genuine replacement request is present, label Pivot.

## Ambiguous and out-of-scope quarantine

Use ambiguous when two or more labels remain genuinely defensible after applying the rubric and full context. Use out-of-scope when the item does not fit the defined goals or transitions. Never force a gold label to meet quotas.

Every item adjudicated as genuinely ambiguous must be placed in a separate restricted diagnostic slice named `quarantined_ambiguous.jsonl`. Preserve its opaque item key, model_input, independent labels, adjudicated ambiguity rationale, and relevant task/domain metadata in the restricted slice. Do not place ambiguous items in the primary scored dataset.

Quarantined ambiguous items are excluded from primary four-class recall, macro-F1, coverage denominators, and 5:1 cost scoring. They remain available for a separately reported diagnostic: whether each model abstains on the item under its already-frozen policy, and whether it emits a confident active prediction. Do not tune the abstention threshold using this slice. Report abstention rate and active-prediction rate separately, without treating any one prediction as a definitive correctness label.

Out-of-scope items are separately recorded and excluded from primary metrics and the ambiguous slice unless adjudicated ambiguous. Report counts and reasons.

## Annotation sequence and agreement

Annotators perform two passes:
1. Pass 1: view only `turn_1_text`. Record Turn-1 goal, ambiguous flag, out-of-scope flag, confidence, and rationale. Submit/lock this pass before Turn 2 is revealed.
2. Pass 2: reveal `turn_2_text` and the preceding context. Record transition (Resolve/Pivot/Negate/ambiguous/out-of-scope), pivot goal (only if Pivot; otherwise null), confidence, and rationale. For Resolve, answer: “Could you infer the Turn-1 goal from Turn 2 alone?” Yes/No/Unsure. This is an annotator diagnostic, not a gold label.

Two annotators independently label every candidate, blind to each other's labels, model outputs, and intended cell quotas. Calculate Cohen's kappa separately for transition and goal where applicable. Report raw agreement, per-class agreement, confusion matrices, prevalence, and confidence intervals alongside kappa. Proposed floor: κ ≥ 0.80 for both transition and goal. If missed, clarify rubric, retrain on separate calibration items, and independently relabel affected batch. A third adjudicator, blind to model outputs and initial annotator identities, resolves disagreements or marks ambiguous/out-of-scope. Do not use majority vote to erase genuine ambiguity.

Preserve original labels and adjudication decisions. The κ threshold is a proposed release criterion, not proof of rubric validity. Report sample size and class prevalence.

## Dataset composition context

Turn-1 and Pivot: 15 minimum, 20 preferred per goal × domain cell, 240–320 total.
Resolve and Negate: 30 minimum, 40 preferred per transition × domain cell, 120–160 total.
Combined target: 360–480. Include at least 30% implicit/indirect Pivot forms per Pivot cell and at least 40% multi-clause or syntactically varied examples per task/domain/goal cell.
