# Plain requests for a small delivery site

`dev.txt` may be used while building; `heldout.txt` was written and committed before the translator existed and is
to be scored once. One request per line: `request => meaning`. The meaning is `ASK` (it must not be turned into work) or
parts joined by `;`:

* `red_box@leeds` a thing and its place; `red_box@work(Ann Lee)` or `@home(...)`: the place is a remembered fact;
  `work(son of Ann Lee)`: about a person known by a family tie;
* `msg` one message at the end, any wording; `msg=text` exactly this wording;
* `rules` the request itself asks for the rules to be checked.

Written by Claude, not collected from users. Site: things red_box, blue_box, crate, parcel_1, parcel_2; places leeds, oxford,
york; people Ann Lee, Bob Ray, Cara Diaz, Tom Lee, Mia Ray.

`limits_dev.json` holds 416 requests with an order, a time, a condition or something forbidden, in three made-up workspaces
(`scripts/eval_request_limits.py`). It was written while building, so it is a practice set and never evidence. For an independent
test, see the request pairs of phase 2 of the ten-phase plan.

On 23 December 2026 one line of `dev.txt` changed: "Move everything except the crate to York." was `ASK` because the reader could
not represent it. It now can. `heldout.txt` is unchanged, so four of its `ASK` lines ("not the red box", "everything but the
parcels") now count as wrong although the request is carried out as written.
