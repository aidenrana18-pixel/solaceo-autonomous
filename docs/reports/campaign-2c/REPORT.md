# Campaign report: campaign-2c-clutrr

Manifest SHA-256 `8230af5ccb4899da637acd983a36f0df64f3db8d5e19d4ff46888b203983710c`. Model `claude-haiku-5-5` in every arm.
Interventions: 0. Reproduced from receipts byte for byte: yes.
Paid cap: 2; Modal cap: 1.

Public benchmarks; whether the model saw them in training is unknown.

## Roadmap ratings

| Phase | Track | State | Rating | Why not higher |
|---|---|---|---:|---|
| 4. Learning and memory | clutrr | completed | 7/10 | no replicated gain or near-ceiling result with regressions passing |

Phases without a track in this campaign keep their audit rating.

## clutrr

Baseline `reset`; Solaceo incumbent `consolidated[incumbent]`; frozen candidate `consolidated[incumbent]`.

| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | Cost/success (base, cand) |
|---|---|---|---:|---:|---:|---|
| A | 109/171 (63.7%, 95% CI 56.3%-70.6%) | 124/171 (72.5%, 95% CI 65.4%-78.7%) | 27 | 12 | 0.023703 | 0.000943, 0.0004662 |
| B | 100/171 (58.5%, 95% CI 51.0%-65.6%) | 125/171 (73.1%, 95% CI 66.0%-79.2%) | 31 | 6 | 4.1e-05 | 0.0009813, 0.0004568 |

Pooled candidate: 249/342 (72.8%, 95% CI 67.9%-77.2%). Gate passed: False.

- Replication, group A: incumbent 124/171 (72.5%, 95% CI 65.4%-78.7%) vs baseline 109/171 (63.7%, 95% CI 56.3%-70.6%).
- Replication, group B: incumbent 125/171 (73.1%, 95% CI 66.0%-79.2%) vs baseline 100/171 (58.5%, 95% CI 51.0%-65.6%).

| Category | Group | Baseline | Frozen candidate | Gate (category) |
|---|---|---|---|---|
| long | A | 97/150 (64.7%, 95% CI 56.7%-71.9%) | 109/150 (72.7%, 95% CI 65.0%-79.2%) | n/a |
| long | B | 88/150 (58.7%, 95% CI 50.7%-66.2%) | 110/150 (73.3%, 95% CI 65.7%-79.8%) | n/a |
| retention | A | 12/21 (57.1%, 95% CI 36.5%-75.5%) | 15/21 (71.4%, 95% CI 50.0%-86.2%) | n/a |
| retention | B | 12/21 (57.1%, 95% CI 36.5%-75.5%) | 15/21 (71.4%, 95% CI 50.0%-86.2%) | n/a |
- Frozen candidate accuracy by chain length (A and B pooled): {'k2': {'correct': 12, 'n': 14}, 'k3': {'correct': 10, 'n': 14}, 'k4': {'correct': 8, 'n': 14}, 'k5': {'correct': 41, 'n': 50}, 'k6': {'correct': 41, 'n': 50}, 'k7': {'correct': 33, 'n': 50}, 'k8': {'correct': 34, 'n': 50}, 'k9': {'correct': 35, 'n': 50}, 'k10': {'correct': 35, 'n': 50}}. Replicated learning gain over reset: True. Earlier skills retained: False.
- Outcome categories: {'A': {'consolidated[incumbent]': {'correct': 124, 'invalid_response': 4, 'output_limit': 1, 'unknown_rule': 31, 'wrong_composition': 1, 'wrong_extraction': 10}, 'reset': {'correct': 109, 'invalid_response': 4, 'output_limit': 25, 'wrong_composition': 7, 'wrong_extraction': 26}}, 'B': {'consolidated[incumbent]': {'correct': 125, 'invalid_response': 5, 'output_limit': 4, 'unknown_rule': 25, 'wrong_extraction': 12}, 'reset': {'correct': 100, 'invalid_response': 6, 'output_limit': 27, 'wrong_composition': 8, 'wrong_extraction': 30}}}.

### Development rounds

- Round 1 (incumbent `consolidated[incumbent]`, dev failures {'invalid_response': 2, 'output_limit': 2, 'unknown_rule': 9, 'wrong_composition': 1, 'wrong_extraction': 5}): accepted `None`. 
  - `consolidated[fallback=True]` targets 9 failures: dev 50->16 (+1/-35), regression long accuracy fell 43->9, cost $0.0891474. no verified improvement (50->16, +1/-35); regression check: long accuracy fell 43->9
  - `consolidated[validate_extraction=True]` targets 7 failures: dev 50->0 (+0/-50), regression long accuracy fell 43->0, cost $0.1234648. no verified improvement (50->0, +0/-50); regression check: long accuracy fell 43->0
- Round 2 (incumbent `consolidated[incumbent]`, dev failures {'invalid_response': 2, 'output_limit': 2, 'unknown_rule': 9, 'wrong_composition': 1, 'wrong_extraction': 5}): accepted `None`. 
  - `consolidated[min_support=2]` targets 1 failures: dev 50->0 (+0/-50), regression long accuracy fell 43->0, cost $0.1234648. no verified improvement (50->0, +0/-50); regression check: long accuracy fell 43->0
- Round 3 (incumbent `consolidated[incumbent]`, dev failures {'invalid_response': 2, 'output_limit': 2, 'unknown_rule': 9, 'wrong_composition': 1, 'wrong_extraction': 5}): accepted `None`. no untried candidate targets the remaining development failures

## Capability scorecard

| Dimension | Weight | n | Baseline | Candidate |
|---|---:|---:|---|---|
| reasoning | 15 | - | unmeasured | unmeasured |
| learning | 15 | 342 | 209/342 (61.1%, 95% CI 55.8%-66.1%) | 249/342 (72.8%, 95% CI 67.9%-77.2%) |
| transfer | 15 | - | unmeasured | unmeasured |
| planning | 10 | - | unmeasured | unmeasured |
| memory | 10 | - | unmeasured | unmeasured |
| tool_use | 10 | - | unmeasured | unmeasured |
| self_improvement | 10 | - | unmeasured | unmeasured |
| causal_reasoning | 5 | - | unmeasured | unmeasured |
| metacognition | 5 | - | unmeasured | unmeasured |
| multimodal | 5 | - | unmeasured | unmeasured |

Measured weight 15/100; weighted total left blank until all ten dimensions are measured.
