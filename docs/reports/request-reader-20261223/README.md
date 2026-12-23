# Plain-English requests for the joined agent (23 December 2026)

**Result:** `request_reader.py` turns a plain request into the joined agent's structured one, with rules only (no model, $0).
On 1,374 held-out move requests written by crowd workers it gave the recorded goal for **47%** at once and for **65%** after
its own questions were answered. It asked about 24% and gave another goal for 11%. By my reading, about 1% were real
misreadings; in the rest the sentence itself does not say what the record says. On my own 84 held-out requests for a
delivery site it read 40 of 43 clear ones, and acted on none of the 41 it must not act on.

"Take the red box to wherever Ann's son works, then tell the team" now runs through the agent from text to finished work.

## How it behaves

- Every word must be accounted for. "not", "unless", "by Friday", "except" or an unknown name makes it ask.
- It tries every way to read the sentence. If two mean different work, it asks. An unclear name comes back with its options.
- It reads places by name or by a remembered fact (work or home, also of a relative), several moves, "it/there/them",
  copies and counts, states (hot, clean, sliced), things inside containers, one final message, and "if the rules allow it".
- The request can ask for the rules to be checked, but cannot supply them. Without rules from the caller it asks.
- `carry_out_text(agent, text, vocabulary, policy=...)` runs the safety check on the text first, then reads, then acts.
  `Reading.notes` and the agent's trace say what was passed over ("the site does not record "blue"").

## Held-out results, scored once with the code frozen (commit "Frozen here")

| Set | n | Right | Asked | Other goal |
|---|---:|---:|---:|---:|
| ALFRED move requests, first reply | 1,374 | 650 | 618 | 106 |
| ALFRED move requests, after its questions are answered | 1,374 | 896 | 328 | 150 |
| Same, only wordings that are not in the practice split, after answers | 1,062 | 615 | 317 | 130 |
| ALFRED work it has no words for (look at something under a lamp): should ask | 267 | 266 asked | | 1 |
| Delivery site, clear requests, carried out by the agent | 43 | 40 | 3 | 0 |
| Delivery site, must not be acted on | 41 | 41 asked | | 0 |

- **ALFRED** (MIT licence): people described what a household robot did, so many sentences leave out part of the recorded
  goal ("Put an apple in the trash", recorded as a heated apple slice). The simulated person answers only with names from the record.
- **The other-goal cases:** I read all 151 (150 plus the lamp one). In 12 the reader misread the words: 5 dropped a container or a
  surface ("Move a knife in a cup to the sink" moved only the knife), 2 lost ", on the counter", and 5 took a counted or learned
  name wrongly ("CDs" as one). One reader, me, and I wrote the code; the texts are printed by the script, so anyone can check.
- **Delivery site:** I wrote both lists before the code, but I knew them while building, so this is weak evidence.

## Changed after scoring

Containers and ", on the counter" now lead to a question, and the three missed site wordings are read. The same sets then give 896
right, 340 asked, 138 other, and 43 of 43. That is a repeat on used sets, not new evidence. **Both held-out sets are now used.**

## A gap found in the joined agent

A note on where Ann works and one on where she lives counted as a conflict, so the agent asked needlessly. `Fact.unrelated` now names
wording that answers another question; the reader fills it in. Requests that do not use it behave as before. A real conflict still stops it.

## Limits

- Each site needs a `Vocabulary`: its things, places, people and kinds of remembered place. The household names were counted from
  ALFRED's practice split, and some were learned wrongly ("pepper" as a tomato).
- The site is simulated. Nothing here was tried with real users or real tools.
- English only, one request at a time, up to 1,000 characters. No spelling repair, no dates or deadlines, no conditions other than the rules.
- "First A, then B" is accepted, but only where everything ends up is kept, not the order. The notes say so.
- "Leave the crate in York" is read as "the crate should be in York", so it would be moved there.
- The caller must pass the site's rules. Without them, and without "if allowed" in the text, the agent acts with no rules check.

## Reproduce

    PYTHONPATH=src python scripts/eval_request_reader.py site benchmarks/plain_requests/heldout.txt
    PYTHONPATH=src python scripts/eval_request_reader.py alfred DIR valid_unseen --show 50

DIR holds ALFRED's json_2.1.0 (36 MB, https://ai2-vision-alfred.s3-us-west-2.amazonaws.com/json_2.1.0.7z). Seconds per run, $0.
