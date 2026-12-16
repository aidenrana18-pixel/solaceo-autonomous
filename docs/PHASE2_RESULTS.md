# Phase 2 results: claim-and-verify reasoning on external sets (17 Dec 2026)

Same model for every arm: claude-haiku-5-5. "Direct" means the model answers with no claim.
"Claim" means the model writes a structured claim, the deterministic checker verifies it, and
it gets one retry with the checker's witness. All sets are public and were written outside
this project, so the model may have seen them in training. No sealed set was used. Raw reports
(ids, answers and scores only, no problem text) are in `docs/reports/phase2/`.

## Logic: BIG-Bench Hard (commit 9ee07bd)

| Set | n | Direct | Claim, final | Verified but wrong | Cost |
|---|---:|---:|---:|---:|---:|
| boolean_expressions | 40 | 38 | 40 | 0 | |
| formal_fallacies | 40 | 39 | 40 | 0 | |
| web_of_lies | 40 | 27 | 40 | 0 | |
| **3 tasks, seed 1** | **120** | **104 (86.7%)** | **120 (100%)** | **0** | $0.062 |
| logical_deduction_three_objects, seed 1 | 40 | (40 first answer) | 40 | 0 | $0.061 |

A seed-0 run of the 3 tasks (n=30) gave 28 vs 30. The gain is concentrated in web_of_lies:
long truth-teller chains are exactly what an exhaustive truth table settles. Where Haiku is
already at the ceiling (three-object ordering), the checker only confirms.

## Probability: QUITE (Bayesian networks, commit 2d5197b, CC BY 4.0, test split)

Two independent implementations (the coordinator's `bayesnet` mode and this branch's
`network` mode) were run on different samples.

| Run | n scored | Errors | Direct | Claim, final | Verified but wrong | Cost |
|---|---:|---:|---:|---:|---:|---:|
| Coordinator, networks ≤ 7 nodes, seed 0 | 24 | 4 | 17 | 15 | 2 | $0.058 |
| This branch, all test networks, seed 0 | 37 of 60 | 23 | 31 | 30 | 4 | see report |

**No gain on probability.** Both runs agree: the claim route is level with or slightly worse
than answering directly. The failures are in formalisation, not arithmetic. A claim can
verify (its stated answer matches exact inference on the model's own network) and still be
wrong, because the network misreads the text (for example hailfinder1:15 and :26). The
checker cannot see that. The 23 errors are output-length limits on large networks: alarm2
has 12 nodes, and hailfinder and phytophthora have many states. Writing a full CPT exceeds
8,000 tokens. Some direct answers also exceeded 1,500 tokens despite "no working". Nine
claims were unverifiable because the source premises' percentages do not sum exactly to 1
(hailfinder1 `humidity`).

## Conclusion

- **Claim-and-verify is a real improvement for discrete logic.** It gives +13 points over
  direct answering on 120 BBH items, with no false passes. It is worth wiring into
  `agent_brain` behind the existing off-by-default `SOLACEO_VERIFY_CLAIMS` hook, for
  entailment and contradiction claims only.
- **It does not help multi-variable probability at this model size.** The model has to
  transcribe the whole network, which is long, error-prone and unverifiable against the
  text. Better levers would be a CPT-transcription check (re-read each premise against its
  CPT row), a 1% rounding tolerance on sums, or a larger model. None of these is built.
- **"Verified" only means self-consistent.** Report `verified_but_wrong` with every score.

## Caveats

These are public sets, and the model may have seen them. Samples are small (n = 24 to 120).
The results are from one model and none was replicated. They show nothing about general
reasoning. The logic result is the only measured gain on tasks this project did not write.
