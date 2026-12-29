#!/bin/bash
# Stage unseen-1: the tasks of unseen.py and the web pages of a second writer, each once, with the condition that the seed deals to it. Usage: unseen.sh OUT RUN-ARGUMENTS...
# One account of what was spent for all parts. Web pages come first, because they cost next to nothing, then bugs, of which there are fewest.
set -u
here=$(cd "$(dirname "$0")" && pwd); full=$(dirname "$here")
out=$1; shift
common=(--agent "$full/agents/final" --variants "$full/variants/practice.json" --seed unseen-1 "$@")
mkdir -p "$out"; touch "$out/spent.txt"

part() {  # name, then what to run
  mkdir -p "$out/$1"; ln -sf ../spent.txt "$out/$1/spent.txt"
  echo "== $1"; "${@:2}" "${common[@]}" --out "$out/$1" || echo "== $1 stopped early"
}
unseen=(python3 "$full/run.py" --split "$here/unseen" --data "$here/data")
part unseen-pages python3 "$full/new_pages/conditions.py" "$out/pages" --pages unseen
for kind in software spreadsheet research; do part "unseen-$kind" "${unseen[@]}" --kinds "$kind"; done
