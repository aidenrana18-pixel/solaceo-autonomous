#!/usr/bin/env bash
# One scheduled autonomy-loop run on Modal: the same steps as .github/workflows/solaceo-continuous.yml,
# minus the GitHub-only parts. Called by `loop` in scripts/modal/solaceo_ci.py from a fresh clone of main,
# with Ollama serving SOLACEO_LOCAL_MODEL and MiniLM verified in SOLACEO_MODELS_DIR.
#
# Exit codes: 0 cycles recorded and pushed, 3 nothing new to record, 4 needs a human (nothing run),
# 5 cycles recorded and pushed, then the inventor stopped for a human; anything else a failure.
# Writes the pushed branch's relation ("fresh" when it was restarted from main) to $WORK/relation.
set -euo pipefail

: "${WORK:?}" "${SOLACEO_DATASET:?}" "${SOLACEO_GOAL:?}" "${SOLACEO_LOCAL_MODEL:?}"
REGISTRY=src/solaceo_autonomous/registry.jsonl
RUNS=src/solaceo_autonomous/runs
DATASETS=src/solaceo_autonomous/datasets
RESULTS_BRANCH=autonomous-results
TMP="$WORK/loop-tmp"
mkdir -p "$TMP" "$SOLACEO_KERNEL_DIR"

# Load the latest results from the rolling branch (as in the workflow's "state" step).
rel=none
if git fetch -q origin "$RESULTS_BRANCH" 2>/dev/null; then
  git show "FETCH_HEAD:$REGISTRY" > "$TMP/branch-registry.jsonl" 2>/dev/null || : > "$TMP/branch-registry.jsonl"
  rel=$(python -m solaceo_autonomous.results_state compare "$REGISTRY" "$TMP/branch-registry.jsonl")
  git branch -f results-tip FETCH_HEAD
fi
echo "Results branch is: $rel"
if [ "$rel" = ahead ] || [ "$rel" = diverged ]; then
  new=$(git diff --name-only --diff-filter=A HEAD results-tip -- "$RUNS" "$DATASETS")
  [ -z "$new" ] || echo "$new" | xargs git checkout results-tip --
fi
case "$rel" in
  ahead) git show "results-tip:$REGISTRY" > "$REGISTRY" ;;
  diverged)
    python -m solaceo_autonomous.results_state rechain "$REGISTRY" "$TMP/branch-registry.jsonl" "$TMP/rechained.jsonl"
    cp "$TMP/rechained.jsonl" "$REGISTRY"
    python -c "from solaceo_autonomous import control_plane as cp; print('chain', cp.verify_registry())" ;;
esac

python -m solaceo_autonomous.planner_provider --check
python -m solaceo_autonomous.challenge_intake --auto-dir datasets_authoring/auto

run_continuous() {
  python -m solaceo_autonomous.continuous --planner invent --goal "$SOLACEO_GOAL" \
    --dataset "$SOLACEO_DATASET" --label-field "$SOLACEO_LABEL_FIELD" --text-field "$SOLACEO_TEXT_FIELD" \
    --holdout "$SOLACEO_HOLDOUT" --no-risk-label "$SOLACEO_NO_RISK_LABEL" \
    --unsure-label "$SOLACEO_UNSURE_LABEL" --max-cycles "${SOLACEO_MAX_CYCLES:-3}" --max-consecutive-failures 2 \
    --interval-minutes 1 --attest-development-only
}
completed() { grep -c '"status": "completed"' "$1" || true; }

# When the inventor plateaus on a dataset before completing any cycle, move on to the next dataset
# a human queued in config/solaceo-loop-queue.tsv (loop_queue.py), at most SOLACEO_QUEUE_TRIES more.
: > "$WORK/cycle-log.jsonl"
tried="" used=""
for attempt in $(seq 0 "${SOLACEO_QUEUE_TRIES:-3}"); do
  set +e
  run_continuous | tee "$TMP/attempt.jsonl"
  code=${PIPESTATUS[0]}
  set -e
  cat "$TMP/attempt.jsonl" >> "$WORK/cycle-log.jsonl"
  used="${used:+$used, }$SOLACEO_DATASET"
  [ "$code" = 4 ] && [ "$(completed "$TMP/attempt.jsonl")" = 0 ] && grep -q 'Invention plateau' "$TMP/attempt.jsonl" || break
  tried="${tried:+$tried,}$SOLACEO_DATASET"
  next=$(python -m solaceo_autonomous.loop_queue next --after "$SOLACEO_DATASET" --tried "$tried") || break
  while IFS='=' read -r key value; do export "$key=$value"; done <<< "$next"
  echo "{\"event\": \"queue\", \"plateaued\": \"${tried##*,}\", \"next\": \"$SOLACEO_DATASET\"}" | tee -a "$WORK/cycle-log.jsonl"
done
n=$(completed "$WORK/cycle-log.jsonl")
# 4 = the inventor stopped for a human (plateau, budget used or no approved operation). With no cycle
# completed nothing was run, so record nothing and let the caller say so. Cycles completed before the
# stop are signed in the registry: record them (they used to be dropped), then still report the stop.
if [ "$code" = 4 ] && [ "$n" = 0 ]; then exit 4; fi
[ "$code" = 0 ] || [ "$code" = 4 ] || exit "$code"
git status --porcelain -- "$REGISTRY" | grep -q . || exit 3

# Record on the rolling results branch (as in the workflow's "Record" step).
mkdir -p "$TMP/state" && cp "$REGISTRY" "$TMP/state/registry.jsonl" && cp -r "$RUNS" "$TMP/state/runs" \
  && cp -r "$DATASETS" "$TMP/state/datasets"
main_sha=$(git rev-parse HEAD)
git config user.name "solaceo-continuous[bot]"
git config user.email "solaceo-ci@users.noreply.github.com"
case "$rel" in
  ahead|same|diverged)
    push_flags=""
    git checkout -q -f -B "$RESULTS_BRANCH" results-tip
    git merge -q --no-ff --no-commit "$main_sha" || true ;;
  *) push_flags="--force"; git checkout -q -f -B "$RESULTS_BRANCH" "$main_sha"; rel=fresh ;;
esac
cp "$TMP/state/registry.jsonl" "$REGISTRY"
cp -a "$TMP/state/runs/." "$RUNS/"
cp -a "$TMP/state/datasets/." "$DATASETS/"
git add "$REGISTRY" "$RUNS" "$DATASETS"
git commit -q -m "Record $n governed cycle(s) ($used, offline planner $SOLACEO_LOCAL_MODEL, Modal)"
git push -q $push_flags origin "$RESULTS_BRANCH"
echo "$rel" > "$WORK/relation"
[ "$code" != 4 ] || exit 5  # recorded, but the inventor wants a human now
