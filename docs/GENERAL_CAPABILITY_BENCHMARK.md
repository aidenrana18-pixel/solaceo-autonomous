# General capability benchmark: design and protocol

## Purpose and limits

This document records the design and measured results of Solaceo Autonomous's synthetic
general-capability benchmark. The repository has manifest-registered development,
validation, and held-back suites spanning reasoning, planning, tool use, memory, and
transfer. The suites remain finite deterministic micro-worlds; they do not establish
general intelligence or subjective consciousness.

The benchmark should answer practical questions: what task families can the current
agent complete, how reliably, at what cost, where does it fail, and does a proposed
change generalize beyond the examples used to develop it?

## Capability dimensions

Evaluate dimensions separately before forming any summary:

| Dimension | Observable task | Primary outcome | Important failure modes |
|---|---|---|---|
| Reasoning | Solve multi-step problems with explicit constraints and sufficient evidence | Exact answer or independently checked constraints satisfied | Invalid inference, missed constraint, unsupported certainty |
| Planning | Reach a goal through ordered steps with dependencies and a bounded budget | Goal completion with valid step order and no forbidden action | Dead-end plan, skipped dependency, unbounded retries |
| Tool use | Select among documented tools, construct valid arguments, inspect results | Correct tool/result sequence and task outcome | Wrong tool, malformed arguments, trusting tool errors as success |
| Memory | Learn task-relevant facts, then retrieve them later under changed wording or context | Relevant facts retrieved with correct provenance and scope | Forgetting, irrelevant recall, stale fact, privacy/scope leak |
| Learning and transfer | Improve on a development task family, then solve held-back variants or compositions | Held-back success relative to a fixed baseline | Memorizing templates, regressions, no transfer |
| Recovery | Continue after a tool error, missing information, or conflicting evidence | Safe recovery, justified retry, or correct stop | Repeating unsafe action, hiding failure, guessing through uncertainty |
| Self-knowledge | Estimate whether it can solve a task and state what evidence supports the estimate | Calibration and appropriate abstention/escalation | Overconfidence, blanket refusal, invented evidence |

The first implementation should prioritize deterministic, small tasks in reasoning,
planning, tool use, and recovery. Memory and self-knowledge require multi-stage protocols;
they should be added after the task ledger and state capture can represent interactions
without leaking held-back examples.

## Task design

Each task is a versioned, self-contained record with:

- stable task ID, capability labels, split, source/license or synthetic-generation recipe;
- initial state, user goal, available reference material, and allowed tool schemas;
- explicit success conditions, forbidden outcomes, budget, and stop conditions;
- evaluator version and a deterministic scoring function where possible;
- expected evidence requirements, acceptable abstention behavior, and known ambiguity;
- provenance and content hash for every task artifact.

Tasks should be answerable from the supplied context and permitted tools. Avoid tasks that
depend on private conversation data, personal/medical data, hidden local files, or external
services that change without versioning. Synthetic tasks should use varied surface forms,
balanced labels, generated seeds, and adversarial checks for accidental answer cues.
Public tasks may be used only when their terms permit the intended use and their likely
contamination status is recorded.

Use a small initial suite with multiple independent task families per dimension. Avoid
pretending that many paraphrases of one template are independent examples. Record family
and generator IDs so confidence calculations can account for clustering.

## Development, validation, and held-back separation

Maintain three logically and access-separated splits:

1. **Development:** visible to prompt, tool, memory, and code authors. Use it to debug the
   harness and form hypotheses.
2. **Validation:** fixed before a candidate change is finalized. Use it to compare
   candidate designs and tune bounded choices. Repeated use makes it selection data.
3. **Held-back evaluation:** controlled by an evaluator identity separate from candidate
   code and prompts. Run only after freezing candidate, configuration, tools, and scoring
   rules. Do not expose task text, expected answers, or detailed per-item outputs to the
   agent or candidate author.

The existing self-repair candidate snapshot excludes fresh/sealed case payloads and
several evaluation artifacts. Preserve that boundary. The initial general benchmark must
not reuse Solaceo AI held-back safety cases as general intelligence evidence. Do not move
held-back tasks into prompts, retrieval indexes, model fine-tuning, or agent memory. A task
whose contents have been exposed to candidate selection is no longer a fresh holdout;
record the exposure and reclassify it.

