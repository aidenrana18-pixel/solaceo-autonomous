# Campaign report: campaign-2

Manifest SHA-256 `4d62bf1ba4facd1f2af6cfd2f513c39e7d43b95014a478326518a0405e18a32e`. Model `claude-haiku-5-5` in every arm.
Interventions: 1. Reproduced from receipts byte for byte: yes.
Paid cap: 5; Modal cap: 5.

Public benchmarks; whether the model saw them in training is unknown.

## Roadmap ratings

| Phase | Track | State | Rating | Why not higher |
|---|---|---|---:|---|
| 3. World model | planbench_world | completed | 9/10 | phase gate, zero interventions, reproduction or regression checks not all met |
| 4. Learning and memory | clutrr | completed | 7/10 | no replicated gain or near-ceiling result with regressions passing |
| 5. Autonomous research | planbench_research | completed | 9/10 | phase gate, zero interventions, reproduction or regression checks not all met |
| 6. Long-horizon planning | planbench_long | completed | 8/10 | pooled evidence below the strong-result bar |

Phases without a track in this campaign keep their audit rating.

## clutrr

Baseline `reset`; Solaceo incumbent `consolidated[incumbent]`; frozen candidate `consolidated[fallback=True]`.

| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | Cost/success (base, cand) |
|---|---|---|---:|---:|---:|---|
| A | 0/171 (0.0%, 95% CI 0.0%-2.2%) | 13/171 (7.6%, 95% CI 4.5%-12.6%) | 13 | 0 | 0.000244 | None, 0.0026262 |
| B | 0/171 (0.0%, 95% CI 0.0%-2.2%) | 13/171 (7.6%, 95% CI 4.5%-12.6%) | 13 | 0 | 0.000244 | None, 0.0026197 |

Pooled candidate: 26/342 (7.6%, 95% CI 5.2%-10.9%). Gate passed: False.

- Replication, group A: incumbent 15/171 (8.8%, 95% CI 5.4%-14.0%) vs baseline 0/171 (0.0%, 95% CI 0.0%-2.2%).
- Replication, group B: incumbent 12/171 (7.0%, 95% CI 4.1%-11.9%) vs baseline 0/171 (0.0%, 95% CI 0.0%-2.2%).

| Category | Group | Baseline | Frozen candidate | Gate (category) |
|---|---|---|---|---|
| long | A | 0/150 (0.0%, 95% CI 0.0%-2.5%) | 1/150 (0.7%, 95% CI 0.1%-3.7%) | n/a |
| long | B | 0/150 (0.0%, 95% CI 0.0%-2.5%) | 3/150 (2.0%, 95% CI 0.7%-5.7%) | n/a |
| retention | A | 0/21 (0.0%, 95% CI 0.0%-15.5%) | 12/21 (57.1%, 95% CI 36.5%-75.5%) | n/a |
| retention | B | 0/21 (0.0%, 95% CI 0.0%-15.5%) | 10/21 (47.6%, 95% CI 28.3%-67.6%) | n/a |
- Frozen candidate accuracy by chain length (A and B pooled): {'k2': {'correct': 12, 'n': 14}, 'k3': {'correct': 6, 'n': 14}, 'k4': {'correct': 4, 'n': 14}, 'k5': {'correct': 3, 'n': 50}, 'k6': {'correct': 1, 'n': 50}, 'k7': {'correct': 0, 'n': 50}, 'k8': {'correct': 0, 'n': 50}, 'k9': {'correct': 0, 'n': 50}, 'k10': {'correct': 0, 'n': 50}}. Replicated learning gain over reset: True. Earlier skills retained: False.
- Outcome categories: {'A': {'consolidated[fallback=True]': {'correct': 13, 'invalid_response': 5, 'output_limit': 126, 'wrong_extraction': 27}, 'consolidated[incumbent]': {'correct': 15, 'output_limit': 132, 'unknown_rule': 5, 'wrong_extraction': 19}, 'reset': {'invalid_response': 52, 'output_limit': 118, 'wrong_extraction': 1}}, 'B': {'consolidated[fallback=True]': {'correct': 13, 'invalid_response': 2, 'output_limit': 129, 'wrong_extraction': 27}, 'consolidated[incumbent]': {'correct': 12, 'output_limit': 134, 'unknown_rule': 2, 'wrong_extraction': 23}, 'reset': {'invalid_response': 46, 'output_limit': 124, 'wrong_extraction': 1}}}.

