# General capability benchmark: design and protocol

## Purpose and limits

This document defines a first evaluation plan for Solaceo Autonomous's general
capabilities. The repository currently has application focused safety evaluations and a
structural self-model; it does not yet have a validated general capability benchmark.
This protocol is a design, not a report of measured capability. It does not establish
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

Open item: the hard-dev `hard-debug-001` and held-back `hheld-debug-001` tasks both fail with `constraint_violation` (`failures_recovered=1/2`) for all three agents; the fix belongs in the ConstraintLab/multi-fault debugging logic in `general_benchmark_worlds.py` and the agents in `general_benchmark_agents.py`, which are outside this change, so no improvement is claimed here.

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

## Promotion and downstream use

Benchmark results can inform research priorities and candidate improvement packages.
They do not authorize candidate application. Applying a code or model change still uses
the exact-digest owner approval flow, and candidate code cannot change the evaluator or
approval boundary.

No real Solaceo AI conversations or clinical data belong in this benchmark. Any future
transfer into Solaceo AI requires the separate privacy, clinical, safety, and release
gates documented in `docs/governance/PROMOTION_GATES.md`.
