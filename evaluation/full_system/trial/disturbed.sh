#!/bin/bash
# Stage disturbed-1: web pages in all conditions, then bugs, spreadsheets and lab in the three that plain-1 left out. Usage: disturbed.sh OUT RUN-ARGUMENTS...
# All parts write into one account of what was spent, so --cap-usd holds for all of them together. Half of the lab comes first in every condition, so that a cap reached early leaves no condition out.
set -u
here=$(cd "$(dirname "$0")" && pwd); full=$(dirname "$here")
out=$1; shift
common=(--agent "$full/agents/final" --variants "$full/variants/practice.json" "$@")
mkdir -p "$out"; touch "$out/spent.txt"

part() {  # name, then what to run
  mkdir -p "$out/$1"; ln -sf ../spent.txt "$out/$1/spent.txt"
  echo "== $1"; "${@:2}" "${common[@]}" --out "$out/$1" || echo "== $1 stopped early"
}
practice=(python3 "$full/run.py" --split "$here/practice" --data "$here/data")
half=(boil:5 chemistry-mix-paint-secondary-color:17 chemistry-mix:15 find-living-thing:10 find-plant:77 grow-fruit:15 identify-life-stages-1:1 inclined-plane-determine-angle:15
  inclined-plane-friction-unnamed-surfaces:44 lifespan-longest-lived:33 measure-melting-point-known-substance:97 melt:9 mendelian-genetics-unknown-plant:20 power-component:4 test-conductivity:332)

part pages-plain python3 "$full/new_pages/conditions.py" "$out/pages" --condition plain
part pages-dealt python3 "$full/new_pages/conditions.py" "$out/pages" --seed disturbed-1
for c in interrupted corrected changed; do part "$c" "${practice[@]}" --condition "$c" --kinds browser spreadsheet software --keep-images; done
for c in interrupted corrected changed; do part "$c" "${practice[@]}" --condition "$c" --kinds research --only "${half[@]}"; done
for c in interrupted corrected changed; do part "$c" "${practice[@]}" --condition "$c" --kinds research; done
