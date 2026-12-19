# Campaign runbook: how the plan is implemented

Plan: [CAMPAIGN_PLAN.md](CAMPAIGN_PLAN.md). Code: `src/solaceo_autonomous/campaign/`, CLI
`scripts/campaign.py`, Modal worker `scripts/modal/campaign_sandbox.py`, acceptance tests
`tests/test_campaign.py`.

## Commands (from the repo root on the Mac)

```sh
# 1. Freeze (done once per campaign; the manifest hash identifies it)
python scripts/campaign.py freeze ~/solaceo-campaigns/campaign-1 --seed <seed> \
  --proofwriter-archive /tmp/proofwriter.zip --quixbugs-repo ~/solaceo-quixbugs --backend modal
# 2. Caps: paid dispatch is refused until this file sets both caps
echo '{"paid_cap_usd": "25", "modal_cap_usd": "<n>"}' > ~/solaceo-campaigns/campaign-1/execution.json
# 3. Run everything unattended (resumes from receipts if interrupted)
~/.venvs/modal/bin/python scripts/campaign.py run ~/solaceo-campaigns/campaign-1 --model claude \
  --env assistant/.env --backend modal
# 4. Rebuild the report from receipts and compare byte for byte
~/.venvs/modal/bin/python scripts/campaign.py verify ~/solaceo-campaigns/campaign-1 --backend modal
```

Other tracks are frozen by their own source flags: `--planbench-repo` and `--val-binary` (Phases 3, 5,
6), `--clutrr-data` (Phase 4) and `--bbh-data <BIG-Bench-Hard>/bbh` (Phase 2 logic track
`bbh_logic`; the five task files must match `benchmarks/external/bbh/manifest.json`, and items that
earlier trials sampled are excluded) and `--minif2f-test <miniF2F>/MiniF2F/Test.lean` (Phase 2
formal-maths track `minif2f`; pinned revision f0a20e14, the 36 theorems seen on 18 Dec are
excluded). Lean checks run only in the Modal Lean worker (`run_lean_job`, network-blocked CPU), so
`minif2f` needs `--backend modal`. Pass `--tracks bbh_logic,minif2f` (comma-separated) to `run`.

Phases 7–10 (third campaign):

| Phase | Track | Freeze flag | Upstream pin | Gate (plan §2) |
|---|---|---|---|---|
| 7 Metacognition | `mmlu_pro_calibration` | `--mmlu-pro-dir <dir with test-00000-of-00001.parquet>` | TIGER-Lab/MMLU-Pro b189ec7, file sha256 0e24a191… (math only) | Brier below the direct arm AND lower error at 80% coverage than the raw confidence ranking, in A and B |
| 8 Tool use | `bfcl` | `--bfcl-dir <gorilla>/berkeley-function-call-leaderboard` | gorilla 6ea5797, tree hash in `bfcl.SOURCE` | exact target per kind (single-turn, multi-turn), zero calls outside the simulator, ≥ the fixed-model route, cost per success not worse |
| 9 Multimodal | `chartqa` | `--chartqa-dir <dir with the test parquet>` | HuggingFaceM4/ChartQA b605b6e, sha256 efcf3133… | exact target on human and augmented questions separately (relaxed accuracy) |
| 10 Transfer | `arc_agi_2` | `--arc-agi-2-dir <ARC-AGI-2 checkout>` | arcprize/ARC-AGI-2 f3283f7, data tree hash in `arc_agi_2.SOURCE` | exact target on the evaluation groups, two attempts per test input |

Freezing the MMLU-Pro and ChartQA tracks needs `pyarrow` on the freezing machine (only there). BFCL's
AST and multi-turn checkers are copied from the pinned checkout into `grader/bfcl/checker.json` and
shipped inside each grading job; multi-turn calls run only as documented simulator methods (no `eval`)
during the candidate stage, and MathAPI tasks are left out (its back end needs `mpmath`). ChartQA
images are written to `inputs/chartqa/images/` and reach the model through the adapter's image input;
receipts log their hashes, not their bytes. ARC programs run in the network-less worker (`run_cases`).

`--model scripted` runs the same pipeline with a free stand-in model; such runs are marked
integration-only and never rate above 3.

## Plan clause → implementation

| Plan clause | Where |
|---|---|
| Same frozen model, matched per-task budgets | `providers.ClaudeModel` (claude-haiku-5-5 in every arm); per-task output-token caps `TASK_OUTPUT_TOKENS` (ProofWriter 10,000, QuixBugs 12,000) enforced in `runner._run_one` |
| Accuracy, paired wins/losses, CIs, cost per success, interventions | `stats.paired_summary`, `runner.evaluate_track`, `runner.interventions` |
| Phase 1 QuixBugs: buggy function + designated dev tests; untouched regression tests; fixed programs excluded | `quixbugs.freeze` (dev 40% of cases; regression cases admitted only if the fixed program passes; fixed programs kept only as a hash); `quixbugs.run_task` one-shot vs loop |
| Phase 1: identifies failure, drafts, measures, records | loop receipts log `identified_failures`, `draft_sha256`, `dev_passed` per step; report checks completeness |
| Phase 2 ProofWriter fresh theories, original 18 excluded, Horn solver | `proofwriter.freeze` (original 18 theory IDs excluded; dev from meta-dev, A/B from meta-test); incumbent = frozen `scripts/proofwriter_trial.py` (hashed) |
| Phase 2 translation vs proof failures | grader categories `translation_failure` / formalization not usable / `solver_failure`, using ProofWriter's gold representations through the same solver (agrees on all 30,220 dev+test questions) |
| §3.1 Freeze manifest | `runner.freeze_campaign`: upstream revisions and hashes, split IDs, families, code hashes, model, caps, rules |
| §3.2 Integration checks, receipts, resume, one infra retry | `runner.integration_checks`; `receipts.ReceiptStore` (append-only, fsync, torn-line tolerant); `INFRA_ATTEMPTS = 2` |
| §3.3 ≤3 rounds, ≤2 candidates, keep verified improvements | `runner.improve` / `choose_candidates` (ranked by the dev failure categories each bounded option targets) / `promotion_decision` |
| §3.4 Isolated grading; stop track on mismatch/exposure/unsafe/budget | `sandbox` (Linux `unshare -rn`, or Modal `block_network=True`), `guard.forbid_reads` on `grader/` while candidates run, prompt exposure scan, `quixbugs.check_safety`, `budget.Budget`; `run_track` records `blocked` and continues |
| §3.5 Publish | `reports/campaign_report.json`, `REPORT.md`, `HANDOFF.md`, `scorecard_manifest.json`; Phase 10 scorer `general_capability_scorecard.score` |
| §4 Refuse paid dispatch without both caps | `Budget.require_paid`; track state `held` |
| §4 Acceptance checks | `tests/test_campaign.py`: restart after a crash, injected infra retry, budget stop isolating one track, read-guard label exposure, manifest mismatch, incomplete pairs, byte-for-byte report rebuild, no promotion from a failed track |