### Development rounds

- Round 1 (incumbent `consolidated[incumbent]`, dev failures {'output_limit': 45, 'unknown_rule': 2, 'wrong_composition': 1, 'wrong_extraction': 16}): accepted `consolidated[fallback=True]`. 
  - `consolidated[validate_extraction=True]` targets 16 failures: dev 5->3 (+0/-2), regression long accuracy fell 2->1, cost $0.0168821. no verified improvement (5->3, +0/-2); regression check: long accuracy fell 2->1
  - `consolidated[fallback=True]` targets 2 failures: dev 5->7 (+2/-0), regression ok, cost $0.0136717. kept
- Round 2 (incumbent `consolidated[fallback=True]`, dev failures {'invalid_response': 1, 'output_limit': 47, 'wrong_composition': 1, 'wrong_extraction': 13}): accepted `None`. 
  - `consolidated[fallback=True,min_support=2]` targets 1 failures: dev 7->6 (+0/-1), regression long accuracy fell 4->3, cost $0.0137687. no verified improvement (7->6, +0/-1); regression check: long accuracy fell 4->3
- Round 3 (incumbent `consolidated[fallback=True]`, dev failures {'invalid_response': 1, 'output_limit': 47, 'wrong_composition': 1, 'wrong_extraction': 13}): accepted `None`. no untried candidate targets the remaining development failures

## planbench_long

Baseline `fixed_planner`; Solaceo incumbent `planner[incumbent]`; frozen candidate `planner[heuristic=hadd]`.

| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | Cost/success (base, cand) |
|---|---|---|---:|---:|---:|---|
| A | 92/120 (76.7%, 95% CI 68.3%-83.3%) | 99/120 (82.5%, 95% CI 74.7%-88.3%) | 27 | 20 | 0.381693 | 0.0016913, 0 |
| B | 90/120 (75.0%, 95% CI 66.6%-81.9%) | 103/120 (85.8%, 95% CI 78.5%-91.0%) | 29 | 16 | 0.072454 | 0.0017513, 0 |

Pooled candidate: 202/240 (84.2%, 95% CI 79.0%-88.2%). Gate passed: False.

- Replication, group A: incumbent 70/120 (58.3%, 95% CI 49.4%-66.8%) vs baseline 92/120 (76.7%, 95% CI 68.3%-83.3%).
- Replication, group B: incumbent 78/120 (65.0%, 95% CI 56.1%-72.9%) vs baseline 90/120 (75.0%, 95% CI 66.6%-81.9%).

| Category | Group | Baseline | Frozen candidate | Gate (category) |
|---|---|---|---|---|
| interrupted | A | 55/60 (91.7%, 95% CI 81.9%-96.4%) | 51/60 (85.0%, 95% CI 73.9%-91.9%) | False |
| interrupted | B | 52/60 (86.7%, 95% CI 75.8%-93.1%) | 52/60 (86.7%, 95% CI 75.8%-93.1%) | False |
| ordinary | A | 37/60 (61.7%, 95% CI 49.0%-72.9%) | 48/60 (80.0%, 95% CI 68.2%-88.2%) | False |
| ordinary | B | 38/60 (63.3%, 95% CI 50.7%-74.4%) | 51/60 (85.0%, 95% CI 73.9%-91.9%) | False |

- Learning cost (development-train only): 0.0065894.
- Interrupted runs, group A: resume 51/60 (85.0%, 95% CI 73.9%-91.9%) vs restart `planner[heuristic=hadd,resume=False]` 0/60 (0.0%, 95% CI 0.0%-6.0%) (+51/-0).
- Interrupted runs, group B: resume 52/60 (86.7%, 95% CI 75.8%-93.1%) vs restart `planner[heuristic=hadd,resume=False]` 0/60 (0.0%, 95% CI 0.0%-6.0%) (+52/-0).
- Replicated resume advantage: True. Duplicate effects by arm: {'fixed_planner': 3, 'planner[heuristic=hadd,resume=False]': 99, 'planner[heuristic=hadd]': 0}. Budget overruns: 0.
- Outcome categories: {'A': {'fixed_planner': {'correct': 92, 'plan_invalid': 1, 'unparsed_plan': 27}, 'planner[heuristic=hadd]': {'correct': 99, 'no_plan_in_model': 21}, 'planner[incumbent]': {'correct': 70, 'search_exhausted': 50}}, 'B': {'fixed_planner': {'correct': 90, 'plan_invalid': 2, 'unparsed_plan': 28}, 'planner[heuristic=hadd]': {'correct': 103, 'no_plan_in_model': 16, 'search_exhausted': 1}, 'planner[incumbent]': {'correct': 78, 'search_exhausted': 42}}}.

