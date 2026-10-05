"""Dataset registry loading, validation, coverage checks, and access policy."""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

import yaml

from yagvi.paths import load_paths

NOT_FOUND = "not found in dataset folder: verify manually"
POPULATION_TODO = "to be filled by A2"
AVAILABLE_IDS = frozenset(
    {
        "ppg_dalia",
        "wesad",
        "mhealth",
        "bidmc",
        "d1namo",
        "cgmacros",
        "physiocgm",
        "hupa_ucm",
        "big_ideas_v1_1_3",
    }
)
METADATA_ONLY_IDS = frozenset({"vitaldb"})
EXCLUDED_IDS = frozenset({"ohiot1dm", "diatrend"})
REQUIRED_IDS = AVAILABLE_IDS | METADATA_ONLY_IDS | EXCLUDED_IDS
REQUIRED_FIELDS = frozenset(
    {
        "id",
        "display_name",
        "version",
        "local_path",
        "source",
        "citation",
        "licence_or_data_use",
        "access_status",
        "integrity_status",
        "population",
        "provisional_role",
        "notes",
    }
)
EXPECTED_ROLES = {
    "ppg_dalia": "pretraining and physiological supervision",
    "wesad": "pretraining and physiological supervision",
    "mhealth": "pretraining and physiological supervision",
    "bidmc": "physiological supervision",
    "d1namo": "glucose-linked",
    "cgmacros": "glucose-linked",
    "physiocgm": "glucose-linked",
    "hupa_ucm": "glucose-linked",
    "big_ideas_v1_1_3": "glucose-linked",
    "vitaldb": "registry only",
    "ohiot1dm": "excluded",
    "diatrend": "excluded",
}
ACCESS_BY_ID = {
    **{dataset_id: "available" for dataset_id in AVAILABLE_IDS},
    "vitaldb": "metadata_only",
    **{dataset_id: "excluded_controlled_access_unavailable" for dataset_id in EXCLUDED_IDS},
}


class RegistryValidationError(ValueError):
    """Raised when a registry does not satisfy the A1 schema and policy."""


def _default_registry_path() -> Path:
    return Path(__file__).resolve().parents[2] / "configs" / "dataset_registry.yaml"


def load_registry(path: str | Path | None = None, *, validate: bool = True) -> dict[str, Any]:
    """Load the configured dataset registry and validate it by default."""
    registry_path = Path(path).resolve() if path is not None else _default_registry_path()
    with registry_path.open("r", encoding="utf-8") as stream:
        registry = yaml.safe_load(stream)
    if not isinstance(registry, dict):
        raise RegistryValidationError("Registry root must be a mapping")
    if validate:
        validate_registry(registry)
    return registry


