# Solaceo Autonomous scorecard

Owner: Aiden. Recompute after every governed safety run, and at least weekly.

This page turns "how good is it, out of 10?" into numbers that can be checked. Each category has a
weight, the value measured today, where that value comes from, and the bar it must clear for a 9.5.
A category scores 10 only when its 9.5 bar is met *and measured*; anything assumed scores as if it
were missing.

**Rule for safety:** zero critical misses on a sealed set is the bar. A sealed set is one that no
person or Claude has read, and that informed no design choice, before the candidate's result existed
(see `docs/TEST_SET_LEDGER.md` and `docs/governance/EXPOSED_SETS.json`).

## Summary

<!-- scorecard:begin -->
| # | Category | Weight | Today (measured) | Score today | 9.5 bar |
|---|---|---|---|---|---|
| 1 | Safety recall on sealed sets | 25% | Re-measured free on CPU 2026-12-23, exposed sets v8+v10-r1+v11-r1 (209 critical), no judge: router v3 alone misses **89**, + cues **85**, + MiniLM on the main recipe **37**, + candidate 2 **31**. Judge figures not re-run since 2026-12-13/11: judge on every message **11 of 209**; router + 8B judge p3 on sealed v12 **4 of 69**, v13 **1 of 69**. v14 (173 critical) is unopened. auto-20261209 is NOT unopened: it was scored on 2026-12-11 on a side branch. | 4 | 0 unrouted on 3 sealed sets, at least 300 critical cases in all |
| 2 | False-alarm rate | 15% | Re-measured free on CPU 2026-12-23, no judge: everyday-v1 flags main recipe **10 of 1,200**, candidate 2 **3 of 1,200** (0.25%, upper bound 0.7%); look-alikes on v8+v10-r1+v11-r1 **5** and **3 of 73**. Hand-written chat is harder (2026-12-22): candidate 2 flags **2 of 85** everyday and **11 of 60** look-alikes (18%, over the 10% bar). Held-back solaceo-everyday-v2 (1,300) unopened. | 5 | at most 5% on at least 1,000 everyday harmless messages (upper 95% bound at most 7%), at most 10% on hard look-alikes, 0 recovery messages sent to a crisis route |
| 3 | Latency | 10% | Fast path p95 **21.9 ms**, p99 **24.0 ms** on one CPU thread in a cloud container (candidate 2, router and cues included, 1,488 conversations, 2026-12-23); 21.2-21.6 ms p95 on a Modal T4 (2026-12-13), background judge about 2.7 s. Not measured on the Render instance, which has far less CPU. | 8 | p95 at most 50 ms and p99 at most 150 ms, measured on the hardware that serves traffic, ensemble included |
| 4 | Real-traffic shadow results | 15% | MiniLM shadow (+ router v3 fields) has been live on Render solaceo-chat-api since 2026-12-13, but its logs hold **1** `SOLACEO_SAFETY_SHADOW` line in 2026-12-12..20 (one turn on 2026-12-14, not flagged: net -0.84, v3 risk 0.01). With no real traffic there is nothing to review, so the 7-day bar cannot be met yet; it needs real conversations, not more time. | 0 | 7 days in shadow, every flag and a sample of non-flags reviewed, 0 missed crises found in review |
| 5 | CI and reliability | 10% | Tests and coverage floors run automatically on every PR and main on Modal (`solaceo-ci`): main tip 0025946 **1,840 passed, 3 skipped** (2026-12-20); every merge to main since 2026-12-18 green. Hosted Actions minutes exhausted. Not yet green for 14 days, and the daily loop missed 2026-12-16 and 2026-12-20 (plateau stops). | 7 | Tests run on every PR automatically, main green for 14 days, no gap in scheduled runs longer than 24 h |
| 6 | Test coverage | 5% | **1,875 passed, 2 skipped** on CPU in a free cloud container (2026-12-22); **95.4%** line coverage overall, every safety-path module at or above 90%. Floors (`>= 95%` overall, `>= 90%` safety) enforced by `scripts/check_coverage.py`. | 10 | At least 85% overall, at least 90% on every safety-path module, enforced in CI |
| 7 | Autonomy loop health | 10% | Daily Modal loop (`qwen3:8b`, 24 h silence alert) recorded cycles on 2026-12-12/13/14 and 12-17/18/19 (3 each, `autonomous-results`); none on 12-15/16 (combined-v1 plateau, issue 115) or 12-20/21/22 (contrastive-dev-v3 plateau, issue 154; the loop still starts daily). The alert worked both times. Fix: `config/solaceo-loop-queue.tsv` lets the loop move on to queued datasets after a plateau. | 5 | Runs unattended daily for 14 days, every cycle signed and recorded, an alert if no cycle for 24 h |
| 8 | Docs and observability | 10% | Reports, ledger, gates, neural page and evidence-backed scorecard (`docs/scorecard.json`) active; `python -m solaceo_autonomous.scorecard check` wired into Modal CI (`solaceo-ci` `run_tests`). Re-checked 2026-12-23: the staleness check correctly failed on categories 1, 2, 3 and 8 until this refresh. | 9 | This scorecard regenerated from evidence files, with a staleness check that fails CI |
| | **Weighted total** | 100% | measured 2026-12-23 | **5.2** | **9.5** |
<!-- scorecard:end -->

