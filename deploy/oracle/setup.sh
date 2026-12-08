#!/usr/bin/env bash
# One-time setup of Solaceo Autonomous on an Oracle Cloud Always Free VM
# (Ubuntu 24.04, Ampere A1, 2 OCPU / 12 GB). Run on the VM as the default admin user:
#
#   sudo bash setup.sh
#
# Safe to re-run. The first run prints a read-only deploy key to add to GitHub and stops;
# the second run clones the repo and finishes. See deploy/oracle/README.md.
set -euo pipefail

REPO_URL=${REPO_URL:-git@github.com:aidenrana18-pixel/solaceo-autonomous.git}
BRANCH=${BRANCH:-main}
MODEL=${SOLACEO_LOCAL_MODEL:-qwen3:4b}
WITH_EMBEDDINGS=${WITH_EMBEDDINGS:-1}

BASE=/opt/solaceo
APP=$BASE/app
VENV=$BASE/venv
MODELS=$BASE/models
KERNEL=/var/lib/solaceo-kernel
PKG=$APP/src/solaceo_autonomous
DEPLOY_KEY=/root/.ssh/solaceo_deploy_key

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }

echo "== Packages"
apt-get update -y
apt-get install -y git python3 python3-venv python3-pip curl zstd
python3 -c 'import sys; assert sys.version_info >= (3, 12), "Python 3.12+ needed (use Ubuntu 24.04)"'

echo "== Runner account and folders"
id solaceo >/dev/null 2>&1 || useradd --system --home-dir "$BASE" --shell /usr/sbin/nologin solaceo
mkdir -p "$BASE" "$MODELS" "$KERNEL" /etc/solaceo
# The kill-switch folder is root-owned: the runner can see the switch but never remove it.
chown root:root "$KERNEL"; chmod 755 "$KERNEL"

echo "== Read-only GitHub deploy key"
mkdir -p /root/.ssh; chmod 700 /root/.ssh
[ -f "$DEPLOY_KEY" ] || ssh-keygen -t ed25519 -N "" -C "solaceo-oracle-vm (read-only)" -f "$DEPLOY_KEY" >/dev/null
export GIT_SSH_COMMAND="ssh -i $DEPLOY_KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
if [ ! -d "$APP/.git" ]; then
  if ! git clone --branch "$BRANCH" "$REPO_URL" "$APP" 2>/dev/null; then
    echo
    echo "Add this key to GitHub, then run this script again:"
    echo "  Repo > Settings > Deploy keys > Add deploy key. Leave 'Allow write access' UNTICKED."
    echo
    cat "$DEPLOY_KEY.pub"
    exit 0
  fi
fi
git config --global --add safe.directory "$APP"

echo "== Ollama (local model server, listens on 127.0.0.1 only)"
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
# Keep the model loaded between cycles (faster cycles; also keeps memory use above
# Oracle's idle-instance threshold) and make sure Ollama stays on loopback.
mkdir -p /etc/systemd/system/ollama.service.d
cat > /etc/systemd/system/ollama.service.d/solaceo.conf <<'CONF'
[Service]
Environment="OLLAMA_KEEP_ALIVE=-1"
Environment="OLLAMA_HOST=127.0.0.1:11434"
CONF
systemctl daemon-reload
systemctl enable ollama
systemctl restart ollama
for _ in $(seq 30); do curl -fsS http://127.0.0.1:11434/api/tags >/dev/null && break; sleep 2; done
ollama pull "$MODEL"

echo "== Python environment"
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
if [ "$WITH_EMBEDDINGS" = 1 ]; then
  "$VENV/bin/pip" install -q torch --index-url https://download.pytorch.org/whl/cpu
  "$VENV/bin/pip" install -q -e "$APP[embeddings]"
else
  "$VENV/bin/pip" install -q -e "$APP"
fi

cat > "$APP/solaceo.toml" <<TOML
# Written by deploy/oracle/setup.sh
[paths]
kernel_dir = "$KERNEL"
models_dir = "$MODELS"
TOML

if [ "$WITH_EMBEDDINGS" = 1 ] && [ ! -f "$MODELS/all-MiniLM-L6-v2/model.safetensors" ]; then
  echo "== Pinned MiniLM embedding model (hash-checked against models/all-MiniLM-L6-v2.lock.json)"
  "$VENV/bin/python" - "$APP" "$MODELS" <<'PY'
import json, sys
from pathlib import Path
from huggingface_hub import hf_hub_download
app, models = Path(sys.argv[1]), Path(sys.argv[2])
lock = json.loads((app / "models/all-MiniLM-L6-v2.lock.json").read_text())
target = models / "all-MiniLM-L6-v2"
for name in lock["files_sha256"]:
    hf_hub_download(lock["model_id"], name, revision=lock["revision"], local_dir=target)
from solaceo_autonomous.operations import verify_model_files
print("verified revision", verify_model_files(target, app / "models/all-MiniLM-L6-v2.lock.json"))
PY
fi

echo "== Permissions: the runner may write only the registry, runs and proposals"
chown -R root:root "$APP"
mkdir -p "$PKG/runs" "$PKG/proposals"
touch "$PKG/registry.jsonl"
chown -R solaceo:solaceo "$PKG/runs" "$PKG/proposals" "$PKG/registry.jsonl"
chmod -R a+rX "$MODELS"

echo "== Service"
[ -f /etc/solaceo/continuous.env ] || install -m 644 "$APP/deploy/oracle/continuous.env.example" /etc/solaceo/continuous.env
sed -i "s|^SOLACEO_LOCAL_MODEL=.*|SOLACEO_LOCAL_MODEL=$MODEL|" /etc/solaceo/continuous.env
install -m 644 "$APP/deploy/oracle/solaceo-continuous.service" /etc/systemd/system/solaceo-continuous.service
systemctl daemon-reload

echo "== Check"
set -a; . /etc/solaceo/continuous.env; set +a
sudo -u solaceo -E "$VENV/bin/python" -m solaceo_autonomous.planner_provider --check

echo
echo "Ready. Review /etc/solaceo/continuous.env, then start it with:"
echo "  sudo systemctl enable --now solaceo-continuous"
echo "  journalctl -fu solaceo-continuous"
