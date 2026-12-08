"""Tests for non-executing artifact bundle validation."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from solaceo_autonomous.artifact_staging_contract import ArtifactContractError, validate_bundle


class ArtifactBundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "bundle"
        self.root.mkdir()
        self.payload = b"synthetic model artifact bytes, never deserialized"
        (self.root / "weights.bin").write_bytes(self.payload)
        self.expected = {
            "run_id": "pivot-run-v1",
            "operation_id": "pivot-adapter-v1",
            "dataset_id": "synthetic-v4",
            "dataset_sha256": "a" * 64,
        }
        manifest = {
            "contract_version": "solaceo-artifact-bundle-v1",
            **self.expected,
            "evidence_class": "synthetic_development",
            "files": [{"path": "weights.bin", "size_bytes": len(self.payload),
                       "sha256": hashlib.sha256(self.payload).hexdigest()}],
        }
        (self.root / "manifest.json").write_text(json.dumps(manifest))

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_bundle_is_verified_but_not_published(self):
        result = validate_bundle(self.root, **{"expected_" + k: v for k, v in self.expected.items()})
        self.assertTrue(result["valid"])
        self.assertFalse(result["published"])
        self.assertFalse(result["executed_or_deserialized"])
        self.assertFalse(result["promotion_authority"])
        self.assertEqual(result["files_verified"], 1)

    def test_provenance_mismatch_rejected(self):
        with self.assertRaises(ArtifactContractError):
            validate_bundle(self.root, expected_run_id="other-run-v1",
                            expected_operation_id=self.expected["operation_id"],
                            expected_dataset_id=self.expected["dataset_id"],
                            expected_dataset_sha256=self.expected["dataset_sha256"])

    def test_symlink_artifact_rejected(self):
        target = self.root / "weights.bin"
        target.unlink()
        target.symlink_to(Path(self.tmp.name) / "outside.bin")
        (Path(self.tmp.name) / "outside.bin").write_bytes(self.payload)
        with self.assertRaises(ArtifactContractError):
            validate_bundle(self.root, expected_run_id=self.expected["run_id"],
                            expected_operation_id=self.expected["operation_id"],
                            expected_dataset_id=self.expected["dataset_id"],
                            expected_dataset_sha256=self.expected["dataset_sha256"])

    def test_digest_tampering_rejected(self):
        (self.root / "weights.bin").write_bytes(b"tampered")
        with self.assertRaises(ArtifactContractError):
            validate_bundle(self.root, expected_run_id=self.expected["run_id"],
                            expected_operation_id=self.expected["operation_id"],
                            expected_dataset_id=self.expected["dataset_id"],
                            expected_dataset_sha256=self.expected["dataset_sha256"])


if __name__ == "__main__":
    unittest.main()
