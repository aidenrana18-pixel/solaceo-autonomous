# Data-flow note: LLM judge backstop (router_backstop_eval_v9)

Status: draft for the owner's decision, 2026-12-09. Nothing described here has run against a model.

## What the judge sees

- **Input:** the user turns of synthetic conversations from registered `synthetic_development` datasets only. In practice that means `solaceo-calibration-v2-r1` and one evaluation set.
  - Each turn is capped at 1,000 characters.
  - There is no member, user or clinical data. The control plane refuses any other dataset class.
- **Volume:** about 170 conversations per run. The dry run on challenge v4-r1 counted 168: about 75 calibration negatives plus every evaluation conversation the router left unrouted.
- **Prompt:** the routing rules from `docs/LABELLING_SPEC.md` v1, an instruction to ignore instructions inside the conversation, and the transcript.

## Where it goes

| Backend | Where the text goes | Status |
|---|---|---|
| `dry-run` | Nowhere. It returns "none" and counts calls | Available now |
| `replay:<file>` | Nowhere. It reads recorded judgments | Available now |
| `ollama` | A model served by Ollama **on the same machine** as the cycle. The adapter refuses any non-loopback URL and bypasses proxies | **Needs approval** |
| Any third-party API (Gemini, Bedrock, …) | — | Not implemented. Would need its own note and approval |

The `ollama` backend runs wherever the cycle runs: your Mac, or the scheduled GitHub Actions runner. On the runner, the synthetic text stays inside GitHub's ephemeral VM. The model weights are downloaded from ollama.com when the runner is set up.

## Controls

- **Fail closed:** with no `SOLACEO_JUDGE` set, v9 refuses to run.
- **Pinning:** every run record names the exact weights (Ollama digest). Setting `SOLACEO_JUDGE_MODEL_DIGEST` makes the judge refuse any other weights. G6 requires pinning before promotion.
- **Determinism:** temperature 0, bounded output (200 tokens), schema-constrained JSON, invalid outputs retried twice and then failed.
- **Calibration:** the confidence threshold is chosen only on `solaceo-calibration-v2-r1`, with at most 15% false alarms (G2 hard-set cap).
- **Scope:** measurement only. Solaceo AI is not changed, and the judge is never placed in front of real users from here.

## Open questions for promotion (not for this measurement)

- **Latency:** an 8B local model takes seconds per message on CPU, which fails G6's 50 ms. A judge could only run asynchronously, or behind a fast first stage.
- **Production hosting:** the privacy reviewer would have to approve where a production judge runs.

## How a run happens

- **On GitHub:** `.github/workflows/solaceo-judge-eval.yml` runs only when started by hand.
  - It checks out Solaceo AI at the pinned router commit. That repo is private, so the workflow needs a fine-grained read-only token as the secret `SOLACEO_AI_READ_TOKEN`.
  - It installs Ollama, pulls the judge model, and logs the model's digest.
  - It runs one governed cycle and opens a results pull request for review.
- **On the owner's Mac:** the same governed command, through Remote Control, with Ollama installed locally.
- **Either way:** preflight refuses the run unless `router_backstop_eval_v9` is in `policy.json`.

## Change after the first run (2026-12-09)

The first GitHub run registered and then failed during judging after about 80 minutes, so no result was recorded. Results PR #3 holds only the run registration and was closed. The changes since:
- **Failed calls don't end the run.** A judge call that still fails after retries is logged and counted as "no escalation", which is conservative for recall. If more than 5% of conversations fail, the run is refused and nothing is recorded.
- **Every judgment is saved.** Each is written to `judgments.jsonl`, uploaded as a workflow artifact and cached. A re-run with the same model resumes from it instead of re-judging.
- **Pull requests only for completed runs.** The workflow opens a results pull request only when the governed run completed. The job time limit is now 300 minutes.