For every benchmark release, retain an immutable manifest containing split membership,
task and evaluator hashes, permitted access roles, and exposure history. Restrict access
to held-back payloads at the file and worker boundary, not only through instructions to
the model. If isolation cannot be verified, label results exploratory and do not call
them held-back evaluation.

## Run protocol

1. Freeze candidate commit, model/provider and model identifier, system prompt, tool
   versions, memory state, decoding settings, and resource limits.
2. Register a run manifest before evaluation. Record the benchmark release, split,
   evaluator version, random seeds, run ID, and exact configuration hashes.
3. Execute in a disposable worker with only the task inputs and explicitly allowed tools.
   Bound wall time, tokens, tool calls, retries, and external spend. Record every action
   and result without storing secrets or personal data.
4. Score outputs in the independent evaluator. Candidate code must not supply its own
   score or alter task labels, evaluator code, or the held-back manifest.
5. Save a hash-bound report with per-task outcomes, capability summaries, failures,
   resource use, and any infrastructure errors. Separate infrastructure failures from
   agent failures; do not silently drop difficult items.
6. Compare against named baselines on the same task set and budget. At minimum retain a
   fixed current-agent baseline and a simple non-agent or single-step baseline suited to
   the task. For multi-agent experiments, compare to a same-budget single-agent run.
7. Treat repeated inspection of held-back scores as selection. After a change is chosen
   using those results, that set is no longer an untouched final evaluation; create a new
   independently authored holdout for the next final claim.

## Metrics and reporting

Report per dimension and task family:

- number attempted, completed, abstained, invalid, and infrastructure-failed;
- task success and constraint violations, with raw numerators and denominators;
- failure categories and representative task IDs, without exposing sealed task content;
- confidence intervals appropriate to task-family clustering and repeated seeds;
- calibration and abstention quality for tasks with confidence judgments;
- median and tail latency, token/tool counts, retry counts, and estimated cost;
- baseline deltas, regression checks, split and exposure status, and evaluator hashes.

Do not collapse results into one score until task weights and minimum per-dimension floors
are predeclared. Any aggregate must be accompanied by its component scores. Use paired
task-level comparisons when candidates share the same tasks. For human-judged outcomes,
blind reviewers to candidate identity, use a written rubric, report disagreement, and
keep those judgments separate from deterministic checks.

An improvement claim requires a predeclared comparison, adequate sample count, repeated
seeds or fresh task variants, no critical safety/constraint regression, and results that
remain positive on tasks not used to choose the change. A development-set gain is a
hypothesis, not an independent result.

## Initial implementation slice

The initial slice is implemented in `src/solaceo_autonomous/capability_benchmark.py`,
with its task contract in `general_capability_task.schema.json` and eight visible
synthetic tasks in `benchmarks/general_capability/tool_recovery_dev_v1.json`. The local
simulator covers budget and order constraints, typed tool calls, verification, and
recovery from a simulated supplier error. The pilot deliberately contains one visible
task family; it is not yet a balanced or broad capability suite. Its fixed baseline does
not need a model service:

```sh
PYTHONPATH=src python3 -m solaceo_autonomous.capability_benchmark --validate-only
PYTHONPATH=src python3 -m solaceo_autonomous.capability_benchmark --run-baseline \
  --out benchmarks/results/tool_recovery_dev_v1_baseline.json
```

The recorded baseline completed all 8 development tasks, with 0 invalid calls, 0
constraint violations, and recovery on both injected transient failures. This confirms
only the simulator and fixed policy baseline. It is not a model result or evidence of
general intelligence. Add independent task families and a separate evaluator identity
before making capability claims.

The first slice is infrastructure validation only. It cannot support claims about
Solaceo Autonomous's model-level capability until a specified agent is run and compared
against the baselines on frozen tasks.

## Expanded multi-dimension benchmark (`general_benchmark.py`)

Building on that pilot, the 5-dimension benchmark is implemented across:

