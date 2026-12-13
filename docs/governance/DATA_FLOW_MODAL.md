# Data-flow note: running evaluations on Modal

Status: approved by the owner on 2026-12-12 (Aiden created the Modal account after being told
that synthetic test data would be sent there). Same scope as `DATA_FLOW_LLM_JUDGE.md`.

## What is sent

- This repository's files (code, docs, registered `synthetic_development` datasets), without `.git`.
- The Solaceo AI router checkout at the pinned commit (code only, no data).
- No user, member, clinical or production data. The control plane still refuses any other
  dataset class, and the policy in `src/solaceo_autonomous/policy.json` is unchanged.

## Where it runs

- One Modal container per run, in the owner's Modal account. It is deleted when the run ends.
- The judge runs in Ollama **inside the same container**, on loopback only. The judge adapter
  still refuses any non-loopback URL. This is the same arrangement as on a GitHub-hosted runner.
- The container downloads the pinned MiniLM weights from Hugging Face and the judge weights
  from ollama.com, and caches them in the Modal volume `solaceo-cache`. MiniLM is verified
  against `models/all-MiniLM-L6-v2.lock.json` before use.

## What comes back

Only the run's records (`registry.jsonl`, `runs/<run_id>`) and reports under `docs/reports`,
which are committed to a `solaceo-results/modal-*` branch for review. Nothing is merged or
promoted by the run.

## Not covered

Any real conversation data, or a judge in front of live users. Either would need its own note
and approval.
