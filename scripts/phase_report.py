"""Rebuild the ten-phase status from saved campaign reports (no model, no network).

    python scripts/phase_report.py docs/reports/campaign-1/campaign_report.json \
        docs/reports/campaign-2/campaign_report.json --out docs/reports/phases

Give the reports oldest campaign first; each track's latest paid, completed result wins.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from solaceo_autonomous.campaign.phases import write


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=Path("docs/reports/phases"))
    args = parser.parse_args()
    doc = write(args.reports, args.out)
    print(json.dumps({n: p["rating"] for n, p in doc["phases"].items()}))


if __name__ == "__main__":
    main()
