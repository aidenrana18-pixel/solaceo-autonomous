# ProofWriter, second study: 120 fresh questions (Phases 8 and 10)

**Result: Solaceo 120/120, direct Haiku 106/120.** 14 questions only Solaceo got right, none
only direct got right. Exact McNemar p = 0.00012.

| | Direct | Solaceo |
|---|---|---|
| Correct | 106 / 120 (88.3%) | **120 / 120 (100%)** |
| Wilson 95% interval | 81.4%–92.9% | 96.9%–100% |

By label:

| Label | Direct | Solaceo |
|---|---|---|
| True | 36 / 40 | 40 / 40 |
| False | 32 / 40 | 40 / 40 |
| Unknown | 38 / 40 | 40 / 40 |

**Design**
- **Source.** The official AI2 ProofWriter V2020.12.3 OWA depth-5 test file, the same archive
  as the first study.
- **Seed.** 2155104907772885869, drawn after the code change was committed (511ec0f).
- **Sample.** 40 questions per label, one question per theory. True and False questions have
  proof depth 3 or more.
- **Freshness.** The 18 theories from the first study are excluded.
- **Manifest SHA-256.** `c9975bc4…eec6b`.

**Arms.** Both arms use claude-haiku-5-5 with the same prompt and a 5,000-token ceiling, and
their call order is randomized within each pair.
- *Direct* returns a label.
- *Solaceo* returns a Horn-rule formalization and derives the label by forward chaining. The
  only change from the first study: if the solver rejects a formalization, the model gets one
  retry, shown the solver's error message but never the answer. This happened once, and the
  repaired answer was correct.

**Grading.** On a network-blocked Modal CPU worker:
https://modal.com/apps/abhirana2402/main/ap-s3PzE9q2l5dU5aBeqXKP7N

**Cost.** USD 0.069 of Haiku, with a cap of $0.40. Inference took about 90 seconds with 8
workers.

**Caveats**
- ProofWriter is public, and the model may have seen it.
- The balanced sample is not the natural label distribution.
- The solver checks the formalization's logic, not whether it faithfully matches the English
  text. A wrong translation can still produce a wrong label; that just never happened here.
- Only the manifest (IDs) and the aggregate scorecard are committed. Questions and labels stay
  out of git.
