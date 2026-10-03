from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from yagvi.provenance import stamp_artifact
from yagvi.raw_guard import assert_not_under_raw, open_raw
from yagvi.tools.raw_manifest import build_manifest, verify_manifest, write_manifest


class RawManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.raw = self.base / "raw"
        self.raw.mkdir()
        self.output = self.base / "manifests" / "raw_manifest.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def build(self) -> dict:
        manifest = build_manifest(self.raw)
        write_manifest(manifest, self.output, self.raw)
        return manifest

    def test_build_verify_round_trip_and_raw_unchanged(self) -> None:
        (self.raw / "dataset").mkdir()
        (self.raw / "dataset" / "a.bin").write_bytes(b"alpha")
        before_bytes = (self.raw / "dataset" / "a.bin").read_bytes()
        before = self.build()
        result = verify_manifest(self.raw, self.output)
        after = build_manifest(self.raw)
        saved = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertTrue(result["ok"])
        self.assertEqual(before, after)
        self.assertEqual(saved["provenance"]["input_hashes"]["dataset/a.bin"], before["files"][0]["sha256"])
        self.assertEqual(
            set(saved["provenance"]),
            {"input_hashes", "config_hash", "git_commit", "seed", "timestamp", "tool_versions"},
        )
        self.assertEqual(before_bytes, (self.raw / "dataset" / "a.bin").read_bytes())
        self.assertEqual(before["datasets"]["dataset"], {"file_count": 1, "total_bytes": 5})

    def test_verify_detects_modified_file(self) -> None:
        path = self.raw / "a.txt"
        path.write_text("before", encoding="utf-8")
        self.build()
        path.write_text("after", encoding="utf-8")
        result = verify_manifest(self.raw, self.output)
        self.assertEqual(result["changed"], ["a.txt"])

    def test_verify_detects_deleted_file(self) -> None:
        path = self.raw / "a.txt"
        path.write_text("gone", encoding="utf-8")
        self.build()
        path.unlink()
        result = verify_manifest(self.raw, self.output)
        self.assertEqual(result["removed"], ["a.txt"])

    def test_verify_detects_added_file(self) -> None:
        self.build()
        (self.raw / "new.txt").write_text("new", encoding="utf-8")
        result = verify_manifest(self.raw, self.output)
        self.assertEqual(result["added"], ["new.txt"])


class RawGuardTests(unittest.TestCase):
    def test_open_raw_rejects_every_write_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            raw = Path(temp)
            for mode in ("w", "a", "x", "r+", "w+", "a+", "x+", "wb", "ab", "xb", "rb+"):
                with self.subTest(mode=mode), self.assertRaises(ValueError):
                    open_raw(raw / "file", mode, raw_root=raw)

    def test_open_raw_accepts_read_modes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            raw = Path(temp)
            target = raw / "read.txt"
            target.write_text("read only", encoding="utf-8")
            with open_raw(target, raw_root=raw) as stream:
                self.assertEqual(stream.read(), "read only")

    def test_assert_not_under_raw_rejects_raw_and_normalized_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            raw = base / "raw"
            raw.mkdir()
            with self.assertRaises(ValueError):
                assert_not_under_raw(raw / "child", raw_root=raw)
            with self.assertRaises(ValueError):
                assert_not_under_raw(raw / "nested" / ".." / "target", raw_root=raw)
            assert_not_under_raw(base / "safe-output", raw_root=raw)


class ProvenanceTests(unittest.TestCase):
    def test_sidecar_contains_required_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "input.txt"
            source.write_text("input", encoding="utf-8")
            sidecar = stamp_artifact(base / "artifact.bin", [source], {"alpha": 1}, 17)
            metadata = json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertEqual(
                set(metadata),
                {"input_hashes", "config_hash", "git_commit", "seed", "timestamp", "tool_versions"},
            )
            expected_hash = next(
                item["sha256"] for item in build_manifest(base)["files"] if item["path"] == "input.txt"
            )
            self.assertEqual(metadata["input_hashes"][str(source)], expected_hash)
            self.assertEqual(metadata["seed"], 17)
            self.assertIn("python", metadata["tool_versions"])
            self.assertIn("PyYAML", metadata["tool_versions"])


if __name__ == "__main__":
    unittest.main()
