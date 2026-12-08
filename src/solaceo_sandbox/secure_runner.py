"""Fail-closed launcher for the separated Solaceo research worker.

This is an operator-run harness, not an agent-accessible Docker broker.
It deliberately refuses to run until a reviewed image digest and kernel test
bundle have been staged. It never builds, pulls, or executes arbitrary commands.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from solaceo_autonomous.settings import load_settings

KERNEL = load_settings().kernel_dir
WORKSPACE = load_settings().workspace_dir
CANDIDATE = WORKSPACE / "candidate"
SCRATCH = WORKSPACE / "scratch"
KERNEL_HARNESS = KERNEL / "harness"
KERNEL_TESTS = KERNEL_HARNESS / "tests"
IMAGE_ENV = "SOLACEO_SANDBOX_IMAGE"
DIGEST_IMAGE = re.compile(r"^[A-Za-z0-9./:_-]+@sha256:[a-f0-9]{64}$")


def blocked(message: str) -> int:
    print(f"BLOCKED: {message}", file=sys.stderr)
    return 2


def main() -> int:
    docker = shutil.which("docker")
    if not docker:
        return blocked("Docker CLI unavailable; host execution is forbidden.")

    image = os.environ.get(IMAGE_ENV, "")
    if not DIGEST_IMAGE.fullmatch(image):
        return blocked(
            f"{IMAGE_ENV} must name a locally available image pinned by sha256 digest."
        )

    for path, label in (
        (KERNEL_HARNESS, "administrator-owned kernel harness"),
        (KERNEL_TESTS, "reviewed kernel test bundle"),
    ):
        if not path.is_dir():
            return blocked(f"Required {label} directory is missing: {path}")

    # The candidate must not be able to alter the kernel test bundle.
    if os.access(KERNEL_TESTS, os.W_OK):
        return blocked("Kernel test bundle is writable by the invoking account.")

    inspect = subprocess.run(
        [docker, "image", "inspect", image],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if inspect.returncode:
        return blocked("Pinned image is not present locally. Pull/build is a separate reviewed operation.")

    command = [
        docker, "run", "--rm",
        "--network=none",
        "--read-only",
        "--user=65532:65532",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--memory=2g",
        "--cpus=2",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=256m",
        "--tmpfs", "/scratch:rw,noexec,nosuid,nodev,size=256m",
        "--mount", f"type=bind,src={KERNEL_HARNESS},dst=/kernel,readonly",
        "--workdir", "/kernel",
        "--env", "HOME=/tmp",
        "--env", "PYTHONDONTWRITEBYTECODE=1",
        image,
        "python", "-I", "-m", "unittest", "discover", "-s",
        "/kernel/tests", "-p", "test_*.py", "-v",
    ]
    try:
        result = subprocess.run(command, timeout=180, check=False)
    except subprocess.TimeoutExpired:
        return blocked("Fixed test harness exceeded 180 seconds and was terminated.")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
