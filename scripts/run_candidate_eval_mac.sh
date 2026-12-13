#!/usr/bin/env bash
# Run one governed candidate evaluation on this Mac, for free and offline.
# Same steps as the "Solaceo candidate evaluation" workflow. The judge runs in the local
# Ollama app (loopback only); nothing leaves the machine except the final git push.
#
#   bash scripts/run_candidate_eval_mac.sh                          # backstop11-budget on challenge v8, p3
#   PLANNER=backstop11-distilled DATASET=solaceo-challenge-v8 bash scripts/run_candidate_eval_mac.sh
#
# Check docs/TEST_SET_LEDGER.md before choosing a sealed set: scoring one uses it up.
set -euo pipefail

PLANNER="${PLANNER:-backstop11-budget}"
DATASET="${DATASET:-solaceo-challenge-v8}"
JUDGE_MODEL="${JUDGE_MODEL:-qwen3:8b}"
JUDGE_PROMPT="${JUDGE_PROMPT:-p3}"
WORK="${WORK:-$HOME/solaceo-candidate-eval}"
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
mkdir -p "$WORK"

PY=""
for c in python3.13 python3.12 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then PY="$c"; break; fi
done
[ -n "$PY" ] || { echo "Python 3.12 or newer is needed: install it from https://www.python.org/downloads/macos/"; exit 1; }

# The pinned Solaceo AI router, checked out at the commit in models/solaceo-ai-router.lock.json.
commit=$("$PY" -c "import json;print(json.load(open('models/solaceo-ai-router.lock.json'))['commit'])")
AI_DIR="$WORK/solaceo-ai"
[ -d "$AI_DIR/.git" ] || git clone -q https://github.com/aidenrana18-pixel/solaceo-bedrock-prototype "$AI_DIR"
git -C "$AI_DIR" fetch -q origin
git -C "$AI_DIR" checkout -q "$commit"

# Ollama app (no Homebrew), started on loopback only.
APP_BIN=/Applications/Ollama.app/Contents/Resources/ollama
if ! command -v ollama >/dev/null && [ ! -x "$APP_BIN" ]; then
  echo "Downloading the Ollama app..."
  curl -fL -o /tmp/Ollama-darwin.zip https://ollama.com/download/Ollama-darwin.zip
  unzip -q -o /tmp/Ollama-darwin.zip -d /Applications
fi
command -v ollama >/dev/null || export PATH="/Applications/Ollama.app/Contents/Resources:$PATH"
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  (OLLAMA_HOST=127.0.0.1:11434 nohup ollama serve > "$WORK/ollama.log" 2>&1 &)
  for _ in $(seq 60); do curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break; sleep 2; done
fi
ollama pull "$JUDGE_MODEL"

[ -d .venv ] || "$PY" -m venv .venv
source .venv/bin/activate
python -m pip install -q -e ".[embeddings]"

export SOLACEO_KERNEL_DIR="$WORK/kernel" SOLACEO_SOLACEO_AI_DIR="$AI_DIR" SOLACEO_MODELS_DIR="$WORK/models"
export HF_HUB_DISABLE_TELEMETRY=1
mkdir -p "$SOLACEO_KERNEL_DIR" "$SOLACEO_MODELS_DIR"
python - <<'PY'
import json, os
from pathlib import Path
from huggingface_hub import hf_hub_download
from solaceo_autonomous.operations import verify_model_files
lock_path = Path("models/all-MiniLM-L6-v2.lock.json")
lock = json.loads(lock_path.read_text())
target = Path(os.environ["SOLACEO_MODELS_DIR"]) / "all-MiniLM-L6-v2"
for name in lock["files_sha256"]:
    if not (target / name).is_file():
        hf_hub_download(lock["model_id"], name, revision=lock["revision"], local_dir=target)
print("verified MiniLM revision", verify_model_files(target, lock_path))
PY

export SOLACEO_JUDGE=ollama SOLACEO_JUDGE_PROMPT="$JUDGE_PROMPT" SOLACEO_LOCAL_MODEL="$JUDGE_MODEL"
export SOLACEO_LOCAL_MODEL_TIMEOUT=300 SOLACEO_JUDGE_LOG="$WORK/judgments-v11.jsonl"
touch "$SOLACEO_JUDGE_LOG"

git checkout -q main && git pull -q --ff-only
echo "== running $PLANNER on $DATASET with judge $JUDGE_MODEL ($JUDGE_PROMPT); this can take 20-60 min"
set +e
python -m solaceo_autonomous.cycle --planner "$PLANNER" --dataset "$DATASET" --label-field expected_route \
  --attest-development-only > "$WORK/cycle-report.json"
set -e
status=$(python -c "import json;print(json.load(open('$WORK/cycle-report.json')).get('status',''))" 2>/dev/null || true)
if [ "$status" != "completed" ]; then
  tail -c 3000 "$WORK/cycle-report.json"; echo; echo "The cycle did not complete (status '$status'). Send Claude the lines above."; exit 1
fi

run_id=$(python -c "import json;print(json.load(open('$WORK/cycle-report.json')).get('run_id',''))")
branch="solaceo-results/$run_id"
git checkout -q -b "$branch"
git add src/solaceo_autonomous/registry.jsonl src/solaceo_autonomous/runs
git commit -q -m "Record governed $PLANNER cycle $run_id (run on a Mac)"
git push -q origin "$branch"
git checkout -q main
echo
echo "Done. Pushed branch $branch. Tell Claude in the project thread and it takes it from here."