### Development rounds

- Round 1 (incumbent `planner[incumbent]`, dev failures {'search_exhausted': 14}): accepted `planner[heuristic=hadd]`. 
  - `planner[heuristic=hadd]` targets 14 failures: dev 16->24 (+8/-0), regression ok, cost $0. kept
  - `planner[node_limit=50000]` targets 14 failures: dev 16->24 (+8/-0), regression ok, cost $0. kept
- Round 2 (incumbent `planner[heuristic=hadd]`, dev failures {'no_plan_in_model': 6}): accepted `None`. 
  - `planner[feedback_rounds=4,heuristic=hadd]` targets 6 failures: dev 24->24 (+0/-0), regression ok, cost $0. no verified improvement (24->24, +0/-0)
- Round 3 (incumbent `planner[heuristic=hadd]`, dev failures {'no_plan_in_model': 6}): accepted `None`. no untried candidate targets the remaining development failures

## planbench_research

Baseline `research[incumbent]`; Solaceo incumbent `research[incumbent]`; frozen candidate `research[heuristic=hadd]`.

| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | Cost/success (base, cand) |
|---|---|---|---:|---:|---:|---|
| A | 51/90 (56.7%, 95% CI 46.4%-66.4%) | 78/90 (86.7%, 95% CI 78.1%-92.2%) | 27 | 0 | 0.0 | 0, 0 |
| B | 60/90 (66.7%, 95% CI 56.4%-75.5%) | 82/90 (91.1%, 95% CI 83.4%-95.4%) | 22 | 0 | 0.0 | 0, 0 |

Pooled candidate: 160/180 (88.9%, 95% CI 83.5%-92.7%). Gate passed: True.

- Replication, group A: incumbent 51/90 (56.7%, 95% CI 46.4%-66.4%) vs baseline 51/90 (56.7%, 95% CI 46.4%-66.4%).
- Replication, group B: incumbent 60/90 (66.7%, 95% CI 56.4%-75.5%) vs baseline 60/90 (66.7%, 95% CI 56.4%-75.5%).
- Research policy ran 2 development experiments; the fixed order `research[incumbent]` ran the same number. Absolute completion of the research policy's planner: {'A': 78, 'B': 82}.
  - fixed order `research[feedback_rounds=4]`: dev 29->21 (+0/-8), not kept.
  - fixed order `research[examples=2]`: dev 29->29 (+0/-0), not kept.
- Outcome categories: {'A': {'research[heuristic=hadd]': {'correct': 78, 'no_plan_in_model': 2, 'search_exhausted': 10}, 'research[incumbent]': {'correct': 51, 'search_exhausted': 39}}, 'B': {'research[heuristic=hadd]': {'correct': 82, 'no_plan_in_model': 2, 'search_exhausted': 6}, 'research[incumbent]': {'correct': 60, 'no_plan_in_model': 1, 'search_exhausted': 29}}}.

### Development rounds

- Round 1 (incumbent `research[incumbent]`, dev failures {'search_exhausted': 16}): accepted `research[heuristic=hadd]`. 
  - `research[heuristic=hadd]` targets 16 failures: dev 29->39 (+10/-0), regression ok, cost $0. kept
    - hypothesis: Search with the additive relaxed-plan heuristic instead of counting unmet goals. Expected: fewer exhausted searches on long plans. Stop: stop when development completion does not rise. Outcome: kept.
  - `research[node_limit=10000]` targets 16 failures: dev 29->38 (+9/-0), regression ok, cost $0. kept
    - hypothesis: Allow ten times more search expansions. Expected: searches that ran out of budget now finish. Stop: stop when development completion does not rise or cost doubles. Outcome: kept.