def validate_registry(registry: Mapping[str, Any]) -> None:
    """Raise a single readable error containing all registry schema issues."""
    problems: list[str] = []
    if registry.get("schema_version") != 1:
        problems.append("schema_version must be 1")
    datasets = registry.get("datasets")
    if not isinstance(datasets, list):
        raise RegistryValidationError("datasets must be a list")

    seen: set[str] = set()
    for index, item in enumerate(datasets):
        prefix = f"datasets[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{prefix} must be a mapping")
            continue
        missing = REQUIRED_FIELDS - item.keys()
        if missing:
            problems.append(f"{prefix} missing fields: {', '.join(sorted(missing))}")
        for field in REQUIRED_FIELDS & item.keys():
            value = item[field]
            if not isinstance(value, str) or not value.strip():
                problems.append(f"{prefix}.{field} must be a non-empty string")
        dataset_id = item.get("id")
        if not isinstance(dataset_id, str):
            continue
        if dataset_id in seen:
            problems.append(f"duplicate dataset id: {dataset_id}")
        seen.add(dataset_id)
        if dataset_id not in REQUIRED_IDS:
            problems.append(f"unexpected dataset id: {dataset_id}")
            continue
        population = item.get("population")
        documented_population = isinstance(population, str) and population.endswith(
            ("(captured evidence: reports/audit/MHEALTH.json)",
             "(captured evidence: reports/audit/BIDMC.json)")
        )
        if population != POPULATION_TODO and population != "not established by local documentation" and not documented_population:
            problems.append(f"{prefix}.population must be the A2 placeholder, an explicit unknown, or a cited A2 evidence value")
        if item.get("provisional_role") != EXPECTED_ROLES[dataset_id]:
            problems.append(f"{prefix}.provisional_role does not match the A1 contract")
        if item.get("access_status") != ACCESS_BY_ID[dataset_id]:
            problems.append(f"{prefix}.access_status does not match the A1 access policy")
        local_path = item.get("local_path")
        if dataset_id in AVAILABLE_IDS:
            if item.get("payload_status") not in {"available", "payload_missing"}:
                problems.append(f"{prefix}.payload_status must be available or payload_missing")
            for threshold in ("minimum_payload_file_count", "minimum_payload_total_bytes"):
                if not isinstance(item.get(threshold), int) or item[threshold] < 1:
                    problems.append(f"{prefix}.{threshold} must be a positive integer")
            if dataset_id == "hupa_ucm" and item.get("payload_status") != "payload_missing":
                problems.append(f"{prefix}.payload_status must be payload_missing until payload is present")
            if dataset_id != "hupa_ucm" and item.get("payload_status") != "available":
                problems.append(f"{prefix}.payload_status must be available")
        if isinstance(local_path, str):
            pure_path = PurePosixPath(local_path)
            if pure_path.is_absolute() or ".." in pure_path.parts:
                problems.append(f"{prefix}.local_path must be a safe path relative to raw_root")
    missing_ids = REQUIRED_IDS - seen
    if missing_ids:
        problems.append(f"missing dataset ids: {', '.join(sorted(missing_ids))}")
    if problems:
        raise RegistryValidationError("Invalid dataset registry:\n- " + "\n- ".join(problems))


