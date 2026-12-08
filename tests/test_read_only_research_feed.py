"""Tests for signature-gated read-only research feed projection."""
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from solaceo_autonomous.read_only_research_feed import (ResearchFeedError, _canonical, verify_and_project,
    verify_production_and_project)


class ReadOnlyFeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.openssl = "/opt/homebrew/bin/openssl" if Path("/opt/homebrew/bin/openssl").exists() else (shutil.which("openssl") or "openssl")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.private = self.root / "private.pem"
        self.public = self.root / "public.pem"
        subprocess.run([self.openssl, "genpkey", "-algorithm", "ED25519", "-out", str(self.private)], check=True, capture_output=True)
        subprocess.run([self.openssl, "pkey", "-in", str(self.private), "-pubout", "-out", str(self.public)], check=True, capture_output=True)
        self.record = {"record_id": "verified-record-v1", "experiment_id": "pivot-experiment-v1",
                       "dataset_id": "synthetic-v4", "evidence_state": "independently_verified",
                       "summary": "Synthetic evaluation passed independent kernel checks.",
                       "artifact_sha256": "a" * 64, "evaluation_sha256": "b" * 64,
                       "verifier_id": "solaceo-immutable-kernel-ed25519-v1", "promotion_status": "not_promoted"}
        self.record_path = self.root / "record.json"
        self.sig_path = self.root / "record.sig"
        self._sign()

    def _sign(self):
        raw = _canonical(self.record)
        self.record_path.write_bytes(json.dumps(self.record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())
        unsigned = self.root / "canonical.bin"
        unsigned.write_bytes(raw)
        subprocess.run([self.openssl, "pkeyutl", "-sign", "-inkey", str(self.private), "-rawin", "-in", str(unsigned), "-out", str(self.sig_path)], check=True, capture_output=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_signature_projects_minimal_verified_record(self):
        result = verify_and_project(self.record_path, self.sig_path, self.public)
        self.assertTrue(result["signature_verified"])
        self.assertEqual(result["evidence_state"], "independently_verified")
        self.assertEqual(result["promotion_status"], "not_promoted")
        self.assertNotIn("raw_transcript", result)

    def test_tampered_record_rejected(self):
        self.record["summary"] = "tampered"
        self.record_path.write_text(json.dumps(self.record))
        with self.assertRaises(ResearchFeedError):
            verify_and_project(self.record_path, self.sig_path, self.public)

    def test_hypothesis_never_enters_feed(self):
        self.record["evidence_state"] = "hypothesis"
        self._sign()
        with self.assertRaises(ResearchFeedError):
            verify_and_project(self.record_path, self.sig_path, self.public)

    def test_promoted_claim_rejected(self):
        self.record["promotion_status"] = "promoted"
        self._sign()
        with self.assertRaises(ResearchFeedError):
            verify_and_project(self.record_path, self.sig_path, self.public)


    def test_production_entrypoint_enforces_pinned_key_fingerprint(self):
        der = subprocess.run([self.openssl, "pkey", "-pubin", "-in", str(self.public),
                              "-outform", "DER"], capture_output=True, check=True).stdout
        fingerprint = hashlib.sha256(der).hexdigest()
        with patch("solaceo_autonomous.read_only_research_feed.PINNED_EVALUATOR_PUBLIC_KEY", self.public), \
             patch("solaceo_autonomous.read_only_research_feed.PINNED_EVALUATOR_PUBLIC_KEY_DER_SHA256", fingerprint):
            result = verify_production_and_project(self.record_path, self.sig_path)
            self.assertTrue(result["signature_verified"])
        with patch("solaceo_autonomous.read_only_research_feed.PINNED_EVALUATOR_PUBLIC_KEY", self.public), \
             patch("solaceo_autonomous.read_only_research_feed.PINNED_EVALUATOR_PUBLIC_KEY_DER_SHA256", "0" * 64):
            with self.assertRaises(ResearchFeedError):
                verify_production_and_project(self.record_path, self.sig_path)


if __name__ == "__main__":
    unittest.main()
