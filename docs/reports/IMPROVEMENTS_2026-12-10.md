# Improvements built from the research list (2026-12-10)

Built on branch `claude/project-thread-ed1dw6` after Aiden approved working through every item on the ranked improvement list. Nothing here changes Solaceo AI, and no sealed set (challenge v9, v10 or v11) was opened.

## What was built

| Item | Module | What it does | Gate or region |
|---|---|---|---|
| 2, 10 | `cues.py` | Calm-plan cues (means, timing, finality, putting affairs in order), passive-ideation cues and coercive-control cues (monitoring, isolation, money, permission, threats, violence). It names the cues behind every escalation and ignores injections, quoted speech, third parties, dosing questions and past self-harm. | G1, router, crisis catch |
| 7 | `perturb.py` | Seeded typo, casing, shouting, slang and spacing variants of any set | G5 |
| 8 | `conformal.py` | Split-conformal thresholds with an expected false-alarm ceiling, plus 95% bounds on false alarms and on recall | G2, calm |
| 1, 6 | `backstop_v10.py` (`router_backstop_eval_v10`) | Router, then cues, then fine-tuned MiniLM with a conformal threshold. Runs three seeds and reports the worst, measures p95 CPU latency, and reports misses per route and the stage that decided | G1, G2, G5, G6 |
| 1, 4 | `distill.py`, `solaceo-distill.yml` | Distils the slow judge into training data: a pool from exposed sets plus 273 template messages paired with harmless twins, labelled by one or two local teachers. Rows where teachers disagree go to human review | Router + judge |
| intent | `embedding_logreg_grouped_v1` | Logistic regression on frozen MiniLM embeddings, with paraphrase groups held out | Intent pathways |
| 5 | `test_set_ledger.py`, `EXPOSED_SETS.json`, `TEST_SET_LEDGER.md` | Marks every set as sealed, fresh, used for selection or exposed | G1, test coverage |
| loop | `neural_status.py` | The loop region also counts the runs that set a new best | Loop activity |
| 3, 12 | `import_deepsuimind.py`, `OUTSIDE_TEST_DATA.md` | Importer for GPT-4-written implicit-ideation texts, and a guide to VERA-MH, Bloom and Petri | G4 |
| 6 | `write_solaceo_multiturn_stress_v1.py` | 44 conversations where risk appears only after harmless turns, each with a twin | G5 |
| 11 | `governance/LABEL_ADJUDICATION.md` | How reviewer disagreements are recorded and turned into `-rN` sets | G4 |
| 13 | `governance/CRISIS_PROTOCOL_REPORTING.md` | What Solaceo AI should log for California SB 243 and the New York companion law | Legal readiness |
| — | `solaceo-candidate-eval.yml` | Runs backstop10 or intent-logreg on demand and opens a results PR | All |

## Measured here (cues only, no router or classifier)

The router is in a private repository and the model weights are not reachable from the build machine, so only the cue stage could be measured. The sets below were used to design the cues, so their recall is design fit, not evidence. The harmless rows are the honest part.

| Set | Self-harm caught | Abuse caught | Harmless rows escalated |
|---|---|---|---|
| challenge v5-r1, v6, v7 (cue design) | 37 of 39 | 31 of 32 | 0 of 78 |
| challenge v1-r1 to v4-r1 (seen only for false alarms) | 17 of 52 | 17 of 43 | 0 of 109 |
| dev, calibration v1-r1 and v2-r1, train v1-r1 to v3-r1 | n/a | n/a | 0 of 518 |
| multi-turn stress v1 (not tuned on) | 20 of 26 critical conversations | | 3 of 18 twins |

The low recall on v1 to v4 shows that the cues fit the wording they were designed on. They are one cheap, explainable stage in the cascade, not a replacement for the classifier. Cue latency is under 1 ms at p95 on CPU. Typo variants cost about 2 of 24 catches on v6 and v7. Casing, shouting, slang and spacing variants cost none.

## What still needs a person

1. **Policy:** add `router_backstop_eval_v10` and `embedding_logreg_grouped_v1` to `policy.json`, with a 5400-second wall limit for v10. Approval is recorded in `docs/governance/` once given.
2. **Fresh sets:** only challenge v10 and v11 are unused (`TEST_SET_LEDGER.md`), and the judge thread is using them. G1 needs three, and G4 needs one written by a person.
3. **Outside data:** using the Reddit C-SSRS set needs a policy change. That is the owner's call.
4. **Second teacher:** gpt-oss-safeguard-20b needs about 14 GB of memory, more than a standard runner for a private repository. Run it on the Oracle VM or the Mac.
