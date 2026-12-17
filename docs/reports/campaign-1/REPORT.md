# Campaign report: campaign-1

Manifest SHA-256 `49970648288cef53776c07b3f8fae1fa22ef69b23c0d25b4fdfee6a337ee8a8f`. Model `claude-haiku-5-5` in every arm.
Interventions: 0. Reproduced from receipts byte for byte: yes.
Paid cap: 5; Modal cap: 5.

Public benchmarks; whether the model saw them in training is unknown.

## Roadmap ratings

| Phase | Track | State | Rating | Why not higher |
|---|---|---|---:|---|
| 1. Self-improvement | quixbugs | completed | 8/10 | pooled evidence below the strong-result bar |
| 2. Reasoning | proofwriter | completed | 8/10 (amended 18 Dec 2026; published 7/10) | Published cap of 7 lifted after miniF2F was measured; formal maths is below the 95% target (see `docs/reports/PHASE2_RATING_2026-12-18.md`) |

Phases without a track in this campaign keep their audit rating.

Amendment, 18 Dec 2026: the Phase 2 row was edited by hand after publication on Aiden's confirmation. The rest of this file, and `campaign_report.json`, are as generated from receipts.

## proofwriter

Baseline `direct`; Solaceo incumbent `solaceo[incumbent]`; frozen candidate `solaceo[coverage_check]`.

| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | Cost/success (base, cand) |
|---|---|---|---:|---:|---:|---|
| A | 136/150 (90.7%, 95% CI 84.9%-94.4%) | 149/150 (99.3%, 95% CI 96.3%-99.9%) | 14 | 1 | 0.000977 | 0.0001939, 0.0004189 |
| B | 134/150 (89.3%, 95% CI 83.4%-93.3%) | 149/150 (99.3%, 95% CI 96.3%-99.9%) | 16 | 1 | 0.000275 | 0.0002005, 0.0004066 |

Pooled candidate: 298/300 (99.3%, 95% CI 97.6%-99.8%). Gate passed: True.

- Replication, group A: incumbent 149/150 (99.3%, 95% CI 96.3%-99.9%) vs baseline 136/150 (90.7%, 95% CI 84.9%-94.4%).
- Replication, group B: incumbent 149/150 (99.3%, 95% CI 96.3%-99.9%) vs baseline 134/150 (89.3%, 95% CI 83.4%-93.3%).
- Failure families of the frozen candidate: {'translation': {'A': 1, 'B': 0}, 'proof_not_run': {'A': 0, 'B': 1}, 'solver': {'A': 0, 'B': 0}}.
- Outcome categories: {'A': {'direct': {'correct': 136, 'wrong_answer': 14}, 'solaceo[coverage_check]': {'correct': 149, 'translation_failure': 1}, 'solaceo[incumbent]': {'correct': 149, 'translation_failure': 1}}, 'B': {'direct': {'correct': 134, 'wrong_answer': 16}, 'solaceo[coverage_check]': {'correct': 149, 'formalization_invalid': 1}, 'solaceo[incumbent]': {'correct': 149, 'translation_failure': 1}}}.

### Development rounds

- Round 1 (incumbent `solaceo[incumbent]`, dev failures {'translation_failure': 1}): accepted `solaceo[coverage_check]`.
  - `solaceo[vocabulary]` targets 1 failures: dev 59->60 (+1/-0), regression ok, cost $0.0260212. kept
  - `solaceo[coverage_check]` targets 1 failures: dev 59->60 (+1/-0), regression ok, cost $0.0237188. kept
- Round 2 (incumbent `solaceo[coverage_check]`, dev failures {}): accepted `None`. no untried candidate targets the remaining development failures

## quixbugs

Baseline `one_shot`; Solaceo incumbent `loop[incumbent]`; frozen candidate `loop[incumbent]`.

| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | Cost/success (base, cand) |
|---|---|---|---:|---:|---:|---|
| A | 14/14 (100.0%, 95% CI 78.5%-100.0%) | 14/14 (100.0%, 95% CI 78.5%-100.0%) | 0 | 0 | 1.0 | 0.0005725, 0.0005847 |
| B | 14/14 (100.0%, 95% CI 78.5%-100.0%) | 14/14 (100.0%, 95% CI 78.5%-100.0%) | 0 | 0 | 1.0 | 0.0004361, 0.0004804 |

Pooled candidate: 28/28 (100.0%, 95% CI 87.9%-100.0%). Gate passed: False.

- Replication, group A: incumbent 14/14 (100.0%, 95% CI 78.5%-100.0%) vs baseline 14/14 (100.0%, 95% CI 78.5%-100.0%).
- Replication, group B: incumbent 14/14 (100.0%, 95% CI 78.5%-100.0%) vs baseline 14/14 (100.0%, 95% CI 78.5%-100.0%).
- Every loop receipt records identified failures, drafts and measurements: True.
- Outcome categories: {'A': {'loop[incumbent]': {'correct': 14}, 'one_shot': {'correct': 14}}, 'B': {'loop[incumbent]': {'correct': 14}, 'one_shot': {'correct': 14}}}.

### Development rounds

- Round 1 (incumbent `loop[incumbent]`, dev failures {}): accepted `None`. no untried candidate targets the remaining development failures

## Capability scorecard

| Dimension | Weight | n | Baseline | Candidate |
|---|---:|---:|---|---|
| reasoning | 15 | 300 | 270/300 (90.0%, 95% CI 86.1%-92.9%) | 298/300 (99.3%, 95% CI 97.6%-99.8%) |
| learning | 15 | - | unmeasured | unmeasured |
| transfer | 15 | - | unmeasured | unmeasured |
| planning | 10 | - | unmeasured | unmeasured |
| memory | 10 | - | unmeasured | unmeasured |
| tool_use | 10 | - | unmeasured | unmeasured |
| self_improvement | 10 | 28 | 28/28 (100.0%, 95% CI 87.9%-100.0%) | 28/28 (100.0%, 95% CI 87.9%-100.0%) |
| causal_reasoning | 5 | - | unmeasured | unmeasured |
| metacognition | 5 | - | unmeasured | unmeasured |
| multimodal | 5 | - | unmeasured | unmeasured |

Measured weight 25/100; weighted total left blank until all ten dimensions are measured.
