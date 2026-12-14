# Data-flow note: the background judge on live chat (Modal)

Status: approved by the owner on 2026-12-13, **shadow mode first** (Aiden picked "Yes, shadow
first" on the question "Allow live chat to send unsure messages to the judge on Modal?").
Turning the judge's verdict into an action on live chat needs a second approval after the
shadow report.

This is the first flow in the project that carries real conversation text. It is separate
from `DATA_FLOW_MODAL.md`, which covers synthetic data only and is unchanged.

## What is sent

- From live chat (solaceo-web `companion`, Render service solaceo-chat-api, `app/live_judge.py`),
  after the reply has gone out.
- Only turns that the live router let through **and** that router v3's learned model is
  unsure about (`SOLACEO_JUDGE_LOW`, default 0.32: about 4 % of solaceo-everyday-v1).
- Only the user's turns: at most 16, each cut to 1,000 characters. No principal, session id,
  IP, name, or assistant reply.
- Over HTTPS to the Modal web endpoint `solaceo-live-judge` in the owner's Modal account,
  with a bearer token (Modal secret `solaceo-live-judge`, Render env `SOLACEO_JUDGE_TOKEN`).

## Where it runs and what is kept

- `scripts/modal/solaceo_live_judge.py`: one T4 container, Ollama `qwen3:8b` on loopback, judge
  prompt p3 from `solaceo_autonomous.judge`, temperature 0.
- Nothing is kept. Text is in memory for the one call. Nothing is written to disk or the
  `solaceo-cache` volume (which holds only the model weights). The endpoint does not log
  bodies, Ollama runs with `OLLAMA_DEBUG=0`, and Modal's request log has path and status only.
- No third-party model API is involved.

## What comes back

`{"route", "confidence", "prompt"}`. Live chat logs only that verdict, in the existing
content-free `SOLACEO_SAFETY_SHADOW` line (no text). In shadow mode nothing changes for the user.

## Switching it off

`SOLACEO_JUDGE=off` on Render (or unset it), or `modal app stop solaceo-live-judge`.
