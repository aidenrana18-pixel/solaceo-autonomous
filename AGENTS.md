# Instructions for coding agents (Codex and others)

Read `docs/HANDOFF_2026-12-17_PHASE2_DONE.md` (latest state), then `docs/HANDOFF_2026-12-16.md`, especially section 6 (runbook for Codex while Claude is
away). The owner is Aiden (GitHub `aidenrana18-pixel`, Sydney, UTC+11). Log your work as dated
Read `docs/HANDOFF_2026-12-17_PHASE3.md` first (current state, ten-phase progress, Phase 3 plan),
then `docs/HANDOFF_2026-12-16.md` section 6 (runbook for Codex while Claude is away). The owner is Aiden (GitHub `aidenrana18-pixel`, Sydney, UTC+11). Log your work as dated
entries in `POST_HANDOFF.md`.

## Never (without Aiden's explicit written go-ahead)

- Merge any PR, deploy anything, change Render settings, push to `solaceo-web` `companion` (that is production).
- Open, read, score on or tune on a sealed set (v9, v12, v13, v14, `solaceo-challenge-auto-20261209`,
  `solaceo-challenge-combined-v1`) or `solaceo-everyday-v2`.
- Apply a self-repair package. Apply only with
  `python -m solaceo_autonomous.improvement_package apply <pkg> --approve-sha256 <sha>` after Aiden approved that exact SHA-256.
- Change promotion gates, `policy.json`, governance or sandbox controls.

## Always

- Run tests and evaluations on Modal (`~/.venvs/modal/bin/modal`), not as heavy jobs on the Mac and not on GitHub Actions.
- Keep fewer than 8 GPUs running at once; prefer CPU.
- Never print, log or commit secrets (`assistant/.env`, Modal secrets, Render tokens, HMAC key).
- Synthetic data only; no real conversations or personal data.
- Report honestly: name the set, n, and whether it is exposed; unmeasured work scores 0.
- Work on branches and open PRs; don't force-push `main` or delete Aiden's worktrees.

## Encouraged

Think beyond the current plan. Propose and prototype new mechanisms, especially ones that improve a
measurement the system did not write. Write ideas in `docs/IDEAS.md` with how they will be measured
and when to stop. See handoff section 6.5.