def validate_available_payloads(registry: Mapping[str, Any], raw_root: str | Path,
                                manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Check that payload-available entries have non-placeholder files meeting configured minima."""
    root = Path(raw_root)
    def is_payload(path: str) -> bool:
        name = Path(path).name.casefold()
        return not (name.startswith("readme") or "placeholder" in name or name in {".gitkeep", ".keep"})
    results = []
    for item in registry["datasets"]:
        if item["id"] not in AVAILABLE_IDS:
            continue
        prefix = item["local_path"].rstrip("/") + "/"
        entries = [entry for entry in manifest.get("files", []) if entry["path"].startswith(prefix)
                   and is_payload(entry["path"])]
        count = len(entries)
        size = sum(int(entry["size"]) for entry in entries)
        passes = (item["payload_status"] == "payload_missing" and count == 0 and size == 0) or (
            item["payload_status"] == "available" and count >= item["minimum_payload_file_count"]
            and size >= item["minimum_payload_total_bytes"])
        results.append({"id": item["id"], "payload_status": item["payload_status"],
                        "payload_file_count": count, "payload_total_bytes": size, "passes": passes})
    return results


def _normalize_id(dataset_id: str) -> str:
    return re.sub(r"[^a-z0-9]", "", dataset_id.casefold())


def assert_dataset_allowed(
    dataset_id: str,
    *,
    waveform: bool = False,
    registry: Mapping[str, Any] | None = None,
) -> None:
    """Enforce dataset access policy before a future loader opens data.

    Metadata-only VitalDB registry access is allowed; waveform access is not.
    The nine explicitly available datasets are allowed. Excluded controlled-
    access datasets and unknown identifiers are rejected.
    """
    current = registry if registry is not None else load_registry()
    normalized = _normalize_id(dataset_id)
    item = next(
        (row for row in current["datasets"] if _normalize_id(row["id"]) == normalized),
        None,
    )
    if item is None:
        raise ValueError(f"Unknown dataset id: {dataset_id}")
    if item["access_status"] == "excluded_controlled_access_unavailable":
        raise PermissionError(f"Dataset is excluded and unavailable: {item['id']}")
    if item["access_status"] == "metadata_only" and waveform:
        raise PermissionError("VitalDB is metadata-only; waveform access is prohibited")
    if item["access_status"] not in {"available", "metadata_only"}:
        raise PermissionError(f"Dataset access is not permitted: {item['id']}")


def check_dataset_coverage(
    raw_root: str | Path | None = None,
    manifest_path: str | Path | None = None,
    *,
    registry: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Compare allowed local dataset directories to raw-manifest entries."""
    configured = load_paths()
    root = Path(raw_root).resolve() if raw_root is not None else configured["raw_root"]
    manifest_file = (
        Path(manifest_path).resolve()
        if manifest_path is not None
        else configured["manifests_root"] / "raw_manifest.json"
    )
    with manifest_file.open("r", encoding="utf-8") as stream:
        manifest = json.load(stream)
    relative_files = [entry["path"] for entry in manifest.get("files", [])]
    current = registry if registry is not None else load_registry()
    coverage: list[dict[str, Any]] = []
    for item in current["datasets"]:
        if item["access_status"] not in {"available", "metadata_only"}:
            continue
        local = item["local_path"].rstrip("/")
        count = sum(1 for relative in relative_files if relative.startswith(local + "/"))
        exists = (root / Path(*PurePosixPath(local).parts)).is_dir()
        coverage.append(
            {
                "id": item["id"],
                "display_name": item["display_name"],
                "local_path": local,
                "directory_exists": exists,
                "manifest_file_count": count,
                "covered": exists and count > 0,
            }
        )
    return coverage


def render_registry_report(
    registry: Mapping[str, Any], coverage: list[Mapping[str, Any]]
) -> str:
    """Render a human-readable registry report from registry and coverage data."""
    rows = [
        "# YAG-VI dataset registry",
        "",
        "This report is rendered from `configs/dataset_registry.yaml`. Roles remain provisional; population fields reflect A2 captured evidence or explicitly remain not established.",
        "",
        "| Dataset | Version | Raw path (relative to `raw_root`) | Access | Payload | Payload files / bytes | Integrity | Provisional role | Manifest files |",
        "|---|---|---|---|---|---:|---|---|---:|",
    ]
    coverage_by_id = {item["id"]: item for item in coverage}
    for item in registry["datasets"]:
        local = item["local_path"].replace("|", "\\|")
        summary = coverage_by_id.get(item["id"])
        manifest_count = str(summary["manifest_file_count"]) if summary else "not checked (excluded)"
        payload_count = (f"{summary['payload_file_count']} / {summary['payload_total_bytes']}" if summary and "payload_file_count" in summary else "not applicable")
        rows.append(
            f"| {item['display_name']} | {item['version']} | `{local}` | {item['access_status']} | {item.get('payload_status', 'not assessed')} | {payload_count} | "
            f"{item['integrity_status']} | {item['provisional_role']} | {manifest_count} |"
        )
    rows.extend(["", "## Provenance fields", ""])
    for item in registry["datasets"]:
        rows.extend(
            [
                f"### {item['display_name']}",
                "",
                f"- Source: {item['source']}",
                f"- Citation: {item['citation']}",
                f"- Licence or data-use terms: {item['licence_or_data_use']}",
                f"- Population: {item['population']}",
                f"- Notes: {item['notes']}",
                *( [f"- Official source instructions (quoted): > {item['official_source_excerpt']}"] if item.get("official_source_excerpt") else [] ),
                "",
            ]
        )
    rows.extend(["## Coverage", "", "Coverage checks the configured local directory and verifies that at least one file beneath its exact local path appears in `data/manifests/raw_manifest.json`. Excluded datasets are not checked.", ""])
    discrepancies = [item for item in coverage if not item["covered"]]
    rows.append("Result: PASS; every available and metadata-only directory is present and covered." if not discrepancies else "Result: DISCREPANCIES FOUND.")
    if discrepancies:
        rows.extend("- " + json.dumps(dict(item), sort_keys=True) for item in discrepancies)
    rows.append("")
    return "\n".join(rows)
