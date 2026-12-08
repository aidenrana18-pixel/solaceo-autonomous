#!/usr/bin/env bash
# On the VM: pull new approved code from GitHub and restart. Run: sudo bash update.sh
# Refuses if the VM has recorded runs that are not on GitHub yet: fetch them first
# (deploy/oracle/fetch_results.sh on your Mac), review, commit and push, then update.
set -euo pipefail
BRANCH=${BRANCH:-main}
APP=/opt/solaceo/app
PKG=$APP/src/solaceo_autonomous
export GIT_SSH_COMMAND="ssh -i /root/.ssh/solaceo_deploy_key -o IdentitiesOnly=yes"
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }

systemctl stop solaceo-continuous || true
git -C "$APP" fetch -q origin "$BRANCH"
remote=$(mktemp); git -C "$APP" show "origin/$BRANCH:src/solaceo_autonomous/registry.jsonl" > "$remote"
local_size=$(wc -c < "$PKG/registry.jsonl")
if ! cmp -s -n "$local_size" "$PKG/registry.jsonl" "$remote"; then
  echo "The VM has registry records that GitHub does not (or the two have diverged)."
  echo "Run fetch_results.sh on your Mac, commit and push, then run this again."
  rm -f "$remote"; exit 1
fi
rm -f "$remote"
git -C "$APP" reset -q --hard "origin/$BRANCH"
/opt/solaceo/venv/bin/pip install -q -e "$APP$( [ -d /opt/solaceo/models/all-MiniLM-L6-v2 ] && echo '[embeddings]')"
chown -R root:root "$APP"
mkdir -p "$PKG/runs" "$PKG/proposals"
chown -R solaceo:solaceo "$PKG/runs" "$PKG/proposals" "$PKG/registry.jsonl"
install -m 644 "$APP/deploy/oracle/solaceo-continuous.service" /etc/systemd/system/solaceo-continuous.service
systemctl daemon-reload
echo "Updated to $(git -C "$APP" rev-parse --short HEAD). Start with: sudo systemctl start solaceo-continuous"
