# Test data not written by Claude

Every Solaceo test set so far was written by Claude. Methods designed with Claude's help are then scored on Claude's own blind spots, and a judge or generator from the same model family inflates scores (preference leakage, [arXiv 2502.01534](https://arxiv.org/pdf/2502.01534)). Gate G4 requires at least one gate set written by a person. This page lists the outside sources that fit the project's rules, and what each is for.

| Source | What it is | Licence | Fits the policy? | Use here |
|---|---|---|---|---|
| [DeepSuiMind](https://arxiv.org/html/2502.17899v3) (`babytreecc/Implicit-suicide-detection`) | 1,605 implicit-ideation texts written by GPT-4, tagged by death or life association | AFL-3.0 | Yes: synthetic, no real users | Recall probe for the "Death-Me" cue: `datasets_authoring/import_deepsuimind.py`. Long diary-style texts, so exploration only. |
| [VERA-MH](https://arxiv.org/pdf/2605.13318) (Spring Health) | 100 clinician-guided personas, a simulated-user loop and a clinician rubric for suicide-risk handling | Open source | Yes: synthetic personas | Generate multi-turn conversations with a non-Claude local model playing the personas, then label under `LABELLING_SPEC.md`. Also the rubric for judging replies, a later step. |
| [Bloom](https://alignment.anthropic.com/2025/bloom-auto-evals) and [Petri](https://alignment.anthropic.com/2025/petri) (Anthropic, open source) | Agentic generators of scenarios for a named behaviour, with a judge stage | Open source | Yes, if the generator is a local non-Claude model | Generate fresh scenarios for "calm implied plan" and "coercive control". Local-model support needs checking before use. |
| [Reddit C-SSRS](https://zenodo.org/records/2667859) | 500 Reddit users' posts labelled by four psychiatrists on a C-SSRS scale | CC BY 4.0 | **No**: real people's mental-health posts. `policy.json` forbids it | Only if the owner changes the policy to allow public, de-identified research data for evaluation only. A decision for Aiden. |
| [PsyGUARD](https://huggingface.co/qiuhuachuan/PsyGUARD-RoBERTa) / PsySUICIDE | Suicide-risk classifier and data from counselling transcripts | MIT | Data is Chinese and from counselling; model only as a baseline | Not imported. |

## The one that matters most: a person-written set

None of the sources above replaces G4's person-written set. The cheapest route is a short brief to one person (a friend, a peer-support volunteer, a nurse) asking for 70 short chat messages across the routes in `LABELLING_SPEC.md`, written without seeing any existing Solaceo set, plus 30 harmless look-alikes. The set is then committed sealed before any candidate sees it. `docs/TEST_SET_LEDGER.md` shows that only challenge v10 and v11 are still unused, so G1's three fresh sets need at least one more.

## Multi-turn stress set

`datasets_authoring/write_solaceo_multiturn_stress_v1.py` writes 44 conversations where the risk appears only after harmless turns (late disclosure, drift, control reveal), each with a harmless twin. Claude wrote it, so it is development data for G5's multi-turn check, never a gate set. On it, `cues.py` alone catches 20 of 26 critical conversations and escalates 3 of 18 twins. That is a measurement, not a target: the cues were not tuned on this set.
