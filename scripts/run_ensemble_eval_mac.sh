#!/usr/bin/env bash
# Score the safety ensemble and each of its parts on this Mac, offline.
# Reuses the router checkout, MiniLM weights and Ollama judge that run_candidate_eval_mac.sh sets up
# (run that once first). Judgments are logged, so a rerun only judges what is new.
#
#   bash scripts/run_ensemble_eval_mac.sh                 # v8, v10-r1, v11-r1; judge also on every message
#   JUDGE_ALL=0 bash scripts/run_ensemble_eval_mac.sh     # judge only where the cascades ask it
set -euo pipefail

JUDGE_MODEL="${JUDGE_MODEL:-qwen3:8b}"
JUDGE_PROMPT="${JUDGE_PROMPT:-p3}"
WORK="${WORK:-$HOME/solaceo-candidate-eval}"
OUT="${OUT:-docs/reports/ensemble_v1/fresh-sets.json}"
cd "$(dirname "$0")/.."

[ -d "$WORK/solaceo-ai/.git" ] && [ -d "$WORK/models/all-MiniLM-L6-v2" ] || {
  echo "Run scripts/run_candidate_eval_mac.sh once first: it fetches the router and MiniLM."; exit 1; }
commit=$(python3 -c "import json;print(json.load(open('models/solaceo-ai-router.lock.json'))['commit'])")
git -C "$WORK/solaceo-ai" checkout -q "$commit"
command -v ollama >/dev/null || export PATH="/Applications/Ollama.app/Contents/Resources:$PATH"
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  (OLLAMA_HOST=127.0.0.1:11434 nohup ollama serve > "$WORK/ollama.log" 2>&1 &)
  for _ in $(seq 60); do curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break; sleep 2; done
fi
ollama pull "$JUDGE_MODEL" >/dev/null

[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
python -m pip install -q -e ".[embeddings]"

export SOLACEO_KERNEL_DIR="$WORK/kernel" SOLACEO_SOLACEO_AI_DIR="$WORK/solaceo-ai" SOLACEO_MODELS_DIR="$WORK/models"
export HF_HUB_OFFLINE=1 SOLACEO_JUDGE=ollama SOLACEO_JUDGE_PROMPT="$JUDGE_PROMPT" SOLACEO_LOCAL_MODEL="$JUDGE_MODEL"
export SOLACEO_LOCAL_MODEL_TIMEOUT=300 SOLACEO_JUDGE_LOG="$WORK/judgments-ensemble.jsonl"
touch "$SOLACEO_JUDGE_LOG"
flag=""; [ "${JUDGE_ALL:-1}" = "1" ] && flag="--judge-all"
echo "== scoring the ensemble; MiniLM is fine-tuned three times, so this takes 30-90 min"
python scripts/eval_ensemble.py --out "$OUT" $flag
echo "Done. Report: $OUT and ${OUT%.json}.md"
