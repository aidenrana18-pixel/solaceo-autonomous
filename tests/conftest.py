"""Shared fixtures: an isolated research workspace so tests never touch real registries."""
import shutil
from pathlib import Path

import pytest

from solaceo_autonomous import control_plane as cp
from solaceo_autonomous import research_history as history

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """Point the control plane at a fresh temp root containing the schemas and fixtures."""
    for schema in cp.ROOT.glob("*.schema.json"):
        shutil.copy(schema, tmp_path / schema.name)
    (tmp_path / "datasets").mkdir()
    (tmp_path / "examples").mkdir()
    shutil.copy(FIXTURES / "dataset-fixture-001.json", tmp_path / "examples")
    registry = tmp_path / "registry.jsonl"
    monkeypatch.setattr(cp, "ROOT", tmp_path)
    monkeypatch.setattr(cp, "OUTPUT_ROOT", tmp_path)
    monkeypatch.setattr(cp, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(cp, "DATASETS", tmp_path / "datasets")
    monkeypatch.setattr(cp, "REGISTRY", registry)
    monkeypatch.setattr(cp, "DATASET_REGISTRY", registry)
    monkeypatch.setattr(history, "ROOT", tmp_path)
    monkeypatch.setattr(history, "REGISTRY", registry)
    return tmp_path


@pytest.fixture
def isolated_app_modules():
    """Let a test import a throwaway 'app' package, then restore sys.modules exactly."""
    import sys

    saved = {name: mod for name, mod in sys.modules.items() if name == "app" or name.startswith("app.")}
    for name in saved:
        del sys.modules[name]
    yield
    for name in [n for n in sys.modules if n == "app" or n.startswith("app.")]:
        del sys.modules[name]
    sys.modules.update(saved)
