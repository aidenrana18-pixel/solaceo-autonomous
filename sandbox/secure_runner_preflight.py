"""Harmless unit preflight for secure_runner.py; never starts Docker or candidate code."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("secure_runner_under_test", HERE / "secure_runner.py")
runner = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(runner)

PINNED = (
    "docker.io/library/python:3.12.16-slim@sha256:"
    "d85015f061f0c189e6cc615135bf107d344b9eedcfaaf9d13c45aca0377c6a35"
)


class SecureRunnerPreflightTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {runner.IMAGE_ENV: PINNED}, clear=False)
        self.env.start()
        self.which = patch.object(runner.shutil, "which", return_value="/usr/bin/docker")
        self.which.start()
        self.isdir = patch.object(Path, "is_dir", return_value=True)
        self.isdir.start()
        self.access = patch.object(runner.os, "access", return_value=False)
        self.access.start()
        self.addCleanup(patch.stopall)

    def test_rejects_missing_docker(self):
        with patch.object(runner.shutil, "which", return_value=None):
            self.assertEqual(runner.main(), 2)

    def test_rejects_floating_or_malformed_image(self):
        os.environ[runner.IMAGE_ENV] = "python:3.12-slim"
        with patch.object(runner.subprocess, "run") as run:
            self.assertEqual(runner.main(), 2)
            run.assert_not_called()

    def test_rejects_writable_kernel_tests(self):
        with patch.object(runner.os, "access", return_value=True), patch.object(
            runner.subprocess, "run"
        ) as run:
            self.assertEqual(runner.main(), 2)
            run.assert_not_called()

    def test_rejects_image_missing_from_local_cache(self):
        with patch.object(
            runner.subprocess, "run", return_value=SimpleNamespace(returncode=1)
        ) as run:
            self.assertEqual(runner.main(), 2)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0][1:3], ["image", "inspect"])

    def test_valid_preflight_uses_only_fixed_harness_command(self):
        calls = [
            SimpleNamespace(returncode=0),
            SimpleNamespace(returncode=0),
        ]
        with patch.object(runner.subprocess, "run", side_effect=calls) as run:
            self.assertEqual(runner.main(), 0)
        command = run.call_args.args[0]
        self.assertIn("--network=none", command)
        self.assertIn("--read-only", command)
        self.assertIn("--cap-drop=ALL", command)
        self.assertIn("--pids-limit=128", command)
        self.assertIn("--memory=2g", command)
        self.assertIn("--cpus=2", command)
        self.assertIn("/kernel/tests", command)
        self.assertNotIn(str(runner.CANDIDATE), command)
        self.assertNotIn(str(runner.WORKSPACE), command)
        self.assertNotIn("/var/run/docker.sock", command)
        self.assertEqual(command[-5:], ["-s", "/kernel/tests", "-p", "test_*.py", "-v"])

    def test_timeout_fails_closed(self):
        with patch.object(
            runner.subprocess,
            "run",
            side_effect=[
                SimpleNamespace(returncode=0),
                subprocess.TimeoutExpired(cmd="docker run", timeout=180),
            ],
        ):
            self.assertEqual(runner.main(), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
