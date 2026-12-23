# Ten-phase status (generated)

Built by `scripts/phase_report.py` from 4 campaign report(s); do not edit by hand.
Phases with measured evidence: **6 of 10** (60%).

| Phase | Rating | Measured tracks | Still required |
|---|---:|---|---|
| 1. Self-improvement | 8/10 | quixbugs | none |
| 2. Reasoning | 8/10 | minif2f, proofwriter | none |
| 3. World model | 9/10 | planbench_world | none |
| 4. Learning and memory | 7/10 | clutrr | longmemeval |
| 5. Autonomous research | 9/10 | planbench_research | none |
| 6. Long-horizon planning | 8/10 | planbench_long | none |
| 7. Metacognition | 0/10 | none | mmlu_pro_calibration |
| 8. Hybrid intelligence and tool use | 0/10 | none | bfcl |
| 9. Multimodal reasoning | 0/10 | none | chartqa |
| 10. Independent general evaluation | 0/10 | none | arc_agi_2 |

## 1. Self-improvement: 8/10

- `quixbugs` (campaign-1, claude-haiku-5-5): rated 8, gate not passed, reproducible. A: Solaceo 14/14 vs one_shot 14/14 (+0/-0, p=1.0); B: Solaceo 14/14 vs one_shot 14/14 (+0/-0, p=1.0)
  - pooled evidence below the strong-result bar

## 2. Reasoning: 8/10

- every required benchmark is measured, so sub-track caps no longer apply
- `minif2f` (campaign-3-minif2f, claude-haiku-5-5): rated 7, gate not passed, reproducible. A: Solaceo 48/60 vs direct 36/60 (+13/-1, p=0.001831); B: Solaceo 53/60 vs direct 42/60 (+11/-0, p=0.000977)
  - pooled evidence below the strong-result bar
  - Phase 2 capped at 7 until the formal-mathematics (miniF2F) sub-track is measured
- `proofwriter` (campaign-1, claude-haiku-5-5): rated 7, gate passed, reproducible. A: Solaceo 149/150 vs direct 136/150 (+14/-1, p=0.000977); B: Solaceo 149/150 vs direct 134/150 (+16/-1, p=0.000275)
  - Phase 2 capped at 7 until the formal-mathematics (miniF2F) sub-track is measured

## 3. World model: 9/10

- `planbench_world` (campaign-2, claude-haiku-5-5): rated 9, gate passed, reproducible. A: Solaceo 90/90 vs direct 70/90 (+20/-0, p=2e-06); B: Solaceo 90/90 vs direct 73/90 (+17/-0, p=1.5e-05)
  - phase gate, zero interventions, reproduction or regression checks not all met

## 4. Learning and memory: 7/10

- the plan's longmemeval not yet measured
- `clutrr` (campaign-2c-clutrr, claude-haiku-5-5): rated 7, gate not passed, reproducible. A: Solaceo 124/171 vs reset 109/171 (+27/-12, p=0.023703); B: Solaceo 125/171 vs reset 100/171 (+31/-6, p=4.1e-05)
  - no replicated gain or near-ceiling result with regressions passing

## 5. Autonomous research: 9/10

- `planbench_research` (campaign-2, claude-haiku-5-5): rated 9, gate passed, reproducible. A: Solaceo 78/90 vs research[incumbent] 51/90 (+27/-0, p=0.0); B: Solaceo 82/90 vs research[incumbent] 60/90 (+22/-0, p=0.0)
  - phase gate, zero interventions, reproduction or regression checks not all met

## 6. Long-horizon planning: 8/10

- `planbench_long` (campaign-2, claude-haiku-5-5): rated 8, gate not passed, reproducible. A: Solaceo 99/120 vs fixed_planner 92/120 (+27/-20, p=0.381693); B: Solaceo 103/120 vs fixed_planner 90/120 (+29/-16, p=0.072454)
  - pooled evidence below the strong-result bar

## 7. Metacognition: 0/10

- no paid, completed track yet: built-but-unmeasured scores 0

## 8. Hybrid intelligence and tool use: 0/10

- no paid, completed track yet: built-but-unmeasured scores 0

## 9. Multimodal reasoning: 0/10

- no paid, completed track yet: built-but-unmeasured scores 0

## 10. Independent general evaluation: 0/10

- no paid, completed track yet: built-but-unmeasured scores 0

