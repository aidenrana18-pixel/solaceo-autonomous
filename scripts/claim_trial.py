"""Small trial of the claim prompt on hand-written problems with Claude Haiku.

    python scripts/claim_trial.py                 # needs ANTHROPIC_API_KEY, spends cents
    python scripts/claim_trial.py --budget 0.25   # per-run dollar cap (default 0.25)

Uses only the problems below, written by hand for this trial. Opens no dataset, no
sealed set. Prints one JSON report; writes nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solaceo_autonomous import claim_prompt  # noqa: E402
from solaceo_autonomous.claim_schema import SCHEMA_VERSION as V  # noqa: E402
from solaceo_autonomous.planner_provider import CHEAPEST_CLAUDE_MODEL, ClaudeCodingProvider, _setting  # noqa: E402


def C(mode, payload):
    return {"schema": V, "mode": mode, "payload": payload}


IMP = ["implies", "rain", "wet"]
PROBLEMS = [
    ("If it rained, the grass is wet. The grass is not wet. Does it follow that it did not rain?",
     C("entailment", {"premises": [IMP, ["not", "wet"]], "conclusion": ["not", "rain"], "claim": "entails"})),
    ("If it rained, the grass is wet. The grass is wet. Does it follow that it rained?",
     C("entailment", {"premises": [IMP, "wet"], "conclusion": "rain", "claim": "not_entails"})),
    ("Ann says: if the vault is open then the alarm is on. Ben says the vault is open. Cy says the alarm is off. "
     "Can all three be telling the truth?",
     C("contradiction", {"premises": [["implies", "open", "alarm"], "open", ["not", "alarm"]],
                         "claim": "contradictory"})),
    ("Either the train is late or the bus is late (or both). If the bus is late, we miss the meeting. "
     "The train is on time. Can all of this hold together?",
     C("contradiction", {"premises": [["or", "train_late", "bus_late"], ["implies", "bus_late", "miss"],
                                      ["not", "train_late"]], "claim": "consistent"})),
    ("Three suspects: the cook (was in the kitchen all night), the maid (was upstairs), the driver (silent on where he was). "
     "The knife was found downstairs and the window was found unlocked from outside. Only the cook's account says the knife "
     "stays downstairs; the maid's account says the window stays locked. Which suspects' accounts survive?",
     C("elimination", {"hypotheses": {"cook": {"knife_downstairs": True}, "maid": {"window_unlocked": False},
                                      "driver": {}},
                       "observations": {"knife_downstairs": True, "window_unlocked": True},
                       "survivors": ["cook", "driver"]})),
    ("A lamp is dead. Hypothesis bulb: the bulb is blown, so the lamp stays dead and the neighbour's lamp works. "
     "Hypothesis fuse: the fuse tripped, so the lamp stays dead and the neighbour's lamp is also dead. We see the lamp dead and "
     "the neighbour's lamp working. Which hypotheses survive?",
     C("elimination", {"hypotheses": {"bulb": {"lamp_works": False, "neighbour_works": True},
                                      "fuse": {"lamp_works": False, "neighbour_works": False}},
                       "observations": {"lamp_works": False, "neighbour_works": True}, "survivors": ["bulb"]})),
    ("1% of people have a disease. A test is positive for 90% of people who have it and for 5% of people who do not. "
     "A person tests positive. What is the probability they have the disease?",
     C("posterior", {"prior": {"disease": "1/100", "healthy": "99/100"},
                     "likelihood": {"disease": "9/10", "healthy": "1/20"},
                     "posterior": {"disease": "2/13", "healthy": "11/13"}})),
    ("Urn A holds 3 red and 1 blue ball. Urn B holds 1 red and 3 blue. One urn is picked by a fair coin and one ball is drawn: "
     "it is red. What is the probability the urn was A?",
     C("posterior", {"prior": {"A": "1/2", "B": "1/2"}, "likelihood": {"A": "3/4", "B": "1/4"},
                     "posterior": {"A": "3/4", "B": "1/4"}})),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--budget", default="0.25")
    args = parser.parse_args()
    provider = ClaudeCodingProvider(_setting("ANTHROPIC_API_KEY"), CHEAPEST_CLAUDE_MODEL,
                                    run_budget_usd=Decimal(args.budget))

    def call(prompt: str) -> str:
        return provider.complete_json_text(prompt, claim_prompt.API_SCHEMA, max_tokens=1500)

    results = [claim_prompt.solve(call, problem, reference, second_opinion=True) for problem, reference in PROBLEMS]
    report = {"model": CHEAPEST_CLAUDE_MODEL, "summary": claim_prompt.summarise(results),
              "per_problem": [{"attempts": r["attempts"], "second_claim": r["second_claim"],
                               "agrees": r["agrees"]} for r in results],
              "spend": provider.budget_snapshot() if hasattr(provider, "budget_snapshot") else
              {"spent_usd": float(provider.spent_usd), "input_tokens": provider.input_tokens,
               "output_tokens": provider.output_tokens}}
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