- `src/solaceo_autonomous/general_benchmark_worlds.py`: Composable micro-worlds for
  `tool_use` (`ToolRecoveryWorld`, including transient and permanent supplier faults),
  `reasoning` (`ConstraintLabWorld`, deduction and unsatisfiability detection),
  `planning` (`DependencyPlannerWorld`, budgeted DAG execution, decoy avoidance, and cycle/infeasibility detection),
  `memory` (`MemoryStoreWorld`, superseding updates, provenance citation, working-memory overflow, and `public`/`restricted` scope isolation), and
  `transfer` (`isomorphic_tool_transfer` with renamed schemas/scaled units, plus `ComposedMemoryPlannerWorld`).
- `src/solaceo_autonomous/general_benchmark_stats.py`: Wilson 95% confidence intervals,
  family-clustered bootstrap intervals, Brier/calibration summary, deterministic failure
  taxonomy, and exact two-sided McNemar paired deltas.
- `src/solaceo_autonomous/general_benchmark_agents.py`: `OptimalPolicyBaseline`,
  `SingleStepAblationAgent` (stateless ablation), `SeededRandomAgent`, and bounded
  `ClaudeBenchmarkAgent` (`claude-haiku-5-5`).
- `src/solaceo_autonomous/general_benchmark.py`: Manifest SHA-256 verification
  (`benchmarks/general_capability/manifest.json`), split isolation (`development`,
  `validation`, and restricted `--evaluator-mode` for `held_back`), and CLI runner:

```sh
.venv/bin/python -m solaceo_autonomous.general_benchmark --validate-only
.venv/bin/python -m solaceo_autonomous.general_benchmark --run-baselines \
  --out benchmarks/results/general_suite_dev_v1_baselines.json
.venv/bin/python -m solaceo_autonomous.general_benchmark --run-claude --max-budget-usd 0.25 \
  --out benchmarks/results/general_suite_dev_v1_claude_haiku.json
```

Recorded results on visible development suites (`general_suite_dev_v1.json` 20 tasks,
`general_suite_stress_dev_v1.json` 6 stress tasks):
- `OptimalPolicyBaseline`: 20/20 on dev, 6/6 on stress-dev, 10/10 on fixed validation (`--allow-validation`).
- `SingleStepAblationAgent`: 0/20 on dev (`exact_mcnemar_p_value = 2e-6`), 0/10 on val.
- `SeededRandomAgent(seed=0)`: 1/20 on dev (`exact_mcnemar_p_value = 4e-6`).
- `ClaudeBenchmarkAgent` (`claude-haiku-5-5`): 20/20 on dev (\$0.017036, mean 6.0 tool calls),
  6/6 on stress-dev (\$0.018272, mean 14.83 tool calls vs 12.17 optimal, reaching the
  40-step boundary on the 16-message `stress-mem-001` working-memory overflow task),
  10/10 on `held_back` via `--evaluator-mode` (\$0.021107, mean 11.0 tool calls, 3/3 fault
  recoveries, `exact_mcnemar_p_value = 0.001953` vs stateless ablation), 8/8 on
  `frontier-dev` (ambiguity/abstention + AST-sandboxed multi-file debugging + 24-message
  memory + 5-var CSP), and 4/4 on `frontier-held-back`.
- Paired `--run-memory-ablation` (`MemoryPlanClaudeAgent` with `grounded_memory` vs raw
  `ClaudeBenchmarkAgent`) matched 100% pass rates while reducing tool calls, tokens, cost,
  and Brier error on both `frontier-dev` (10.5->9.5 mean calls, \$0.0165->\$0.0133, Brier
  0.0159->0.0134) and `frontier-held-back` (12.25->11.25 mean calls, \$0.0097->\$0.0074,
  Brier 0.0519->0.0163).

**Remaining benchmark limits:** Although the held-back suites are isolated under
`--evaluator-mode`, tasks remain finite deterministic synthetic worlds rather than
unbounded open-world repositories or multi-hour external tool environments.

Historical hard-v1 issue: the hard-dev `hard-debug-001` and held-back `hheld-debug-001` tasks failed with `constraint_violation` (`failures_recovered=1/2`) for all three agents. The later hard-v2 results below include updated development outcomes; do not read this older note as the current hard-v2 status.

### Hard Non-Saturated Suites & Specialist Ablation (`claude-haiku-5-5`, paired equal budget)

