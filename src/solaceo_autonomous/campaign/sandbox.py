"""Isolated execution backends for candidate code and grading.

* ``LinuxNamespaceBackend``: ``unshare -rn`` gives the worker an empty network namespace.
* ``ModalBackend``: the network-blocked Modal CPU function in scripts/modal/campaign_sandbox.py.

There is no unisolated fallback: without one of these the affected track is blocked.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Protocol

from .core import CampaignError

SRC = Path(__file__).resolve().parents[2]
BOOT = ("import sys; sys.path.insert(0, {src!r}); "
        "from solaceo_autonomous.campaign.worker import main; main()")


class Backend(Protocol):
    name: str

    def run(self, job: dict[str, Any], timeout_s: float) -> tuple[Any, float]: ...


class LinuxNamespaceBackend:
    name = "linux-unshare-netns"

    def __init__(self) -> None:
        if not sys.platform.startswith("linux") or shutil.which("unshare") is None:
            raise CampaignError("unshare is not available")
        probe = subprocess.run(["unshare", "-rn", "true"], capture_output=True, check=False)
        if probe.returncode != 0:
            raise CampaignError("unshare -rn is not permitted here")

    def run(self, job: dict[str, Any], timeout_s: float) -> tuple[Any, float]:
        if job.get("needs") == "lean":
            raise CampaignError("Lean jobs run only in the Modal Lean worker (--backend modal)")
        start = time.monotonic()
        try:
            proc = subprocess.run(
                ["unshare", "-rn", sys.executable, "-I", "-c", BOOT.format(src=str(SRC))],
                input=json.dumps(job), capture_output=True, text=True, timeout=timeout_s,
                env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"}, check=False,
            )
        except subprocess.TimeoutExpired:
            raise CampaignError("sandbox job timed out") from None
        if proc.returncode != 0:
            raise CampaignError(f"sandbox worker failed: {proc.stderr[-400:]}")
        return json.loads(proc.stdout)["result"], time.monotonic() - start


class ModalBackend:
    """Calls the network-blocked Modal function. Must be used inside ``modal_session()``."""

    name = "modal-block-network"

    def __init__(self) -> None:
        sys.path.insert(0, str(SRC.parent / "scripts" / "modal"))
        import campaign_sandbox  # type: ignore[import-not-found]
        self._module = campaign_sandbox

    def session(self):
        return self._module.app.run()

    def run(self, job: dict[str, Any], timeout_s: float) -> tuple[Any, float]:
        start = time.monotonic()
        function = self._module.run_lean_job if job.get("needs") == "lean" else self._module.run_job
        result = function.remote(job)
        return result, time.monotonic() - start


def select_backend(name: str) -> Backend:
    if name == "linux":
        return LinuxNamespaceBackend()
    if name == "modal":
        return ModalBackend()
    if name == "auto":
        try:
            return LinuxNamespaceBackend()
        except CampaignError:
            return ModalBackend()
    raise CampaignError(f"unknown sandbox backend {name!r}")
