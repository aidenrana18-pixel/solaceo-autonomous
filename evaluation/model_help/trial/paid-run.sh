#!/bin/bash
# The paid comparison. Only after Aiden's yes in their own words or on a card. Needs ANTHROPIC_API_KEY in the environment, Docker, Java and LibreOffice.
#   paid-run.sh "WHO SAID YES, WHERE" CAP_USD SPLIT DATA OUT [KINDS...]
# TASKS="id id" limits it to these tasks (for the trial).
# Both arms do a task one after the other, so that a stop at the cap leaves a fair comparison. One cap for everything that shares OUT.
set -u
yes=$1 cap=$2 split=$(realpath "$3") data=$(realpath "$4") out=$(realpath -m "$5"); shift 5
cd "$(git rev-parse --show-toplevel)/evaluation/model_help" || exit 1
for kind in ${@:-research spreadsheet software}; do
  python3 -c "import json,sys; print(*json.load(open(sys.argv[1])), sep='\n')" "$split/$kind.tasks.json" | while read -r task; do
    if [ -n "${TASKS:-}" ]; then case " $TASKS " in *" $task "*) ;; *) continue ;; esac; fi
    for arm in hybrid model; do
      python3 run.py --arm $arm --model claude --approved "$yes" --cap-usd "$cap" --split "$split" --data "$data" --out "$out" --kinds $kind --only "$task" < /dev/null || exit 1
    done
  done || exit 1
done