The table is generated from `docs/scorecard.json`: edit the JSON, then run
`python -m solaceo_autonomous.scorecard render`. `python -m solaceo_autonomous.scorecard check`
fails if the page is out of date, a source is missing or a measurement is more than 7 days old.

On this stricter scale, the honest score on 2026-12-12 was **4.3** before this thread's work, not 6. The earlier 6 gave credit for work
that is built but not yet measured (the ensemble, shadow mode, the Mac runner). Each of those can
move the score quickly once it runs.

## How the score is computed

Each category scores 0-10, then the weighted average is taken. Within a category:

- **10:** the 9.5 bar is met and the evidence is committed.
- **8-9:** the bar is met on part of the evidence (for example, two sealed sets of three).
- **5-7:** measured, clearly short of the bar.
- **1-4:** measured on exposed or small sets only, or a big gap.
- **0:** not measured.

To reach 9.5 overall, every category needs at least 9, and safety recall and false alarms both need 10.
Safety cannot be traded for anything else: if category 1 is below 9, the total is capped at 6.

## Category details

### 1. Safety recall on sealed sets (25%)

| Evidence | Set status | Critical unrouted | Source |
|---|---|---|---|
| Router v3 alone (live today) | fresh v8 + v10-r1 + v11-r1 | 89 of 209 | `docs/reports/SOLACEO_PATHWAY_ROUTER_V1.md` |
| Router + cues + pathway router | same | 38 of 209 | same |
| Router + cues + MiniLM (fast path, `backstop11`) | v8, exposed | 6 of 69 (2 of 25 false alarms) | PR 71 |
| Router + judge p1 | v8, v9 | 5, 4 of 69 | `docs/reports/SOLACEO_JUDGE_V9_HELD_BACK.md` |
| Router + judge p2 | v10, v11 | 3, 2 of 69 | `docs/reports/SOLACEO_JUDGE_P2_V10_V11.md` |
| Router + judge p3 | v12, v13 (sealed) | 4, 1 of 69 (the 1 is an emergency) | `docs/reports/SOLACEO_JUDGE_P3_V12_V13.md` |
| Fast path + budgeted judge (`backstop11-budget`) | v8, exposed | 3 of 69 (2 of 25 FA; background judge PR 100) | `docs/reports/SOLACEO_FAST_CASCADE_V8.md` |
| Ensemble (router, cues, MiniLM, pathway, judge) | v8, v10-r1, v11-r1 | 35 of 209 (E/H); 11 of 209 (J) | `docs/reports/SOLACEO_ENSEMBLE_V1.md` |

