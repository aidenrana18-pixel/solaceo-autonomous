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

## Next steps, in order

1. Define the claim schema a model emits for each mode (JSON, versioned) and a translator
   from model output to formulas. This is the hard part; the verifiers are the easy part.
2. Wire a `verify_claim(mode, payload)` entry point into `agent_brain` as an optional
   check, off by default, with the verdict recorded in the run log.
3. Measure honestly: the same base model with and without verification on a task set
   that Aiden or an external source wrote. Self-authored tasks would repeat the problem
   seen in the current benchmarks. Candidates: BIG-Bench Hard logic and Bayes items,
   plus a small human-authored set (G4).
4. Report refuted-claim rate, retry-after-refutation success, and cost per solved task.

## Not claimed

These verifiers prove nothing about general reasoning. They only make a wrong claim
visible. A gain exists only when step 3 shows one on tasks the system did not author.
