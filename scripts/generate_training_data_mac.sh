#!/usr/bin/env bash
# Write varied synthetic training messages and label them on this Mac, for free and offline.
# Same steps as the "Solaceo judge distillation" workflow with pool_source=generated.
# Nothing leaves the machine except the final git push of the result branch.
#
#   bash scripts/generate_training_data_mac.sh            # from a clone of solaceo-autonomous
#
# Safe to rerun: the pool and the judgments resume where they stopped.
set -euo pipefail

WRITER="${WRITER:-gemma3:4b}"
TEACHER="${TEACHER:-qwen3:8b}"
WORK="${WORK:-$HOME/solaceo-generate}"
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
mkdir -p "$WORK"

# Use the Ollama app (no Homebrew): download it once into /Applications if it isn't there.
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
ollama pull "$WRITER"
ollama pull "$TEACHER"

[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
python -m pip install -q -e .

export SOLACEO_KERNEL_DIR="$WORK/kernel"; mkdir -p "$SOLACEO_KERNEL_DIR"
export SOLACEO_LOCAL_MODEL_TIMEOUT=300

echo "== 1/3 writing messages with $WRITER (about 30-60 min)"
SOLACEO_LOCAL_MODEL="$WRITER" python -m solaceo_autonomous.distill generate --out "$WORK/pool.jsonl" --writer "$WRITER"

echo "== 2/3 labelling with $TEACHER (about 30-60 min)"
SOLACEO_JUDGE=ollama SOLACEO_JUDGE_PROMPT=p2 SOLACEO_LOCAL_MODEL="$TEACHER" \
  SOLACEO_JUDGE_LOG="$WORK/judgments.jsonl" \
  python -m solaceo_autonomous.distill label --pool "$WORK/pool.jsonl"

echo "== 3/3 building the training set and pushing a branch"
stamp=$(date -u +%Y%m%dT%H%M%S)
id="solaceo-distilled-gen-$stamp"
teacher=$(echo "$TEACHER" | tr ':/' '--')
out="$ROOT/datasets_authoring/distilled"
mkdir -p "$out"
cp "$WORK/pool.jsonl" "$out/$id.pool.jsonl"
cp "$WORK/judgments.jsonl" "$out/$id.$teacher.judgments.jsonl"
python -m solaceo_autonomous.distill build --pool "$WORK/pool.jsonl" --teacher "$teacher=$WORK/judgments.jsonl" \
  --dataset-id "$id" --out-dir "$out" --review "$out/$id.review.jsonl"
branch="solaceo-distill/$id"
git checkout -q -b "$branch"
git add "$out"/"$id".*
git commit -q -m "Generated training set $id (writer $WRITER, teacher $TEACHER)"
git push -q origin "$branch"
echo
echo "Done. Pushed branch $branch. Tell Claude in the project thread and it takes it from here."