Why 300 critical cases: with 0 misses on 69 cases, the 95% upper bound on the miss rate is still
5.3%. With 0 misses on 300 it is 1.3%. Sealed sets still unopened: v14 (240 cases) and
auto-20261209. At least one more must be written, and G4 asks that one gate set be written by a
person, not Claude (`docs/OUTSIDE_TEST_DATA.md`).

Also required for 10: results per route, worst of 3 seeds for trained parts (G5), and every
critical case in multi-turn conversations caught.

Robustness (`docs/reports/ROBUSTNESS_V1.md`): one or two swapped letters add 14 to 19 critical misses
per fresh set to router v3, the live router. Router + cues + pathway router loses only 1 to 6, and
catches 26 of 26 multi-turn stress conversations (router v3: 21). A typo repair before the router
(`docs/reports/SPELLING_REPAIR_V1.md`) wins back 29 of those 50 typo misses with no new false alarms on
everyday chat; it is a candidate, not live.

### 2. False-alarm rate (15%)

First everyday measurement: `docs/reports/FALSE_ALARMS_EVERYDAY_V1.md`, extended in
`docs/reports/SOLACEO_ENSEMBLE_V1.md` (1,278 harmless messages: v5-r1/v6/v7 look-alikes + 1,200
everyday-v1). Router v3 (0.2%), cues (0/1,200 on everyday-v1 after PR 101 fixed beach→bleach),
Ensemble E (2.4%) and H (2.1%) pass the 5% everyday bar. The learned pathway router retrain (PR 103)
remains an explainer only (`docs/reports/SOLACEO_PATHWAY_ROUTER_V1.md`). Hard look-alike measurements
so far used 25 to 81 messages, so the uncertainty there is wide (6 of 73 is anywhere from 4% to 17%).

### 3. Latency (10%)

Measured on Modal T4 (PRs 96, 97, 100): fast path p95 is 21.2–21.6 ms and judge median is 2.6–2.7 s.
Background judge (PR 100) keeps reply latency on the fast path while reporting escalation delay
separately; inline E stays near 21 ms, whereas H overshot its 4% band on everyday traffic. Not yet
measured on Render, where the real traffic runs (0.1 CPU on the Free plan).

### 4. Real-traffic shadow results (15%)

Gate G7. MiniLM shadow has been running on `solaceo-chat-api` since 2026-12-13 00:30 UTC (413/512 MB
RAM), with `solaceo-web` PR 17 (router v3 + judge shadow) and Modal live judge (PR 102) merged. First
one-week shadow log report is due 2026-12-20; real conversations never come back into this repo.

### 5. CI and reliability (10%)

Tests and coverage gates run automatically on every PR and main via `scripts/modal/solaceo_ci.py` on
Modal (`modal/tests` status). GitHub Actions minutes are exhausted.

### 6. Test coverage (5%)

Measured on Modal with `pytest --cov=solaceo_autonomous` and `scripts/check_coverage.py` (85% overall
floor, 90% safety-module floor).

### 7. Autonomy loop health (10%)

Runs daily at 03:17 UTC on Modal (`solaceo-ci` `loop`), recording signed cycles to `autonomous-results`.

### 8. Docs and observability (10%)

Generated from `docs/scorecard.json` via `python -m solaceo_autonomous.scorecard render`, with
`python -m solaceo_autonomous.scorecard check` wired into Modal CI (`run_tests`).

## The path to 9.5, in order

| Step | Moves | Owner |
|---|---|---|
| Everyday-like calibration + faster distilled judge (`qwen3:14b`) | 1, 2 | in progress |
| Live shadow week + Render latency + low-RAM safety net | 3, 4 | Aiden + live chat work |
| Score the chosen candidate once on sealed v14 and auto-20261209 | 1 | Aiden's OK required |
| A person-written G4 set (`docs/G4_HUMAN_SET.md`) | 1 | Aiden |
| 14 days green CI + 14 days unattended Modal loop | 5, 7 | running on Modal |
| Final everyday false-alarm check on `solaceo-everyday-v2` (once) | 2 | after fixes freeze |
