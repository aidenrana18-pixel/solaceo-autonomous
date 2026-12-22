#!/usr/bin/env bash
# Rebuild the public neural page and replace the `neural-site` branch, which Render serves at
# solaceo.com.au/neural. Called by `publish_neural` in scripts/modal/solaceo_ci.py from a fresh clone
# of main. With LAB_REPO set to a Solaceo AI checkout, it also runs the offline Conversation lab there
# and adds the report. The page shows aggregate synthetic scores and run ids only.
#
# Exit codes: 0 published, 5 published but the lab run produced no report, anything else a failure.
set -euo pipefail

: "${WORK:?}"
SITE_BRANCH=neural-site
RESULTS_BRANCH=autonomous-results
REGISTRY=src/solaceo_autonomous/registry.jsonl
TMP="$WORK/neural-tmp"
rm -rf "$TMP" && mkdir -p "$TMP/lab" "$TMP/out"

lab_failed=0
if [ -n "${LAB_REPO:-}" ]; then
  # Exit 1 just means some cases failed; the report is still written. The lab gets no secrets.
  (cd "$LAB_REPO" && python -m venv "$TMP/venv" \
    && "$TMP/venv/bin/pip" install -q --require-hashes -r requirements.txt \
    && env -i PATH="$PATH" HOME="$TMP" "$TMP/venv/bin/python" -m scripts.solaceo_lab --output "$TMP/lab") || true
  ls "$TMP"/lab/development-*.json >/dev/null 2>&1 || lab_failed=1
fi

# Newest verified results: main, or the rolling branch if it is ahead.
root=src/solaceo_autonomous
if git fetch -q origin "$RESULTS_BRANCH" 2>/dev/null; then
  git show "FETCH_HEAD:$REGISTRY" > "$TMP/branch-registry.jsonl" 2>/dev/null || : > "$TMP/branch-registry.jsonl"
  if [ "$(python -m solaceo_autonomous.results_state compare "$REGISTRY" "$TMP/branch-registry.jsonl")" = ahead ]; then
    git worktree add -q -f "$TMP/results" FETCH_HEAD
    root="$TMP/results/src/solaceo_autonomous"
  fi
fi

# The lab history lives on the page itself, so carry it over.
previous=()
if git fetch -q origin "$SITE_BRANCH" 2>/dev/null; then
  git show FETCH_HEAD:neural/status.json > "$TMP/previous.json"
  previous=(--previous "$TMP/previous.json")
fi
python -m solaceo_autonomous.neural_status --root "$root" "${previous[@]}" --lab "$TMP/lab" --out site/neural/status.json

cp -r site/neural "$TMP/out/neural"
cp site/render/render.yaml "$TMP/out/render.yaml"
printf '<!doctype html><meta http-equiv="refresh" content="0; url=./neural/"><a href="./neural/">Solaceo Autonomous neural page</a>\n' > "$TMP/out/index.html"
remote="$(git remote get-url origin)"
cd "$TMP/out"
git init -q -b "$SITE_BRANCH"
git add -A
git -c user.name="solaceo-neural[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -q -m "Neural page $(date -u +%Y-%m-%dT%H:%MZ)"
# One commit, replaced each time: the branch holds only the current page.
git push -q -f "$remote" "HEAD:refs/heads/$SITE_BRANCH"
echo "Published to $SITE_BRANCH."
[ "$lab_failed" = 0 ] || exit 5
