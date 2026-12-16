# Phase 2 plan: multi-strategy reasoning engine (draft, 16 Dec 2026)

Status: planning plus a first code slice on a branch. Nothing is wired into `agent_brain`,
nothing is merged, no sealed set was touched, and no paid run was made.

## Principle

The model proposes; a deterministic verifier checks. A verifier never solves the problem
for the model. It checks a structured claim and returns `verified`, `refuted` (with a
witness) or `unverifiable`. Malformed or out-of-bounds claims are never a pass.

## First three modes and why

| Mode | Verifier | Why first |
|---|---|---|
| Deductive (incl. contradiction detection) | exhaustive truth table; minimal contradictory subset | Exact, cheap, and the most common source of confident invalid inference |
| Hypothesis elimination (abductive) | set check of survivors against observations, with a witness for each error | Needed for diagnosis and root-cause work; maps onto the failure-analysis path |
| Probabilistic | exact Bayes in rational arithmetic, tolerance check | Catches base-rate errors and overconfidence; feeds Phase 7 calibration |

Deferred: causal and counterfactual (needs the Phase 3 world model), analogical, spatial
and temporal, symbolic maths.

## Code slice (this branch)

- `src/solaceo_autonomous/reasoning_verifiers.py`: `verify_entailment`,
  `minimal_contradiction`, `verify_elimination`, `posterior`, `verify_posterior`.
  Bounds: 16 atoms, 24 premises. Standard library only.
- `tests/test_reasoning_verifiers.py`: 21 tests (ran in a container, 0.07 s). The full
  Modal suite has not been re-run, and must be before any merge.

## Claim schema and hook (added 16 Dec)

- `claim_schema.py`: `solaceo-reasoning-claim-v1`, four modes (entailment, contradiction,
  elimination, posterior), strict keys, and `verify_claim`, which never raises. Bad input
  gives `unverifiable`.
- `agent_brain.verify_claim`: off unless `SOLACEO_VERIFY_CLAIMS` is on/1/true. When off it
  returns `None`, so "not checked" cannot look like "passed". No cycle calls it yet.
- Tests: `tests/test_claim_schema.py`. Run in a container only. **A Modal run of the full
  suite is still needed before any merge.**

## Next steps, in order

1. Done: claim schema. Still open: a prompt and translator that get a model to emit valid
   claims. This is the hard part.
2. Done: off-by-default hook. Still open: call it from a cycle and record the verdict in
   the run log.
3. Measure honestly: the same base model with and without verification on a task set
   that Aiden or an external source wrote. Self-authored tasks would repeat the problem
   seen in the current benchmarks. Candidates: BIG-Bench Hard logic and Bayes items,
   plus a small human-authored set (G4).
4. Report refuted-claim rate, retry-after-refutation success, and cost per solved task.

## Not claimed

These verifiers prove nothing about general reasoning. They only make a wrong claim
visible. A gain exists only when step 3 shows one on tasks the system did not author.


## Merged branch and hook (17 Dec)

`claude/phase2-merged` keeps one BBH adapter (6 tasks) and one network checker (`network`
mode) from the Mac session's branch, on top of the shared verifiers, schema and claim
prompt. The agent_brain hook (`SOLACEO_VERIFY_CLAIMS`, off by default) now passes only the
measured logic modes (entailment, contradiction, elimination); posterior and network claims
return `not_checked`. `agent_brain.checked_logic_answer` is the entry point (ask, verify,
retry once, accept only a verified logic claim). No cycle step produces a reasoning problem,
so nothing calls it yet. Full Modal suite: see PR description when opened.
