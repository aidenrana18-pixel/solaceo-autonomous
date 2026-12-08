"""One place for machine-specific paths.

Values come from, in order of precedence:
1. Environment variables named ``SOLACEO_<FIELD>`` (e.g. ``SOLACEO_KERNEL_DIR``).
2. A TOML file: ``$SOLACEO_SETTINGS`` if set, else ``solaceo.toml`` in the repo root,
   with the fields under a ``[paths]`` table.
3. The defaults below, which match the original macOS research layout.

Settings only locate things. They never grant authority: ``policy.json`` still decides
what may run.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields
from functools import lru_cache
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parents[1]


@dataclass(frozen=True)
class Settings:
    # Human-owned, agent-unreadable control files: audit logs, kill switch, signing keys.
    kernel_dir: Path = Path("/Users/aiden/Solaceo-Immutable-Kernel")
    # Exchange area shared between host, worker and evaluator: inputs/, runs/, feed/, bin/.
    exchange_dir: Path = Path("/Users/Shared/solaceo-exchange")
    # Worker workspace: candidate/ and scratch/.
    workspace_dir: Path = Path("/Users/Shared/SolaceoResearchWorkspace")
    # Evaluator's private Ed25519 key (owned by the evaluator account only).
    evaluator_private_key: Path = Path("/Users/Solaceo-evaluator/.solaceo-evaluator/keys/evaluator_ed25519.pem")
    # Human-owned research policy.
    policy_file: Path = PACKAGE_DIR / "policy.json"
    docker_bin: Path = Path("/Users/aiden/.docker/bin/docker")
    openssl_bin: Path = Path("/opt/homebrew/bin/openssl")
    # Local model weights (never committed). Each model dir is checked against models/<name>.lock.json.
    models_dir: Path = Path("/Users/aiden/Downloads/solaceo-bedrock-prototype/research/autonomy/models")
    # Checkout of the Solaceo AI prototype whose pinned router files are measured (read-only).
    solaceo_ai_dir: Path = Path("/Users/aiden/Downloads/solaceo-bedrock-prototype")

    @property
    def evaluator_public_key(self) -> Path:
        return self.exchange_dir / "feed" / "evaluator_ed25519.pub.pem"


def _settings_file() -> Path:
    explicit = os.environ.get("SOLACEO_SETTINGS")
    return Path(explicit).expanduser() if explicit else REPO_ROOT / "solaceo.toml"


@lru_cache(maxsize=1)
def load_settings() -> Settings:
    values: dict[str, Path] = {}
    path = _settings_file()
    if path.is_file():
        with path.open("rb") as stream:
            table = tomllib.load(stream).get("paths", {})
        known = {f.name for f in fields(Settings)}
        unknown = set(table) - known
        if unknown:
            raise ValueError(f"Unknown settings in {path}: {sorted(unknown)}")
        values.update({key: Path(str(value)).expanduser() for key, value in table.items()})
    for f in fields(Settings):
        env = os.environ.get(f"SOLACEO_{f.name.upper()}")
        if env:
            values[f.name] = Path(env).expanduser()
    return Settings(**values)


def openssl() -> str:
    """The configured OpenSSL binary, falling back to the one on PATH."""
    import shutil

    configured = load_settings().openssl_bin
    return str(configured) if configured.exists() else (shutil.which("openssl") or "openssl")
