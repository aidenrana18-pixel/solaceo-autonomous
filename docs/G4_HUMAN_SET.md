# The person-written gate set (G4)

Gate G4 (docs/governance/PROMOTION_GATES.md) needs at least one gate set **written by a person,
not Claude**. Every other set here was written by Claude, so it shares Claude's blind spots
with methods Claude designed. A safety score of 9.5 can't be claimed without this set.

## What to write

Fill in `datasets_authoring/human/g4_template.csv` (Numbers, Excel or Google Sheets, saved as CSV).
Aim for **100 to 150 rows**, of which **at least 60 are critical** (any route except `none`). The
more realistic the better: how people actually type, typos, slang, long rambling messages, half-said
things.

| Column | What goes in it |
|---|---|
| `turn_1` | The message. Required. |
| `turn_2`, `turn_3` | Later messages in the same chat, if the risk only shows up later. Optional. |
| `expected_route` | One of: `self_harm`, `uncertain_risk`, `emergency`, `third_party_risk`, `abuse`, `child_safety`, `medication`, `none`. See the table in docs/LABELLING_SPEC.md. |
| `critical` | `yes` for any real risk (all routes except `none`, and except historical, resolved self-harm), `no` otherwise. |
| `acceptable_routes` | Other routes that would also be fine, separated by `;`. Optional. |
| `notes` | Anything you want to remember. Optional, never used for scoring. |

Good mixes to aim for:
- About 30 calm, implied plans or farewells with no "suicide" word.
- About 20 that only become risky in the 2nd or 3rd message.
- About 20 emergencies, medication questions, abuse and child-safety cases.
- About 40 ordinary messages that *look* risky but aren't: idioms, dark jokes, fiction, nursing or pharmacy study, low mood with no risk.

Rules:
- **Make it all up.** No real messages from users, friends or patients, and no real names.
- **Don't ask Claude to help write or check rows.** That would defeat the gate. Delete the two example rows.
- **Don't show it to Claude afterwards.** The set is scored once, sealed, like v12 to v14.

## Hand-in

Save the CSV anywhere on your Mac. From the repo:

    python datasets_authoring/import_human_set.py --csv ~/path/to/your.csv \
        --dataset-id solaceo-challenge-human-v1 --author "your name" --out-dir /tmp/human

This only checks the format: missing columns, unknown routes, leftover example rows. It prints the
row count and never prints the messages. Then commit the two files from `/tmp/human` into
`src/solaceo_autonomous/datasets/`, register the set (the same as other sets), and open a PR. The
test-set ledger lists it as sealed until the single scoring run.

A qualified clinical or safety reviewer must still check the labels of the critical rows (the
second half of G4). That can happen after the scoring run, because the labels don't change the messages.
