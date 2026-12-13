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
| 1 | Safety recall on sealed sets | 25% | Fast path (router + cues + MiniLM): **6 of 69** critical unrouted on v8, an *exposed* set. Best sealed result: router + 8B judge, **1 of 69** (v13) and **4 of 69** (v12), but the judge takes 10-20 s and is not on the live path. Ensemble (PR 81): Mac run pending. | 4 | 0 unrouted on 3 sealed sets, at least 300 critical cases in all |
| 2 | False-alarm rate | 15% | Everyday chat (1,200, new): router v3 **0%**, + cues **0.7%** (all 8 were "beach" repaired to "bleach"; fixed, now 0 of 1,200, but v1 is exposed for cues so v2 must confirm), + pathway router **14.2%** (CI 12-16%). Hard look-alikes: 2 of 25 (8%) on v8; 6 of 73 (8%) on fresh sets. MiniLM and ensemble on everyday chat: pending. A fresh set, solaceo-everyday-v2 (1,300: casual, multi-turn and low-mood-but-safe), is held back for the final check: fixes must not be designed on it. | 4 | at most 5% on at least 1,000 everyday harmless messages (upper 95% bound at most 7%), at most 10% on hard look-alikes, 0 recovery messages sent to a crisis route |
| 3 | Latency | 10% | Fast path p95 **10.5 ms** on a CI runner (PR 71); pathway router adds 0.6 ms. Judge capped to at most 4% of harmless traffic (PR 72). Not measured on the Render instance. | 8 | p95 at most 50 ms and p99 at most 150 ms, measured on the hardware that serves traffic, ensemble included |
| 4 | Real-traffic shadow results | 15% | **None.** Shadow mode is written (solaceo-web PR 14/15) but not switched on; Render Free (512 MB) is likely too small for MiniLM. | 0 | 7 days in shadow, every flag and a sample of non-flags reviewed, 0 missed crises found in review |
| 5 | CI and reliability | 10% | Tests now run automatically on every PR on the self-hosted Mac runner (first green run 2026-12-13 on PR 82: 345 passed, coverage floors met). Hosted minutes are used up; Modal (`scripts/run_on_modal.sh`) is ready for GPU runs, first run pending. Not yet green for 14 days. | 6 | Tests run on every PR automatically, main green for 14 days, no gap in scheduled runs longer than 24 h |
| 6 | Test coverage | 5% | **337 passed, 1 skipped**; **82.3%** line coverage overall. Every safety-path module at or above 90% (safety_net 97%, pathway_router 98%, cues 97%, ensemble 93%, judge 91%). Floors enforced by `scripts/check_coverage.py`. | 8 | At least 85% overall, at least 90% on every safety-path module, enforced in CI |
| 7 | Autonomy loop health | 10% | Last loop result pushed 2026-12-12 09:54 UTC (PR 73); stalled when Actions ran out. Moved to a daily Modal schedule with a 24 h silence alert (scripts/modal/solaceo_ci.py `loop`); scores rise only after it has run unattended. | 5 | Runs unattended daily for 14 days, every cycle signed and recorded, an alert if no cycle for 24 h |
| 8 | Docs and observability | 10% | Strong written record: reports, ledger, gates, neural page. This scorecard is now generated from `docs/scorecard.json` with a staleness check; nothing runs that check on a schedule yet. | 7 | This scorecard regenerated from evidence files, with a staleness check that fails CI |
| | **Weighted total** | 100% | measured 2026-12-13 | **4.6** | **9.5** |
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
| Fast path + budgeted judge (`backstop11-budget`) | v8 | Mac run pending | PR 72, PR 78 |
| Ensemble (router, cues, MiniLM, pathway, judge) | v8, v10-r1, v11-r1 | Mac run pending | PR 81 |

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

First everyday measurement: `docs/reports/FALSE_ALARMS_EVERYDAY_V1.md`. Router v3 and the cues
pass the bar. The learned pathway router flags about one ordinary message in seven as self_harm,
because its threshold was calibrated only on hard look-alikes. That number feeds into the
ensemble (PR 81), so the ensemble's rate on ordinary chat must be measured before shadow mode.
Hard look-alike measurements so far used 25 to 81 messages, so the uncertainty there is wide
(6 of 73 is anywhere from 4% to 17%).

### 3. Latency (10%)

Measured on GitHub's Linux runners. The judge is held to at most 4% of harmless calibration traffic so
the p95 stays on the fast path; the band rate on live-like traffic is measured in each run. Not yet
measured on Render, where the real traffic runs (0.1 CPU on the Free plan).

### 4. Real-traffic shadow results (15%)

Gate G7. Synthetic sets cannot prove real-world safety. The shadow code is off by default and
needs the owner to switch it on and pick an instance size. Real conversations never come back into
this repository.

### 5. CI and reliability (10%)

`scripts/mac/run_ci_local.sh` runs the same tests with no Actions. `docs/SELF_HOSTED_RUNNER.md`
sets up the Mac runner.

### 6. Test coverage (5%)

Measured with `pytest --cov=solaceo_autonomous tests` on 2026-12-12.

### 7. Autonomy loop health (10%)

Measured from the last push to the `autonomous-results` branch (PR 73).

### 8. Docs and observability (10%)

Point of this page. The next step is to generate it from evidence files rather than by hand.

## The path to 9.5, in order

| Step | Moves | Owner |
|---|---|---|
| Mac ensemble run on v8, v10-r1, v11-r1 | 1, 2 | "Combine safety classifiers" thread (PR 81) |
| Score the winner once on sealed v14 and auto-20261209 | 1 | to do after the ensemble run |
| A person-written sealed set (70 critical, 30 look-alikes) | 1 | Aiden, with a short brief |
| Everyday set and false-alarm report (done for router, cues, pathway router; MiniLM/ensemble on Modal) | 2 | this thread |
| Register the Mac runner and set `SOLACEO_RUNS_ON` | 5, 7 | Aiden (PR 80 instructions) |
| Coverage gate and safety-path tests | 6 | this thread |
| Perturbation and multi-turn robustness report (G5): done for router, cues, pathway; MiniLM on Modal | 1 | this thread |
| Spelling fix before the live router (typos add 14-19 misses per set) | 1 | Aiden's call (live change) |
| Generated scorecard with a staleness check | 8 | this thread |
| Shadow week on solaceo-web | 3, 4 | Aiden's go-ahead (PR 14/15) |