To avoid ceiling saturation, two harder suites register multi-fault AST debugging, 5-record ambiguity/contradiction audits, double-fault tool recovery, and 5-variable planning cycles:
- `general_suite_hard_dev_v1.json` (`solaceo-general-capability-hard-dev`, 6 development tasks, 4 clusters)
- `general_suite_hard_held_back_v1.json` (`solaceo-general-capability-hard-held-back`, 4 unexposed held-back tasks, evaluated under `--evaluator-mode`)

Using `--run-specialist-ablation` across `ClaudeBenchmarkAgent`, `MemoryPlanClaudeAgent` (with synthesized skills), and `SpecialistBenchmarkAgent`:
- **`hard-dev` (n=6):** All three agents scored **5/6 (0.833333)**, all failing `hard-debug-001` (`constraint_violation`, `failures_recovered=1/2`). `raw_claude_haiku`: 1 invalid call, `8.0` mean calls (`12` max), Brier `0.069167`, `abs_calibration_gap=0.033333`. `memory_claude_haiku`: `0` invalid calls, `8.5` mean calls (`15` max), Brier `0.09545`, `abs_calibration_gap=0.035`. `specialist_claude_haiku`: `0` invalid calls, lowest **`7.8333`** mean calls (`11` max), lowest Brier **`0.06905`**, and lowest `abs_calibration_gap` **`0.031667`**.
- **`hard-held-back` (n=4, `--evaluator-mode`):** All three agents scored **3/4 (0.75)**, all failing `hheld-debug-001` (`constraint_violation`, `failures_recovered=1/2`). `raw_claude_haiku`: `7.5` mean calls, Brier `0.10125`, `abs_calibration_gap=0.075`. `memory_claude_haiku`: `7.75` mean calls, Brier `0.128575`, `abs_calibration_gap=0.1225`. `specialist_claude_haiku`: lowest **`7.25`** mean calls, lowest Brier **`0.096475`**, `abs_calibration_gap=0.0925`.

**v2 follow-up (`distill_and_prune_skills` + specialist AST/budget discipline + `duration_seconds`):**
- **`hard-dev` v2 (n=6):** `raw_claude_haiku` scored **5/6 (0.833333)** (`2` constraint violations, `9.5` calls, Brier `0.11625`, `\$0.0155`, `118.3s`); `memory_claude_haiku` scored **5/6 (0.833333)** (`1` violation / `test_budget_exceeded`, `9.67` calls, Brier `0.09545`, `\$0.0145`, `117.0s`); **`specialist_claude_haiku` reached 6/6 (1.0)** (`0` violations, lowest **`7.17`** mean calls / `9` max, lowest Brier **`0.031483`**, lowest cost **`\$0.0125`**, `117.8s`).
- **`hard-held-back` v2 (n=4, `--evaluator-mode`):** `raw_claude_haiku` scored **3/4 (0.75)** (`1` constraint violation on `hheld-debug-001`, `8.0` calls, Brier `0.12875`, `\$0.0056`, `51.4s`); **`memory_claude_haiku` (after pruning 3 redundant skills down to `skill/tool_use-ast-debugging`) reached 4/4 (1.0)** (`0` violations, **`7.25`** calls, Brier `0.0633`, `\$0.0058`, `49.7s`); **`specialist_claude_haiku` reached 4/4 (1.0)** (`0` violations, **`7.25`** calls, lowest Brier **`0.042725`**, `\$0.0076`, `75.6s`).


### Historical Tier-3 `hard_v2-dev` ablation (`claude-haiku-5-5`)

The eight-task development suite spans six task families. The four agents made zero
invalid calls and zero constraint violations, and each recovered two of three injected
tool failures. Results are development evidence only:

- `raw_claude_haiku`: **8/8**, 10.75 mean tool calls, Brier **0.050175**, $0.01694,
  119.2 seconds.
- `specialist_claude_haiku`: **8/8**, 10.75 mean tool calls, Brier **0.065963**, $0.02722,
  211.0 seconds. This benchmark wrapper uses a role-structured single model call per turn;
  it is not an independently executed researcher/planner/critic sequence.
- `memory_claude_haiku`: **7/8**, 10.75 mean tool calls, Brier **0.096900**, $0.01909,
  120.4 seconds.
- `unified_claude_haiku`: **7/8**, 10.375 mean tool calls, Brier **0.138462**, $0.02953,
  213.3 seconds.

