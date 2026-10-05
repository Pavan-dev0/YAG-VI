from __future__ import annotations

import unittest
from pathlib import Path

from yagvi.registry import (
    AVAILABLE_IDS,
    EXCLUDED_IDS,
    METADATA_ONLY_IDS,
    RegistryValidationError,
    assert_dataset_allowed,
    check_dataset_coverage,
    load_registry,
    validate_registry,
    validate_available_payloads,
)


class DatasetRegistryTests(unittest.TestCase):
    def test_registry_schema_validates(self) -> None:
        registry = load_registry()
        validate_registry(registry)
        self.assertEqual({item["id"] for item in registry["datasets"]}, {
            *AVAILABLE_IDS,
            *METADATA_ONLY_IDS,
            *EXCLUDED_IDS,
        })

    def test_validator_rejects_uncited_population_or_role_drift(self) -> None:
        registry = load_registry()
        broken = {**registry, "datasets": [dict(item) for item in registry["datasets"]]}
        broken["datasets"][0]["population"] = "inferred value"
        with self.assertRaises(RegistryValidationError):
            validate_registry(broken)

    def test_guard_rejects_controlled_access_datasets_case_insensitively(self) -> None:
        for dataset_id in ("OhioT1DM", "DiaTrend"):
            with self.subTest(dataset=dataset_id), self.assertRaises(PermissionError):
                assert_dataset_allowed(dataset_id)

    def test_guard_rejects_vitaldb_waveform_access(self) -> None:
        with self.assertRaises(PermissionError):
            assert_dataset_allowed("VitalDB", waveform=True)
        assert_dataset_allowed("VitalDB")

    def test_guard_allows_nine_available_datasets(self) -> None:
        for dataset_id in AVAILABLE_IDS:
            with self.subTest(dataset=dataset_id):
                assert_dataset_allowed(dataset_id)

    def test_local_available_folders_are_covered_by_raw_manifest(self) -> None:
        root = Path(__file__).resolve().parents[1]
        coverage = check_dataset_coverage(
            root / "data" / "raw",
            root / "data" / "manifests" / "raw_manifest.json",
        )
        self.assertEqual(len(coverage), 10)  # Nine available datasets plus metadata-only VitalDB.
        self.assertTrue(all(item["covered"] for item in coverage), coverage)

    def test_payload_validator_accepts_eight_present_payloads_and_hupa_missing(self) -> None:
        root = Path(__file__).resolve().parents[1]
        registry = load_registry()
        manifest = __import__("json").loads((root / "data/manifests/raw_manifest.json").read_text())
        results = validate_available_payloads(registry, root / "data/raw", manifest)
        self.assertEqual(len([x for x in results if x["id"] != "hupa_ucm" and x["passes"]]), 8)
        hupa = next(x for x in results if x["id"] == "hupa_ucm")
        self.assertTrue(hupa["passes"])
        self.assertEqual(hupa["payload_file_count"], 0)

        inconsistent = {**registry, "datasets": [dict(item) for item in registry["datasets"]]}
        item = next(x for x in inconsistent["datasets"] if x["id"] == "hupa_ucm")
        item["payload_status"] = "available"
        broken_results = validate_available_payloads(inconsistent, root / "data/raw", manifest)
        self.assertFalse(next(x for x in broken_results if x["id"] == "hupa_ucm")["passes"])

    def test_no_processing_source_mentions_excluded_dataset_ids(self) -> None:
        source_root = Path(__file__).resolve().parents[1] / "src" / "yagvi"
        for source_file in source_root.rglob("*.py"):
            if source_file.name == "registry.py":
                continue  # The registry policy module is the sole intended exclusion enforcement point.
            text = source_file.read_text(encoding="utf-8").casefold()
            with self.subTest(source=source_file.relative_to(source_root)):
                self.assertNotIn("ohiot1dm", text)
                self.assertNotIn("diatrend", text)


if __name__ == "__main__":
    unittest.main()
