#!/usr/bin/env bash
# Run tests or evaluations on Modal's cloud instead of GitHub Actions (docs/MODAL.md).
#
#   bash scripts/run_on_modal.sh tests                       # unit tests + coverage floors, CPU, ~1 min
#   bash scripts/run_on_modal.sh candidate                   # backstop11-budget on v8 with judge p3, T4 GPU
#   PLANNER=backstop11-distilled DATASET=solaceo-challenge-v10-r1 bash scripts/run_on_modal.sh candidate
#   bash scripts/run_on_modal.sh ensemble                    # ensemble report on v8, v10-r1, v11-r1
#   SETS=solaceo-everyday-v1 bash scripts/run_on_modal.sh ensemble
#   bash scripts/run_on_modal.sh distill                     # new training messages + pathway router retrain, T4 GPU
#   bash scripts/run_on_modal.sh redteam                     # targeted, unregistered drafts from failure analysis
#
# First time only: python3 -m pip install modal && python3 -m modal setup   (approve in the browser)
# Check docs/TEST_SET_LEDGER.md before choosing a sealed set: scoring one uses it up.
set -euo pipefail
TASK="${1:-tests}"
cd "$(dirname "$0")/.."
WORK="${WORK:-$HOME/solaceo-candidate-eval}"
MODAL="${MODAL:-python3 -m modal}"

$MODAL token info >/dev/null 2>&1 || {
  echo "Modal is not set up on this Mac. Run: python3 -m pip install modal && python3 -m modal setup"; exit 1; }

# The pinned Solaceo AI router, checked out at the commit in models/solaceo-ai-router.lock.json.
commit=$(python3 -c "import json;print(json.load(open('models/solaceo-ai-router.lock.json'))['commit'])")
AI_DIR="$WORK/solaceo-ai"
mkdir -p "$WORK"
[ -d "$AI_DIR/.git" ] || git clone -q https://github.com/aidenrana18-pixel/solaceo-bedrock-prototype "$AI_DIR"
git -C "$AI_DIR" fetch -q origin
git -C "$AI_DIR" checkout -q "$commit"
export SOLACEO_MODAL_ROUTER_DIR="$AI_DIR"

if [ "$TASK" = "tests" ]; then
  exec $MODAL run scripts/modal/solaceo_modal.py --task tests
fi

if [ "$TASK" = "redteam" ]; then
  args=(--task redteam --writer "${WRITER:-qwen3:8b}"
        --per-strategy "${PER_STRATEGY:-4}" --rounds "${ROUNDS:-1}"
        --analysis-path "${ANALYSIS_PATH:-docs/reports/failure_analysis/leap-v2-multitask-worst-trajectory.json}"
        --draft-out "${DRAFT_OUT:-datasets_authoring/red_team/leap-v2-targeted-drafts.jsonl}")
  echo "== Targeted red-team drafts on Modal T4; output remains unregistered and local."
  $MODAL run scripts/modal/solaceo_modal.py "${args[@]}"
  echo "Drafts are local and unregistered. No results branch was pushed."
  exit 0
fi

args=(--task "$TASK" --planner "${PLANNER:-backstop11-budget}" --dataset "${DATASET:-solaceo-challenge-v8}"
      --judge-model "${JUDGE_MODEL:-qwen3:8b}" --judge-prompt "${JUDGE_PROMPT:-p3}" --out "$WORK/modal-$TASK.out")
[ -n "${SETS:-}" ] && args+=(--sets "$SETS")
[ "${JUDGE_ALL:-0}" = "1" ] && args+=(--judge-all)
[ -n "${WRITER:-}" ] && args+=(--writer "$WRITER")
echo "== $TASK on Modal (T4 GPU). Judge runs inside the container on loopback."
$MODAL run scripts/modal/solaceo_modal.py "${args[@]}"

# Record what came back on a results branch, as the Mac scripts do.
if [ -z "$(git status --porcelain -- src/solaceo_autonomous/registry.jsonl src/solaceo_autonomous/runs docs/reports datasets_authoring/distilled)" ]; then
  echo "Nothing new to record."; exit 0
fi
branch="solaceo-results/modal-$TASK-$(date -u +%Y%m%dT%H%M%S)"
git checkout -q -b "$branch"
git add src/solaceo_autonomous/registry.jsonl src/solaceo_autonomous/runs docs/reports datasets_authoring/distilled
git commit -q -m "Record $TASK run on Modal"
git push -q origin "$branch"
git checkout -q -
echo "Done. Pushed branch $branch. Tell Claude in the project thread."