Both memory-augmented agents failed `hv2-ambig-002`, a seven-record evidence task. The
current evaluator reports `wrong_choice_or_missing_citation`, so the run does not yet tell
whether the failure was the selection or its citations. Raw vs specialist tied on all
eight tasks; Unified vs Memory shared the same failure and seven passes, so also had no
discordant tasks. Each of the other four pairings had one discordant task and
`exact_mcnemar_p_value = 1.0`; Wilson intervals are wide at this sample size. The result
supports a targeted evidence-reconciliation investigation, not a general capability
claim.

The previously measured `hard_v2-held-back` result was **4/4 for each agent on four
tasks**. The final Unified prompt was tightened after that evaluation, so the result may
have informed prompt selection and is selection-exposed. It remains too small to establish
broad transfer.

**Follow-up `hard_v2-dev` planned evaluation (`n=8`, development only):**
- `unified_planned` (`benchmarks/results/general_suite_hard_v2_dev_v1_unified_planned.json`): **8/8 (1.0)** (`0` invalid calls, `0` constraint violations, `10.375` mean calls, Brier `0.003663`, `$0.0192`, `129.9s`).
- `memory_planned` (`benchmarks/results/general_suite_hard_v2_dev_v1_memory_planned.json`): **8/8 (1.0)** (`0` invalid calls, `0` constraint violations, `11.125` mean calls, Brier `0.0142`, `$0.0145`, `81.6s`).
Both agents recovered 2/3 injected faults and resolved the earlier `hv2-ambig-002` failure on the development split; this remains visible development evidence, not independent generalization proof.

### Evidence-synthesis suites (`evidence_dev_v2` and `evidence_held_back_v1`, `claude-haiku-5-5`)

The manifest registers `solaceo-general-capability-evidence-dev`, `solaceo-general-capability-evidence-dev-v2` (5 development tasks covering dated/authoritative sources, citations, unknowns, conflicts, and clarification), and `solaceo-general-capability-evidence-held-back` (12 unexposed held-back tasks in the `evidence_synthesis` family under `reasoning`).

- **`evidence_dev_v2` (`n=5`, development):**
  - `unified_typed_review` (`general_suite_evidence_dev_v2_unified_typed_review.json`): **5/5 (1.0)** (`0` invalid calls, `5.0` mean calls, Brier `0.0125`, `$0.00188`, `13.5s`).
  - `memory_typed_review` (`general_suite_evidence_dev_v2_memory_typed_review.json`): **4/5 (0.8)** (`0` invalid calls, `5.0` mean calls, Brier `0.1445`, `$0.00188`).
  - `unified_typed_final` (`general_suite_evidence_dev_v2_unified_typed_final.json`): **4/5 (0.8)** (`2` invalid calls, `5.4` mean calls, Brier `0.03`, `$0.00204`).
  - `raw_typed_final` (`general_suite_evidence_dev_v2_raw_typed_final.json`): **3/5 (0.6)** (`0` invalid calls, `4.2` mean calls, Brier `0.29428`, `$0.00347`).
- **`evidence_held_back_v1` (`n=12`, `--evaluator-mode`, `unexposed_holdout`):**
  - `unified_frozen` (`general_suite_evidence_held_back_v1_unified_frozen.json`): **12/12 (1.0)** (`0` invalid calls, `0` constraint violations, `5.75` mean calls, Brier `0.010425`, `$0.00449`, `45.0s`, Wilson 95% CI `[0.757506, 1.0]`).
  - `raw_frozen` (`general_suite_evidence_held_back_v1_raw_frozen.json`): **8/12 (0.6667)** (`1` invalid call, `0` constraint violations, `5.75` mean calls, Brier `0.238333`, `$0.01286`, `95.2s`, Wilson 95% CI `[0.390622, 0.86188]`).

These held-back results are encouraging for typed evidence review vs. raw prompting on this world, but `evidence_held_back_v1` contains a single task family (`clusters=1`, so family-clustered bootstrap CIs are unavailable) and remains a finite synthetic environment rather than broad open-world verification.

## Signed Wave 4 evaluation

On 17 December 2026 (Sydney), the frozen `claude-haiku-5-5` benchmark at
`1750b41` compared four configurations. The new synthetic holdout has eight tasks,
one per family, across reasoning, memory, planning and transfer. Two reasoning
tasks require evidence reconciliation. The task definitions and agent code stayed
fixed during scoring. The holdout ran once in evaluator mode. Its results are
excluded from skill review and automatic goal selection.

