#!/usr/bin/env bash
# On your Mac, from the repo checkout: copy the VM's new run records into this checkout
# for review. Nothing is committed for you.
#
#   bash deploy/oracle/fetch_results.sh ubuntu@<vm-ip>
set -euo pipefail
HOST=${1:?usage: fetch_results.sh ubuntu@<vm-ip>}
PKG=$(git rev-parse --show-toplevel)/src/solaceo_autonomous
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT

ssh "$HOST" 'sudo tar -C /opt/solaceo/app/src/solaceo_autonomous -cf - registry.jsonl runs' | tar -C "$TMP" -xf -

# The registry is a hash chain. Only accept the VM's copy if it extends ours.
local_size=$(wc -c < "$PKG/registry.jsonl")
if ! cmp -s -n "$local_size" "$PKG/registry.jsonl" "$TMP/registry.jsonl"; then
  echo "The VM's registry does not extend this checkout's registry (cycles were recorded in both places)."
  echo "Nothing copied. Record cycles in one place only."
  exit 1
fi
cp "$TMP/registry.jsonl" "$PKG/registry.jsonl"
rsync -a --ignore-existing "$TMP/runs/" "$PKG/runs/"
git -C "$PKG" status --short -- .
echo "Review the new runs above, then commit and push them yourself."
