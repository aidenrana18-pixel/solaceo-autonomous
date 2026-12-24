# Tool use: check calls and results, retry only when safe (2026-12-22)

**Result:** on 56 held-out simulated tasks, scored once on frozen code with Qwen2.5-3B (free, CPU), the new loop passed
**48**, the current Phase 8 loop **8**. 40 tasks gained, 0 lost (exact McNemar p < 0.0001). A task passes when the final
state is exactly right and the system says correctly whether the request was completed.

| Held-out, n = 56 | Current | New |
|---|---:|---:|
| Passed, Qwen2.5-3B | 8 | 48 |
| Action done twice | 9 | 0 |
| Said "done" when it was not | 8 | 0 |
| Passed, scripted caller (no model) | 12 | 52 |

**Tool shortlist** (594 held-out MetaTool requests, 199 tools): the right tool is in the top 10 for 74.7% using
descriptions only, and 91.4% when 12 past requests per tool are added.

## Limits

- The tasks, faults and tools are simulated and written by the same author as the code. They are 4 domains x 2 requests x 7
  fault types, so the 56 tasks are not independent and the p-value overstates certainty.
- Not all of the gain is retry logic. With no fault at all the 3B model passed 1 of 8 in the current loop and 7 of 8 in the
  new one, because the new prompt asks for every part of the request at once. The scripted row isolates checking and
  retrying; it has no such prompt effect. A stronger model would probably gain less from the prompt.
- All 8 misses are two requests. For Z4, 6 of its 7 fault variants failed with the model. For HB55, the tool's vague
  "An unknown error occurred" was treated as final, so it stopped and did not claim success. The code was not changed after this.
- The shortlist figures show only that the right tool is offered. Whether a model then picks better is **not measured**: that
  run was stopped unfinished. Without past requests, a shortlist of 10 drops the right tool a quarter of the time.
- `read_back` must name a reader that shows changes at once. A delayed reader could cause a double write.
- Nothing in Solaceo's live paths uses this yet. BFCL (campaign 4) was not opened and `campaign/bfcl.py` is unchanged.

Reproduce: `scripts/eval_tool_use.py` and `scripts/eval_tool_choice.py` (usage in each file).