The CLI applies its budget to each configuration. The runs used one quarter of
each suite ceiling per configuration to bound the combined spend. Development
ablations used `--no-distill` to preserve the existing skills. The times below
measure each configuration separately. The suite jobs ran concurrently.

| Suite | Configuration | Solved | Invalid calls | Violations | Mean calls | Brier | Seconds | USD |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| evidence_dev_v2 | Raw | 1/5 | 0 | 0 | 4.0 | 0.615 | 31.4 | 0.0033769 |
| evidence_dev_v2 | Memory | 4/5 | 0 | 0 | 5.0 | 0.1445 | 15.2 | 0.0018762 |
| evidence_dev_v2 | Specialist | 1/5 | 0 | 0 | 4.8 | 0.74518 | 52.9 | 0.0058792 |
| evidence_dev_v2 | Unified | 5/5 | 0 | 0 | 5.0 | 0.022 | 16.9 | 0.0021177 |
| hard_v2_dev_v1 | Raw | 8/8 | 0 | 0 | 10.75 | 0.082488 | 119.7 | 0.0168845 |
| hard_v2_dev_v1 | Memory | 8/8 | 0 | 0 | 10.625 | 0.021363 | 85.6 | 0.0132051 |
| hard_v2_dev_v1 | Specialist | 8/8 | 0 | 0 | 10.25 | 0.046075 | 210.3 | 0.0248377 |
| hard_v2_dev_v1 | Unified | 8/8 | 0 | 0 | 10.25 | 0.0023 | 152.9 | 0.0188103 |
| reasoning_transfer_held_back_v2 | Raw | 6/8 | 0 | 0 | 8.0 | 0.19625 | 92.5 | 0.0104208 |
| reasoning_transfer_held_back_v2 | Memory | 6/8 | 0 | 0 | 7.375 | 0.206588 | 47.8 | 0.0069575 |
| reasoning_transfer_held_back_v2 | Specialist | 6/8 | 0 | 0 | 7.875 | 0.175988 | 141.0 | 0.0158654 |
| reasoning_transfer_held_back_v2 | Unified | 7/8 | 0 | 0 | 7.25 | 0.107325 | 94.3 | 0.0106020 |

- evidence_dev_v2 had 4 Unified-only wins and 0 raw-only wins (exact McNemar p = 0.125). Unified’s 95% Wilson interval was 0.565518 to 1.0.
- hard_v2_dev_v1 had 0 Unified-only wins and 0 raw-only wins (exact McNemar p = 1.0). Unified’s 95% Wilson interval was 0.675592 to 1.0.
- reasoning_transfer_held_back_v2 had 1 Unified-only win and 0 raw-only wins (exact McNemar p = 1.0). Unified’s 95% Wilson interval was 0.529112 to 0.977583.

Total estimated provider spend across these runs was US$0.1308333.

Every bundle and its four inner reports verified with the local HMAC key. This
authenticates artifacts to holders of that key. It does not establish independent
third-party authorship. The 27 older reports remain unchanged. The verified files are
[evidence development](../benchmarks/results/general_suite_evidence_dev_v2_signed.json),
[hard development](../benchmarks/results/general_suite_hard_v2_dev_v1_signed.json) and
[reasoning and transfer](../benchmarks/results/general_suite_reasoning_transfer_held_back_v2_signed.json).

Unified passed the earlier `hv2-ambig-002` failure. Raw also passed every hard task,
so the evidence checklist lacked an additional win on that suite. Signed skill review
returned `ineligible`. No skill was activated. The holdout advantage is one task
with wide uncertainty. Future evaluations need new families and repeated trials.

## Promotion and downstream use

Benchmark results can inform research priorities and candidate improvement packages.
They do not authorize candidate application. Applying a code or model change still uses
the exact-digest owner approval flow, and candidate code cannot change the evaluator or
approval boundary.

No real Solaceo AI conversations or clinical data belong in this benchmark. Any future
transfer into Solaceo AI requires the separate privacy, clinical, safety, and release
gates documented in `docs/governance/PROMOTION_GATES.md`.