## Adding a benchmark track

Every track goes through one interface, `src/solaceo_autonomous/campaign/tracks.py`. The runner
never branches on a track's name. To add a benchmark (BBH, miniF2F, CLUTRR, BFCL, ARC-AGI-2, ...):

1. Write `campaign/<track>.py` with the constants `NAME PHASE DIMENSION TASK_OUTPUT_TOKENS
   BASELINE_ARM INCUMBENT CANDIDATES` and the functions `freeze(sources, inputs, grader, seed, size)`
   (writes `inputs/<track>/tasks.json` as `{"groups": {group: {task_id: task}}}` and
   `grader/<track>/labels.json`; returns the manifest section with `upstream` and `splits`),
   `run_task(task, arm, options, call, prepared, root)`, `grade_in_worker(job)` (runs in the
   network-less sandbox), `exposure_strings(labels)`, `regression_ok(incumbent, candidate)` and
   `options_key(options)`.
2. Register it in `tracks.py` with `register(Track(module))`, and set `sources` to the
   `freeze_campaign(..., extra_sources={...})` key that turns it on. Override a `Track` method only
   where the track differs (how tasks are keyed, a different gate, extra report fields).
3. The default report gate is the exact-answer gate (95% in both held-aside groups, pooled lower
   bound 90%) with the module's own regression check; an "improvement" track overrides `evaluate`.

`tests/test_campaign_tracks.py` freezes, runs, grades and byte-reproduces a toy track this way,
with no runner change. The refactor that introduced the interface left every existing test
campaign's report byte-identical (apart from the manifest hash and temp paths).

## Stage C: research registry and evidence-ranked rounds

`python scripts/research_registry.py docs/reports/campaign-*/campaign_report.json` rebuilds
`docs/reports/research/registry.json` and `REGISTRY.md` from saved reports (no model, no network). It lists
every development experiment (track, option, targeted failures, dev result, cost), joins each kept change
to whether the frozen arm held against the starting incumbent on groups A and B, flags contradictions
(kept on dev, worse held-aside) and kept-once options that need replication, and derives Beta(1,1)
keep-probability priors by track and by option. Only tracks with `paid_evidence` count.

`scripts/campaign.py freeze ... --research-registry docs/reports/research/registry.json` freezes those priors
into the manifest (`rules.candidate_policy = "evidence_ranked"`, `research_priors`). Each round then ranks
untried candidates by expected gain per cost, `targeted failures x P(keep) / (1 + cost rank)`, with P(keep)
from the same track's record, else the option's record on other tracks, else 0.5, and writes
`predicted_keep_probability` on each experiment before it runs. The next registry build scores those
predictions (Brier against the always-guess-the-keep-rate Brier). Manifests without `research_priors` keep
the old order (targeted failures, then cost), so earlier campaigns rebuild unchanged. Promotion gates and
rating rules are untouched: the policy only changes which candidates are tried, and in what order.

## Crash, restart and concurrency guarantees

- One process at a time: `run` and `retry-infra` take an exclusive lock on `<campaign>/.campaign.lock`; a second
  process stops with `CampaignBusy` before any call. The OS drops the lock if the holder dies.
- Spend survives crashes: every paid and Modal charge is appended (fsync) to `receipts/spend.jsonl` before the call
  returns. A call interrupted with no reply counts its whole reservation as spent. On resume the budget restores
  from that ledger (or from receipts, for campaigns run before the ledger, whichever shows more).
- Reservations are held until settled, so parallel workers cannot all pass the cap check and overshoot together.
- A line torn by a crash (receipts or ledger) is skipped and terminated, so the next write is not swallowed.
- These change the campaign code hash: a campaign frozen before them (campaign-4 at cd1f658) runs without them
  unless it is refrozen at the new commit.

## Known limits (reported, not hidden)

- **Paid runs need Aiden's tap on the Mac.** The API key exists only there and the Mac prompts per
  paid command. A tap that only starts the run is not a scoring, retry or choice, but count it
  honestly if it is needed mid-run.
- **QuixBugs is small.** 33 of 40 Python programs are admissible (hanoi's upstream JSON tests fail
  even for the fixed program; six bugs are exposed by fewer than two admissible cases). Split:
  dev 5, A 14, B 14.
- **Phase 2 needs miniF2F** (formal maths) before it can rate above 7; not in campaign 1.
- **Public benchmarks**: exposure in model training is unknown.
- The 45/100 roadmap audit's per-phase values are not in the repository; phases without a track
  in this campaign keep their audit rating.
