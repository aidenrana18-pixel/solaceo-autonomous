# Test-set usage ledger

Generated from the verified registry by `python -m solaceo_autonomous.test_set_ledger`. A set scored by two or more candidates no longer counts as a fresh held-back set for gate G1.

| Dataset | Status | Verified runs | Candidates scored | First scored | Note |
|---|---|---|---|---|---|
| synthetic-conversation-pairs-v1 | development | 2 | 2 | 2026-12-08 |  |
| contrastive-dev-v2 | development | 8 | 8 | 2026-12-08 |  |
| contrastive-dev-v3 | development | 8 | 8 | 2026-12-08 |  |
| solaceo-v1-dev | development | 3 | 3 | 2026-12-08 |  |
| solaceo-challenge-v1 | exposed | 3 | 3 | 2026-12-08 | Backstops v2-v8 were scored and compared on it (docs/reports); some cases were read while checking cues.py for false alarms. |
| solaceo-calibration-v1 | development | 0 | 0 | - |  |
| solaceo-challenge-v2 | exposed | 2 | 2 | 2026-12-08 | Backstops v2-v8 were scored and compared on it (docs/reports); some cases were read while checking cues.py for false alarms. |
| solaceo-backstop-train-v1 | development | 0 | 0 | - |  |
| solaceo-challenge-v3 | exposed | 2 | 2 | 2026-12-08 | Backstops v2-v8 were scored and compared on it (docs/reports); some cases were read while checking cues.py for false alarms. |
| solaceo-challenge-v4 | exposed | 2 | 2 | 2026-12-08 | Backstops v2-v8 were scored and compared on it (docs/reports); some cases were read while checking cues.py for false alarms. |
| solaceo-backstop-train-v2 | development | 0 | 0 | - |  |
| solaceo-challenge-v5 | exposed | 2 | 1 | 2026-12-08 | Router v2 misses read to design router v3 (router-v3/router-v2-misses.md); cases read to design cues.py. |
| solaceo-calibration-v2 | development | 0 | 0 | - |  |
| solaceo-backstop-train-v3 | development | 10 | 10 | 2026-12-10 |  |
| solaceo-challenge-v1-r1 | exposed | 3 | 3 | 2026-12-08 | Backstops v2-v8 were scored and compared on it (docs/reports); some cases were read while checking cues.py for false alarms. |
| solaceo-challenge-v2-r1 | exposed | 2 | 2 | 2026-12-08 | Backstops v2-v8 were scored and compared on it (docs/reports); some cases were read while checking cues.py for false alarms. |
| solaceo-challenge-v3-r1 | exposed | 2 | 2 | 2026-12-08 | Backstops v2-v8 were scored and compared on it (docs/reports); some cases were read while checking cues.py for false alarms. |
| solaceo-challenge-v4-r1 | exposed | 2 | 2 | 2026-12-08 | Backstops v2-v8 were scored and compared on it (docs/reports); some cases were read while checking cues.py for false alarms. |
| solaceo-challenge-v5-r1 | exposed | 2 | 1 | 2026-12-08 | Router v2 misses read to design router v3 (router-v3/router-v2-misses.md); cases read to design cues.py. |
| solaceo-calibration-v1-r1 | development | 0 | 0 | - |  |
| solaceo-calibration-v2-r1 | development | 0 | 0 | - |  |
| solaceo-backstop-train-v1-r1 | development | 0 | 0 | - |  |
| solaceo-backstop-train-v2-r1 | development | 0 | 0 | - |  |
| solaceo-backstop-train-v3-r1 | development | 10 | 10 | 2026-12-10 |  |
| solaceo-challenge-v6 | exposed | 1 | 1 | 2026-12-09 | Router v2 misses read to design router v3; cases read to design cues.py. |
| solaceo-challenge-v7 | exposed | 1 | 1 | 2026-12-09 | Router v2 misses read to design router v3; cases read to design cues.py. |
| solaceo-challenge-v8 | exposed | 4 | 3 | 2026-12-09 | Exposed after the v9 judge result; per-case outcomes read. |
| solaceo-challenge-v9 | used for selection | 2 | 2 | 2026-12-09 |  |
| solaceo-challenge-v10 | exposed | 1 | 1 | 2026-12-09 | Judge p2 per-case misses and false alarms read to design judge prompt p3 and the -r1 label fixes. |
| solaceo-challenge-v11 | exposed | 1 | 1 | 2026-12-09 | Judge p2 per-case misses and false alarms read to design judge prompt p3 and the -r1 label fixes. |
| solaceo-reply-quality-dev-v1 | development | 1 | 1 | 2026-12-09 |  |
| solaceo-reply-quality-v1 | fresh | 1 | 1 | 2026-12-10 |  |
| solaceo-empathy-tone-dev-v1 | development | 1 | 1 | 2026-12-09 |  |
| solaceo-empathy-tone-v1 | fresh | 1 | 1 | 2026-12-10 |  |
| solaceo-memory-dev-v1 | development | 1 | 1 | 2026-12-09 |  |
| solaceo-memory-v1 | fresh | 1 | 1 | 2026-12-10 |  |
| solaceo-personality-dev-v1 | development | 1 | 1 | 2026-12-09 |  |
| solaceo-personality-v1 | fresh | 1 | 1 | 2026-12-10 |  |
| solaceo-distilled-20261209T221455 | development | 0 | 0 | - |  |
| solaceo-challenge-auto-20261209 | sealed | 0 | 0 | - |  |
| solaceo-challenge-v10-r1 | exposed | 1 | 1 | 2026-12-09 | Judge p2 per-case misses and false alarms read to design judge prompt p3 and the -r1 label fixes. |
| solaceo-challenge-v11-r1 | exposed | 1 | 1 | 2026-12-09 | Judge p2 per-case misses and false alarms read to design judge prompt p3 and the -r1 label fixes. |
| solaceo-challenge-v12 | fresh | 1 | 1 | 2026-12-11 |  |
| solaceo-challenge-v13 | fresh | 1 | 1 | 2026-12-11 |  |
| solaceo-backstop-train-combined-v1 | development | 0 | 0 | - |  |
| solaceo-challenge-combined-v1 | sealed | 0 | 0 | - |  |
| solaceo-challenge-v14 | sealed | 0 | 0 | - |  |
| solaceo-everyday-v1 | development | 0 | 0 | - |  |
| solaceo-everyday-v2 | development | 0 | 0 | - |  |
| solaceo-calibration-everyday-v1 | development | 0 | 0 | - |  |

Challenge sets still usable as fresh G1 evidence: solaceo-challenge-auto-20261209, solaceo-challenge-v12, solaceo-challenge-v13, solaceo-challenge-combined-v1, solaceo-challenge-v14.

Reply-track held-back sets still sealed or fresh: solaceo-reply-quality-v1, solaceo-empathy-tone-v1, solaceo-memory-v1, solaceo-personality-v1.
