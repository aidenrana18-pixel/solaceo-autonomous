#!/usr/bin/env bash
# Run the unit tests on this Mac with no GitHub Actions at all: the same check as the
# "Solaceo tests" workflow. Works offline once the dependencies are installed.
#
#   bash scripts/mac/run_ci_local.sh            # all tests
#   bash scripts/mac/run_ci_local.sh -k cycle   # extra arguments go to pytest
set -euo pipefail
cd "$(dirname "$0")/../.."

PY=""
for c in python3.13 python3.12 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then PY="$c"; break; fi
done
[ -n "$PY" ] || { echo "Python 3.12 or newer is needed: install it from https://www.python.org/downloads/macos/"; exit 1; }

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q -e ".[dev]" numpy   # two tests need numpy
if [ "$#" -eq 0 ]; then
  # Full run: also enforce the coverage floors (docs/SCORECARD.md, category 6).
  .venv/bin/python -m pytest -q --cov=solaceo_autonomous --cov-report=json:.coverage.json
  .venv/bin/python scripts/check_coverage.py .coverage.json
else
  .venv/bin/python -m pytest -q "$@"
fi
