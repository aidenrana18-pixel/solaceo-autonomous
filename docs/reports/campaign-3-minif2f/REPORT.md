# Campaign report: campaign-3-minif2f

Manifest SHA-256 `f65e3b8bdacb029c6d1c70a8289345c05bafcc111a5e9f01109b46fd0643ab90`. Model `claude-haiku-5-5` in every arm.
Interventions: 1. Reproduced from receipts byte for byte: yes.
Paid cap: 3; Modal cap: 3.

Public benchmarks; whether the model saw them in training is unknown.

## Roadmap ratings

| Phase | Track | State | Rating | Why not higher |
|---|---|---|---:|---|
| 2. Reasoning | minif2f | completed | 7/10 | pooled evidence below the strong-result bar; Phase 2 capped at 7 until the formal-mathematics (miniF2F) sub-track is measured |

Phases without a track in this campaign keep their audit rating.

## minif2f

Baseline `direct`; Solaceo incumbent `lean[incumbent]`; frozen candidate `lean[feedback=True,retries=3]`.

| Group | Baseline | Frozen candidate | Candidate-only | Baseline-only | McNemar p | Cost/success (base, cand) |
|---|---|---|---:|---:|---:|---|
| A | 36/60 (60.0%, 95% CI 47.4%-71.4%) | 48/60 (80.0%, 95% CI 68.2%-88.2%) | 13 | 1 | 0.001831 | 0.0026176, 0.0050478 |
| B | 42/60 (70.0%, 95% CI 57.5%-80.1%) | 53/60 (88.3%, 95% CI 77.8%-94.2%) | 11 | 0 | 0.000977 | 0.0014883, 0.0027434 |

Pooled candidate: 101/120 (84.2%, 95% CI 76.6%-89.6%). Gate passed: False.

- Replication, group A: incumbent 46/60 (76.7%, 95% CI 64.6%-85.6%) vs baseline 36/60 (60.0%, 95% CI 47.4%-71.4%).
- Replication, group B: incumbent 49/60 (81.7%, 95% CI 70.1%-89.4%) vs baseline 42/60 (70.0%, 95% CI 57.5%-80.1%).
- Outcome categories: {'A': {'direct': {'correct': 36, 'no_proof': 2, 'rejected': 22}, 'lean[feedback=True,retries=3]': {'correct': 48, 'no_proof': 2, 'rejected': 10}, 'lean[incumbent]': {'correct': 46, 'no_proof': 2, 'rejected': 12}}, 'B': {'direct': {'correct': 42, 'rejected': 18}, 'lean[feedback=True,retries=3]': {'correct': 53, 'rejected': 7}, 'lean[incumbent]': {'correct': 49, 'rejected': 11}}}.

### Development rounds

- Round 1 (incumbent `lean[incumbent]`, dev failures {'rejected': 6}): accepted `lean[feedback=True]`. 
  - `lean[portfolio=True]` targets 6 failures: dev 18->19 (+2/-1), regression ok, cost $0.0682381. kept
  - `lean[feedback=True]` targets 6 failures: dev 18->19 (+3/-2), regression ok, cost $0.0539523. kept
- Round 2 (incumbent `lean[feedback=True]`, dev failures {'rejected': 5}): accepted `lean[feedback=True,retries=3]`. 
  - `lean[feedback=True,retries=3]` targets 5 failures: dev 19->21 (+3/-1), regression ok, cost $0.0733435. kept
- Round 3 (incumbent `lean[feedback=True,retries=3]`, dev failures {'rejected': 2, 'timeout': 1}): accepted `None`. no untried candidate targets the remaining development failures

## Capability scorecard

| Dimension | Weight | n | Baseline | Candidate |
|---|---:|---:|---|---|
| reasoning | 15 | 120 | 78/120 (65.0%, 95% CI 56.1%-72.9%) | 101/120 (84.2%, 95% CI 76.6%-89.6%) |
| learning | 15 | - | unmeasured | unmeasured |
| transfer | 15 | - | unmeasured | unmeasured |
| planning | 10 | - | unmeasured | unmeasured |
| memory | 10 | - | unmeasured | unmeasured |
| tool_use | 10 | - | unmeasured | unmeasured |
| self_improvement | 10 | - | unmeasured | unmeasured |
| causal_reasoning | 5 | - | unmeasured | unmeasured |
| metacognition | 5 | - | unmeasured | unmeasured |
| multimodal | 5 | - | unmeasured | unmeasured |

Measured weight 15/100; weighted total left blank until all ten dimensions are measured.