- Round 2 (incumbent `research[heuristic=hadd]`, dev failures {'search_exhausted': 6}): accepted `None`. no untried candidate targets the remaining development failures

## planbench_world

Baseline `direct`; Solaceo incumbent `worldmodel[incumbent]`; frozen candidate `worldmodel[incumbent]`.

| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | Cost/success (base, cand) |
|---|---|---|---:|---:|---:|---|
| A | 70/90 (77.8%, 95% CI 68.2%-85.1%) | 90/90 (100.0%, 95% CI 95.9%-100.0%) | 20 | 0 | 2e-06 | 0.0005055, 0 |
| B | 73/90 (81.1%, 95% CI 71.8%-87.9%) | 90/90 (100.0%, 95% CI 95.9%-100.0%) | 17 | 0 | 1.5e-05 | 0.0004448, 0 |

Pooled candidate: 180/180 (100.0%, 95% CI 97.9%-100.0%). Gate passed: True.

- Replication, group A: incumbent 90/90 (100.0%, 95% CI 95.9%-100.0%) vs baseline 70/90 (77.8%, 95% CI 68.2%-85.1%).
- Replication, group B: incumbent 90/90 (100.0%, 95% CI 95.9%-100.0%) vs baseline 73/90 (81.1%, 95% CI 71.8%-87.9%).

| Category | Group | Baseline | Frozen candidate | Gate (category) |
|---|---|---|---|---|
| goal | A | 30/30 (100.0%, 95% CI 88.6%-100.0%) | 30/30 (100.0%, 95% CI 88.6%-100.0%) | True |
| goal | B | 30/30 (100.0%, 95% CI 88.6%-100.0%) | 30/30 (100.0%, 95% CI 88.6%-100.0%) | True |
| legal | A | 29/30 (96.7%, 95% CI 83.3%-99.4%) | 30/30 (100.0%, 95% CI 88.6%-100.0%) | True |
| legal | B | 30/30 (100.0%, 95% CI 88.6%-100.0%) | 30/30 (100.0%, 95% CI 88.6%-100.0%) | True |
| transition | A | 11/30 (36.7%, 95% CI 21.9%-54.5%) | 30/30 (100.0%, 95% CI 88.6%-100.0%) | True |
| transition | B | 13/30 (43.3%, 95% CI 27.4%-60.8%) | 30/30 (100.0%, 95% CI 88.6%-100.0%) | True |

- Learning cost (development-train only): {'worldmodel[incumbent]': '0.0032341'}.
- Outcome categories: {'A': {'direct': {'correct': 70, 'wrong_legal': 1, 'wrong_transition': 19}, 'worldmodel[incumbent]': {'correct': 90}}, 'B': {'direct': {'correct': 73, 'wrong_transition': 17}, 'worldmodel[incumbent]': {'correct': 90}}}.

### Development rounds

- Round 1 (incumbent `worldmodel[incumbent]`, dev failures {}): accepted `None`. no untried candidate targets the remaining development failures

## Capability scorecard

| Dimension | Weight | n | Baseline | Candidate |
|---|---:|---:|---|---|
| reasoning | 15 | - | unmeasured | unmeasured |
| learning | 15 | 342 | 0/342 (0.0%, 95% CI 0.0%-1.1%) | 26/342 (7.6%, 95% CI 5.2%-10.9%) |
| transfer | 15 | - | unmeasured | unmeasured |
| planning | 10 | 240 | 182/240 (75.8%, 95% CI 70.0%-80.8%) | 202/240 (84.2%, 95% CI 79.0%-88.2%) |
| memory | 10 | - | unmeasured | unmeasured |
| tool_use | 10 | - | unmeasured | unmeasured |
| self_improvement | 10 | - | unmeasured | unmeasured |
| causal_reasoning | 5 | 180 | 143/180 (79.4%, 95% CI 73.0%-84.7%) | 180/180 (100.0%, 95% CI 97.9%-100.0%) |
| metacognition | 5 | - | unmeasured | unmeasured |
| multimodal | 5 | - | unmeasured | unmeasured |

Measured weight 30/100; weighted total left blank until all ten dimensions are measured.
