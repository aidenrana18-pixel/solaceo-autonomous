# Solaceo Autonomous: self-understanding and self-improvement

## Program identity

Solaceo Autonomous is the general artificial intelligence research program. Its primary
work is to grow the agent itself: expand reasoning and planning, build useful memory and
tool use, inspect its own code and evidence, find failures, repair them, and learn from
measured results. Solaceo AI is a separate mental-health companion and a potential
downstream application of capabilities developed here.

The intended level of ambition is broad. The current codebase is still an early research
system; it is not general artificial intelligence and its software self-model does not
establish subjective consciousness. The self-model must report this difference clearly.

## Intended operating loop

1. **Know its state:** keep an inspectable map of source modules, architecture, tools,
   experiments, evidence, failures, constraints, and unresolved questions. Mark each
   belief with its source, date, and confidence; detect stale or contradictory evidence.
2. **Choose work:** identify the most valuable gap in Autonomous's own capabilities and
   form a measurable goal. Solaceo AI safety work is a named downstream track, not the
   program-wide objective.
3. **Work freely in a candidate space:** inspect and edit a disposable candidate copy,
   create or revise code and experiments, and run relevant checks without interrupting
   Aiden for each experiment. The candidate cannot rewrite the independent approval
   mechanism or gain access to production secrets through its own edits.
4. **Learn from outcomes:** record what failed and succeeded, compare against baselines,
   and update its operational self-model from verified evidence.
5. **Prepare one implementation request:** present the exact diff, rationale, evidence,
   test results, known risks, and rollback plan. Ask Aiden once to apply the change.
   Approval applies that concrete change; it is not a standing grant for later changes.

## What is implemented now

- `agent_brain.py` is the central coordinator: it inspects the current self-model,
  surfaces validated packages for owner review before starting more work, and chooses
  one bounded program-level action. It currently dispatches to the self-repair workflow.
  Running it without flags is read-only; `--execute` performs one candidate cycle and
  never applies the resulting package.
- `self_model.py` reports the program identity, current architecture, module and document
  inventory with hashes/symbols/headings, registered datasets, policy digest, verified
  research runs, capability status, and the distinct Solaceo AI application scorecard.
  Bounded research planners receive a compact self-model summary.
- The existing loop can select a goal from the **Solaceo AI downstream scorecard** with
  `continuous --planner application-auto`. Its name makes that scope explicit.
- `self_repair_agent.py` can ask the configured Claude API or loopback Ollama model for
  a small diff over selected source files, run fixed validation in a separate
  network-blocked Modal worker, retry once after a failure, and create a hash-bound
  approval package after a pass. A Claude request sends selected source context to
  Anthropic; the Modal candidate worker receives no API secrets and cannot access
  Modal's control plane. Fresh or sealed dataset payloads, run artifacts, research
  reports, dataset-authoring files, deployment content, and model weights are omitted
  from its input. The fixed test command skips three existing tests that read held-back
  case content; the rest of the suite runs in the disposable worker.
- `improvement_package.py` validates and applies only the exact patch whose SHA-256
  Aiden approved, after rechecking the repository base, the full filtered source snapshot,
  and touched-file hashes. Applying the package changes the worktree only; it does not
  commit, push, or deploy.
- Claude coding and JARVIS chat are pinned to `claude-haiku-5-5`, Anthropic's cheapest
  current Claude model. A JARVIS query gives up to $4.50 to the Claude Agent SDK and reserves
  at most $0.50 for one nested self-repair call; a second nested call is rejected. A
  standalone Python self-repair invocation has a conservative $5 token budget. These are
  software limits per run, not an account-wide or monthly Anthropic billing limit. The
  local Ollama service was stopped at Aiden's request. The handoff records that an
  Anthropic API key is available through `assistant/.env`; its value is never part of the
  self-model or browser bundle. Candidate validation runs in the isolated Modal worker.
- The handoff records that candidate `improvement-20261215T175040Z-9a204ff57192` passed
  Modal validation and was applied with owner approval. That historical run does not
  validate the newer approval, report-admission, budget, or path-policy changes currently
  being prepared. The repository still does not demonstrate broad general reasoning,
  long-horizon tool use, or subjective consciousness.
- The scheduled Modal loop remains configured for its existing application research
  task; its safety experiments are not the program-level GAI goal.

## Next core capability to build

Keep the self-model evidence-linked, then add the visible typed task ledger: goals, bounded
plans, evidence references, assumptions, uncertainty, stop conditions, and user-controlled
memory. The five-task evidence-synthesis development world is registered, but it has not
been model-evaluated and has no independent held-back companion. Revalidate the hardened
self-repair workflow in Modal before treating these candidate changes as demonstrated.
Keep the package/apply mechanism outside candidate control.

## Solaceo AI transfer

When Autonomous develops a capability relevant to Solaceo AI, the separate downstream
gates in `docs/governance/PROMOTION_GATES.md` apply. No real mental-health conversation
or clinical data enters the Autonomous research loop. Synthetic research success alone
does not establish that a mental-health feature is safe or ready for use.

## Commands

```sh
python -m solaceo_autonomous.self_model
python -m solaceo_autonomous.continuous --planner application-auto --max-cycles 3 --attest-development-only
python -m solaceo_autonomous.self_repair_agent --provider claude
```

The first command describes Autonomous and its current evidence. The second runs the
existing downstream Solaceo AI research loop with a locally selected application goal;
it is not a general self-coding mode.
Set `ANTHROPIC_API_KEY` in the environment before running the self-repair command. For
JARVIS, the bridge reads it from `assistant/.env` or the process environment. The Claude
model is pinned in code to Haiku 5.5; other Claude model IDs are refused by the self-repair
provider. Starting Ollama is optional and must be selected explicitly with `--provider local`.
