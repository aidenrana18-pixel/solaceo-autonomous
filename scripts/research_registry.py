"""Build the Stage C research registry from saved campaign reports (no model, no network).

    python scripts/research_registry.py docs/reports/campaign-*/campaign_report.json --out docs/reports/research

Writes registry.json (experiments, replications, priors, prediction score, open questions) and REGISTRY.md.
Freeze a new campaign with `scripts/campaign.py freeze ... --research-registry docs/reports/research/registry.json`
to order its improvement rounds by expected gain per unit cost. Only paid tracks count as evidence.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solaceo_autonomous.campaign import research


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=Path("docs/reports/research"))
    args = parser.parse_args()
    registry = research.build_registry(json.loads(p.read_text()) for p in sorted(args.reports))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "registry.json").write_text(json.dumps(registry, indent=1, sort_keys=True) + "\n")
    (args.out / "REGISTRY.md").write_text(research.markdown(registry))
    print(json.dumps({"experiments": len(registry["experiments"]), "open_questions": len(registry["open_questions"]),
                      "by_option": registry["priors"]["by_option"]}))


if __name__ == "__main__":
    main()
