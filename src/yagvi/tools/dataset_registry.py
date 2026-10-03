"""Validate the A1 dataset registry and render its coverage report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from yagvi.paths import load_paths
from yagvi.provenance import stamp_artifact
from yagvi.raw_guard import assert_not_under_raw
from yagvi.registry import (
    check_dataset_coverage,
    load_registry,
    render_registry_report,
    validate_available_payloads,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "report"))
    args = parser.parse_args(argv)
    paths = load_paths()
    registry_path = Path(__file__).resolve().parents[3] / "configs" / "dataset_registry.yaml"
    registry = load_registry(registry_path)
    coverage = check_dataset_coverage(registry=registry)
    paths = load_paths()
    with (paths["manifests_root"] / "raw_manifest.json").open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    payload_validation = validate_available_payloads(registry, paths["raw_root"], manifest)
    payload_by_id = {row["id"]: row for row in payload_validation}
    for row in coverage:
        if row["id"] in payload_by_id:
            row.update({key: value for key, value in payload_by_id[row["id"]].items() if key != "id"})
    discrepancies = [entry for entry in coverage if not entry["covered"]]
    payload_discrepancies = [entry for entry in payload_validation if not entry["passes"]]
    if args.command == "validate":
        print(json.dumps({"schema": "PASS", "coverage": coverage, "discrepancies": discrepancies,
                          "payload_validation": payload_validation, "payload_discrepancies": payload_discrepancies}, indent=2))
        return 1 if discrepancies or payload_discrepancies else 0

    report_path = paths["reports_root"] / "dataset_registry.md"
    assert_not_under_raw(report_path, paths["raw_root"])
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_registry_report(registry, coverage), encoding="utf-8")
    raw_manifest = paths["manifests_root"] / "raw_manifest.json"
    stamp_artifact(registry_path, [raw_manifest], registry, seed=0)
    stamp_artifact(report_path, [raw_manifest, registry_path], {"registry": registry, "coverage": coverage}, seed=0)
    print(json.dumps({"report": str(report_path), "coverage_count": len(coverage), "discrepancies": discrepancies,
                      "payload_validation": payload_validation, "payload_discrepancies": payload_discrepancies}, indent=2))
    return 1 if discrepancies or payload_discrepancies else 0


if __name__ == "__main__":
    raise SystemExit(main())
