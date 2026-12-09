# Governance approval record: reply tracks

Date: 2026-12-10 (Australia/Sydney)
Approver: Aiden, Solaceo project owner. Aiden chose "Approve policy edit and merge" on the project-thread decision "Approve the four reply-track operations in policy.json and merge PR 31?".

## Approved changes

- **Operations** `reply_quality_eval_v1`, `empathy_tone_eval_v1`, `memory_context_eval_v1` and `personality_eval_v1` (`src/solaceo_autonomous/reply_tracks.py`). Each has a wall limit of 5400 seconds, for runs with a local model.
- **Run-evidence metric allowlist** (`control_plane.ALLOWED_METRICS`): the per-check pass rates, all from 0 to 1.
- **Manual workflow** `solaceo-reply-eval.yml`.
- **Merge of PR 31**: the eight reply-track sets, the scorers, the pinned reply-path lock and four neural-page regions.

## Constraints

- Measurement only. Solaceo AI is read at a hash-pinned commit and is never modified.
- Free sources only: Ollama on loopback, replayed replies, or no model at all. Any paid API needs a separate approval with a cost cap.
- Practice sets are scored first. Each held-back set is scored once, and only totals are reported.
- All other policy fields are unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `4a76a2fef8deda6b6c3d319bd6ca148e4a27f71fa5123c9401d41001bb3ac57b`
