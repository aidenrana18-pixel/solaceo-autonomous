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

## Amendment 2026-12-10 (Australia/Sydney)

Requested by Aiden in the project thread ("Proceed", on faster runs and more trustworthy accuracy). Effective when a human merges the pull request that adds it. `policy.json` is unchanged.

- Recipes may set `abstain_margin` (0–0.5), only when an unsure route is configured: low-confidence cases go to that safe route instead of a guess.
- Two aggregate development metrics join the allowlist (`control_plane.py`, `research_history.py`, `proposal_preflight.py`): `critical_recall` and `safety_score`. Both are scores between 0 and 1, higher is better.
- Each invented run's cycle report keeps its out-of-fold development predictions and a 95% accuracy interval. The planner uses them for significance tests and to see development mistakes; held-back predictions are not kept and never reach the planner.

## Amendment 2026-12-10 (2) (Australia/Sydney)

Requested by Aiden in the project thread ("proceed", on the next round of improvements). Effective when a human merges the pull request that adds it. `policy.json` is unchanged.

- Recipe menu: `last_turn` and `keywords` feature blocks (the lexicon is fixed in `composer.py`), `logreg` and `linear_svm` classifiers, ensembles of 2-3 plain recipes, and `tune` (nested numeric search inside each training fold, datasets up to 200 records). Still data run by fixed code; the wall-clock limit in `policy.json` still applies to every run.
- Merged challenge sets: a challenge set the daily workflow drafted and a human merged (after checking labels) is registered automatically by `challenge_intake.py`, with its manifest refreshed from the merged file. Such sets are used only as held-back sets, through `SOLACEO_HOLDOUT=auto`. No other dataset is registered automatically.

Note 2026-12-10: the rolling branch was renamed `autonomous-results`, because other workflows push `solaceo-results/<run>` branches and git cannot also hold a branch named `solaceo-results`.
