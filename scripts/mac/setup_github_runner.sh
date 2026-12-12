#!/usr/bin/env bash
# Turn this Mac into a self-hosted GitHub Actions runner for solaceo-autonomous.
# Jobs on a self-hosted runner use no GitHub Actions minutes, so the loop, evals and tests
# keep running when the hosted minutes are used up. No Homebrew needed.
#
# 1. On GitHub: repository Settings > Actions > Runners > New self-hosted runner.
#    Copy the token from the "Configure" box (the long string after --token). It expires in an hour.
# 2. Run:   bash scripts/mac/setup_github_runner.sh <token>
# 3. Set the repository variable SOLACEO_RUNS_ON to  ["self-hosted","solaceo-mac"]
#    (Settings > Secrets and variables > Actions > Variables). Delete it to go back to hosted runners.
#
# The runner starts at login and runs in the background (a launchd agent). Stop it with
#   cd ~/actions-runner-solaceo && ./svc.sh stop        Remove it: ./svc.sh uninstall && ./config.sh remove
set -euo pipefail

REPO_URL="https://github.com/aidenrana18-pixel/solaceo-autonomous"
DIR="${RUNNER_DIR:-$HOME/actions-runner-solaceo}"
NAME="${RUNNER_NAME:-solaceo-mac}"
TOKEN="${1:-}"
if [ -z "$TOKEN" ]; then
  read -r -s -p "Runner registration token (from Settings > Actions > Runners > New self-hosted runner): " TOKEN; echo
fi
[ -n "$TOKEN" ] || { echo "A registration token is needed."; exit 1; }

# The real CPU, even if this shell runs under Rosetta (a mismatch is what gives "Bad CPU type").
if [ "$(sysctl -in hw.optional.arm64)" = 1 ]; then ARCH=arm64; else ARCH=x64; fi
echo "Mac CPU: $ARCH"

# Python 3.12+ (actions/setup-python also fetches its own copy for each job, but the tools below need one).
PY=""
for c in python3.13 python3.12 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then PY="$c"; break; fi
done
[ -n "$PY" ] || echo "Note: Python 3.12+ was not found. Jobs fetch their own, but scripts/mac/*.sh need it: https://www.python.org/downloads/macos/"

# Ollama app (loopback only), so the first job does not have to download it.
if ! command -v ollama >/dev/null && [ ! -x /Applications/Ollama.app/Contents/Resources/ollama ]; then
  echo "Downloading the Ollama app..."
  curl -fL -o /tmp/Ollama-darwin.zip https://ollama.com/download/Ollama-darwin.zip
  unzip -q -o /tmp/Ollama-darwin.zip -d /Applications
fi

# Latest GitHub Actions runner for this CPU.
VERSION=$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest \
  | sed -n 's/.*"tag_name": *"v\([^"]*\)".*/\1/p' | head -n1)
[ -n "$VERSION" ] || { echo "Could not look up the latest runner version."; exit 1; }
mkdir -p "$DIR"
cd "$DIR"
if [ ! -x ./config.sh ]; then
  echo "Downloading actions runner $VERSION ($ARCH)..."
  curl -fsSL -o runner.tar.gz \
    "https://github.com/actions/runner/releases/download/v$VERSION/actions-runner-osx-$ARCH-$VERSION.tar.gz"
  tar xzf runner.tar.gz && rm runner.tar.gz
fi

if [ -f .runner ]; then
  echo "Already configured here; re-registering (replaces the old registration)."
  ./svc.sh stop >/dev/null 2>&1 || true
  ./svc.sh uninstall >/dev/null 2>&1 || true
fi
./config.sh --unattended --replace --url "$REPO_URL" --token "$TOKEN" \
  --name "$NAME" --labels solaceo-mac --work _work

./svc.sh install
./svc.sh start
./svc.sh status || true

cat <<MSG

Runner "$NAME" is installed and starts at login.

Last step: on GitHub, Settings > Secrets and variables > Actions > Variables > New repository variable
  Name:  SOLACEO_RUNS_ON
  Value: ["self-hosted","solaceo-mac"]

Then every Solaceo workflow and the unit tests run on this Mac. Keep the Mac awake while
plugged in (System Settings > Battery or Energy > "Prevent automatic sleeping when the
display is off"), or jobs wait until it wakes.
MSG
