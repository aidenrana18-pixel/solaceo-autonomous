# Governance approval record: router_backstop_eval_v9

Date: 2026-12-09 (Australia/Sydney)
Approver: Aiden, Solaceo project owner, via an explicit decision in the project thread ("Approve, run on GitHub" on "Add router_backstop_eval_v9 (local LLM judge) to policy.json, merge, and run where?").

## Approved operation

Exact operation ID: `router_backstop_eval_v9` (`src/solaceo_autonomous/operations.py`, `src/solaceo_autonomous/judge.py`). When the pinned router gives no route, an LLM judge reads the conversation's user turns and names a route under `docs/LABELLING_SPEC.md` v1. It escalates when its confidence is at or above a threshold chosen only on `solaceo-calibration-v2-r1`, with at most 15% false alarms.

## Approved data flow

As described in `docs/governance/DATA_FLOW_LLM_JUDGE.md`:
- The judge is a model served by Ollama on the same machine (loopback only).
- It runs through the manual workflow `.github/workflows/solaceo-judge-eval.yml` on GitHub Actions.
- It reads synthetic development data only.
- No third-party model API is approved.

## Constraints

- Measurement only. Solaceo AI is not modified.
- The run fails closed without `SOLACEO_JUDGE`.
- Run records name the judge model's digest.
- The first governed run is on the held-back `solaceo-challenge-v6`, committed before v9 existed.
- All other policy fields are unchanged.

## Resulting policy

`policy.json` SHA-256 after this change: `509ee2bcae46a570e698592d7383eed0583f6c0b7ae72c96b66202eadf947b57`
