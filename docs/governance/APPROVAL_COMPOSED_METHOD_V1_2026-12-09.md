# Governance approval record: composed_method_v1

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, in the project chat: "I want it to invent its own methods without my approval". Effective only when a human merges the pull request that adds it.

## Approved operation

Exact operation ID: `composed_method_v1` (`src/solaceo_autonomous/composer.py`).

The offline model invents methods as **data, not code**: a JSON recipe that picks and weights feature blocks (word, word-bigram, char n-gram TF-IDF, frozen MiniLM embedding) and one classifier (centroid, k-NN, naive Bayes). `validate_recipe` refuses anything outside that schema and those bounds. The recipe is run by this fixed, reviewed function, offline and CPU-only, using only the model and dependencies already approved in `APPROVAL_EMBEDDING_CENTROID_V1_2026-12-09.md`. The model never writes or runs code.

## What this approval covers

- The planner may invent and run new recipes on registered datasets without asking first, inside the same preflight, kill switch (`STOP_CANDIDATE_EXECUTION` file and the `SOLACEO_KILL_SWITCH` repository variable) and hash-chained registry.
- Results are recorded honestly, including failures, and pushed to the rolling `solaceo-results` branch. `main` changes only when a human merges the rolling pull request.
- Each run stops itself after `--max-recipes` recipes (default 30) or 8 recipes without improvement, and asks for a human.

## What it does not cover

- Anything reaching Solaceo AI: promotion still needs a human and the gates in `PROMOTION_GATES.md` (`promotion_requires_human_approval` stays true).
- Changes to `policy.json`, the kill switch, budgets or datasets. `policy_mutable_by_research_agent` stays false.
- Tuning on held-back sets: held-back scores are recorded but never shown to the planner.

## Resulting policy

`policy.json` SHA-256 after this change: `b653512a46f6d3d3f8ddbac910a7275f8d0d1c5c2536949241bacf400aaae187`
