"""Bounded, resumable A2b audit for HUPA-UCM and CGMacros."""
from __future__ import annotations

import argparse
import json
import logging
import math
import re
import time
import traceback
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

import numpy as np

from yagvi.paths import load_paths
from yagvi.provenance import stamp_artifact
from yagvi.raw_guard import assert_not_under_raw
from yagvi.registry import load_registry
from yagvi.tools import a2a

CODE_VERSION = "a2b-framework-5"
DATASETS = ("hupa_ucm", "cgmacros")
FILE_STEMS = {"hupa_ucm": "HUPA-UCM", "cgmacros": "CGMacros"}
LOG = logging.getLogger("yagvi.a2b")


def _unknown() -> dict[str, Any]:
    return a2a.tagged(None, "unknown")


def _retag_sampled(value: Any, fraction: str) -> Any:
    """Normalize the legacy A2a sample labels to the exact R2 syntax."""
    if isinstance(value, dict):
        if set(value) >= {"value", "depth"}:
            depth = value["depth"]
            return {**value, "depth": f"sampled({fraction})" if isinstance(depth, str) and depth.startswith("sampled(") else depth}
        return {key: _retag_sampled(item, fraction) for key, item in value.items()}
    if isinstance(value, list):
        return [_retag_sampled(item, fraction) for item in value]
    return value


def _extension(path: str) -> str:
    return PurePosixPath(path).suffix.lower() or "<no extension>"


def _raw_entries(manifest: Mapping[str, Any], local_path: str) -> list[dict[str, Any]]:
    prefix = local_path.rstrip("/") + "/"
    return [dict(item) for item in manifest.get("files", []) if item["path"].startswith(prefix)]


def _file_inventory(entries: list[dict[str, Any]]) -> dict[str, Any]:
    formats = Counter(_extension(item["path"]) for item in entries)
    return {
        "files": a2a.tagged(len(entries), "exact"),
        "bytes": a2a.tagged(sum(item["size"] for item in entries), "exact"),
        "formats": {suffix: a2a.tagged(formats[suffix], "exact") for suffix in sorted(formats)},
        "files_by_path": [{"path": item["path"], "size_bytes": a2a.tagged(item["size"], "exact"),
                           "sha256": item["sha256"]} for item in sorted(entries, key=lambda row: row["path"])],
    }


def _audit_hupa(root: Path, manifest: Mapping[str, Any], local_path: str) -> dict[str, Any]:
    entries = _raw_entries(manifest, local_path)
    inventory = _file_inventory(entries)
    readme = root / "data" / "raw" / local_path / "README_DOWNLOAD.txt"
    evidence = None
    if readme.is_file():
        evidence = readme.read_text(encoding="utf-8", errors="replace")
    payloads = [item for item in entries if Path(item["path"]).name != "README_DOWNLOAD.txt"]
    missing = not payloads
    return {
        "dataset_id": "hupa_ucm", "display_name": "HUPA-UCM", "local_path": local_path,
        "status": "incomplete_data" if missing else "requires_format_inspection",
        "file_inventory": inventory,
        "local_evidence": {"readme_path": f"{local_path}/README_DOWNLOAD.txt" if evidence is not None else None,
                           "readme_text": evidence,
                           "payload_files_present": a2a.tagged(len(payloads), "exact"),
                           "payload_absent": missing},
        "subjects": _unknown(), "subject_identifiers": [], "sessions_per_subject": _unknown(),
        "channels": {}, "native_sampling_rates_hz": _unknown(), "duration_seconds": _unknown(),
        "unique_recording_hours_by_modality": {}, "timestamp_convention": "unknown; no local dataset payload to inspect",
        "labels": {name: "unknown; not locally auditable without dataset payload" for name in
                   ("HR", "SpO2", "respiration", "activity", "affect/stress", "sleep stage", "glucose")},
        "glucose": {"source": "unknown; not locally auditable", "cadence": _unknown(), "units": "unknown",
                    "range": _unknown(), "gaps": "unknown; not locally auditable"},
        "missing_or_corrupt_sections": "Dataset payload is absent locally; content condition cannot be assessed.",
        "sampled_anomalies": "unknown; no local dataset payload to sample",
        "population": "unknown; not locally auditable without dataset payload",
        "demographic_fields": "unknown; not locally auditable without dataset payload",
        "open_issues": ["No dataset payload/archive is present under the local HUPA-UCM folder. The README instructs obtaining it through the official Mendeley Download All control; no unofficial source was used."],
    }


def _column_facts(streams: list[dict[str, Any]]) -> dict[str, Any]:
    columns: dict[str, dict[str, Any]] = {}
    for stream in streams:
        filename = stream["file"]
        for name in stream.get("sampled_headers", []):
            match = re.search(r"(?:\[([^\]]+)\]|\(([^)]+)\))\s*$", name)
            candidate_unit = (match.group(1) or match.group(2)).strip() if match else None
            explicit_unit = candidate_unit if candidate_unit and re.search(
                r"\b(mg\s*/\s*d[lL]|mmol(?:\s*/\s*[lL])?|bpm|kcal|kJ|g|kg|mV|m/s(?:\^?2)?|%|ms|s)\b",
                candidate_unit, re.I) else None
            row = columns.setdefault(name, {"observed_in": [],
                                            "unit": explicit_unit or "not explicitly established by inspected header",
                                            "unit_depth": "header-derived" if explicit_unit else "unknown"})
            row["observed_in"].append(filename)
    for row in columns.values():
        row["observed_in"] = sorted(set(row["observed_in"]))
    return {name: columns[name] for name in sorted(columns)}


def _labels_from_headers(columns: Mapping[str, Any]) -> dict[str, Any]:
    names = list(columns)
    norm = {name: re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip() for name in names}
    aliases = {
        "HR": {"hr", "heart rate", "heart rate bpm"},
        "SpO2": {"spo2", "oxygen saturation", "o2 saturation"},
        "respiration": {"respiration", "respiratory rate", "breathing rate"},
        "activity": {"activity", "activity label", "activity code", "exercise label"},
        "affect/stress": {"affect", "stress", "mood", "stress label"},
        "sleep stage": {"sleep stage", "sleep state", "sleep phase", "sleepstage"},
    }
    result = {}
    for label, expected in aliases.items():
        matches = [name for name in names if norm[name] in expected]
        result[label] = {"status": "header name present; units/semantics not documented locally" if matches else "no matching column name in inspected participant CSV headers",
                         "columns": matches}
    glucose = [name for name in names if re.search(r"\b(glucose|blood sugar|cgm|gl)\b", norm[name])]
    result["glucose"] = {"status": "glucose-related header name present; source/type/units require local documentation" if glucose else
                         "no glucose-related participant column name found",
                         "columns": glucose}
    return result


def _aggregate_sampled_column(streams: list[dict[str, Any]], column: str) -> dict[str, Any]:
    ranges = [stream.get("sampled_value_ranges", {}).get(column, {}) for stream in streams]
    minima = [row.get("minimum", {}).get("value") for row in ranges]
    maxima = [row.get("maximum", {}).get("value") for row in ranges]
    minima = [value for value in minima if isinstance(value, (int, float))]
    maxima = [value for value in maxima if isinstance(value, (int, float))]
    missing = [stream.get("sampled_nan_fraction", {}).get(column, {}).get("value") for stream in streams
               if column in stream.get("sampled_nan_fraction", {})]
    finite_files = sum(value < 1 for value in missing if isinstance(value, (int, float)))
    return {
        "minimum": a2a.tagged(min(minima) if minima else None, "sampled(1/1)"),
        "maximum": a2a.tagged(max(maxima) if maxima else None, "sampled(1/1)"),
        "files_with_column": a2a.tagged(len(missing), "exact"),
        "files_with_any_sampled_numeric_value": a2a.tagged(finite_files, "sampled(1/1)"),
        "sampled_missing_fraction_minimum": a2a.tagged(min(missing) if missing else None, "sampled(1/1)"),
        "sampled_missing_fraction_maximum": a2a.tagged(max(missing) if missing else None, "sampled(1/1)"),
    }


def _timing_record(progress: a2a.Progress | None, elapsed: float,
                   projection: Mapping[str, Any]) -> dict[str, Any]:
    rows = getattr(progress, "timing_rows", []) if progress is not None else []
    csv_rows = [row for row in rows if row.get("stage") == "stream_decompress_count_sample_parse"]
    return {
        "csv_member_count": a2a.tagged(len(csv_rows), "exact"),
        "csv_uncompressed_bytes": a2a.tagged(sum(row["uncompressed_bytes"] for row in csv_rows), "exact"),
        "csv_elapsed_seconds": a2a.tagged(sum(row["seconds"] for row in csv_rows), "exact"),
        "structural_index_elapsed_seconds": next(
            (row["elapsed_seconds"] for row in rows if row.get("stage") == "structural_zip_index"), _unknown()),
        "dataset_elapsed_seconds": a2a.tagged(elapsed, "exact"),
        "projection": dict(projection),
    }


def _audit_cgmacros(root: Path, raw_root: Path, manifest: Mapping[str, Any], local_path: str,
                    seed: int, heartbeat: Path, timing: dict[str, Any]) -> dict[str, Any]:
    entries = _raw_entries(manifest, local_path)
    base: dict[str, Any] = {"dataset_id": "cgmacros", "display_name": "CGMacros", "local_path": local_path,
                            "status": "complete", "file_inventory": _file_inventory(entries)}
    archive_paths = sorted(raw_root / local_path / Path(item["path"]).name for item in entries
                           if Path(item["path"]).suffix.casefold() == ".zip")
    if len(archive_paths) != 1:
        base.update({"status": "failed", "traceback": f"Expected one local ZIP archive based on inventory; found {len(archive_paths)}."})
        return base
    archive_path = archive_paths[0]
    structure_started = time.monotonic()
    archive_file_bytes = archive_path.stat().st_size
    structure: dict[str, Any] = {"archive": archive_path.name,
                                 "archive_bytes": a2a.tagged(archive_file_bytes, "exact"),
        "members": [], "member_count": _unknown(), "file_member_count": _unknown(),
        "directory_member_count": _unknown(), "directories": [], "formats": {},
                                 "participant_directory_names": [], "top_level_csv_paths": [],
                                 "documentation_member_paths": []}
    streams: list[dict[str, Any]] = []
    projection: dict[str, Any] = {"projected_seconds": None, "measured_mb_s": None,
                                  "method": "largest eligible CSV member, streamed once; its result is reused in the audit"}
    progress = None
    failures = []
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:
            all_members = sorted(archive.infolist(), key=lambda m: m.filename)
            members = [m for m in all_members if not m.is_dir()]
            directories = [m for m in all_members if m.is_dir()]
            type_counts = Counter(_extension(m.filename) for m in members)
            structure.update({
                "member_count": a2a.tagged(len(all_members), "exact"),
                "file_member_count": a2a.tagged(len(members), "exact"),
                "directory_member_count": a2a.tagged(len(directories), "exact"),
                "directories": [m.filename for m in directories],
                "formats": {ext: a2a.tagged(type_counts[ext], "exact") for ext in sorted(type_counts)},
                "members": [{"path": m.filename, "uncompressed_size_bytes": a2a.tagged(m.file_size, "exact"),
                             "compressed_size_bytes": a2a.tagged(m.compress_size, "exact"),
                             "format": _extension(m.filename), "compression_type": a2a.tagged(m.compress_type, "exact")}
                            for m in members],
            })
            csv_members = sorted((m for m in members if _extension(m.filename) == ".csv"),
                                 key=lambda m: (-m.file_size, m.filename))
            subject_ids = sorted({match.group(1) for m in members
                                  if (match := re.match(r"CGMacros/(CGMacros-\d+)/", m.filename))})
            structure["participant_directory_names"] = subject_ids
            structure["top_level_csv_paths"] = sorted(m.filename for m in csv_members
                                                       if m.filename.count("/") == 1)
            structure["documentation_member_paths"] = sorted(
                m.filename for m in members
                if _extension(m.filename) in {".txt", ".md", ".readme", ".pdf", ".doc", ".docx"})
            structure["csv_member_count"] = a2a.tagged(len(csv_members), "exact")
            structure["jpg_member_count"] = a2a.tagged(type_counts.get(".jpg", 0), "exact")
            structure["jpg_uncompressed_bytes"] = a2a.tagged(sum(m.file_size for m in members if _extension(m.filename) == ".jpg"), "exact")
            structure_seconds = time.monotonic() - structure_started
            timing["structural_zip_index"] = {"file_type": "ZIP central directory", "bytes_read_for_payload": a2a.tagged(0, "exact"),
                                               "elapsed_seconds": a2a.tagged(structure_seconds, "exact")}
            total_csv_bytes = sum(m.file_size for m in csv_members)
            progress = a2a.Progress(len(csv_members), total_csv_bytes, heartbeat, raw_root)
            progress.timing_rows = []

            # First full member is both the representative throughput sample and an
            # audit result, so no compressed member is reopened for the projection.
            ordered = csv_members
            first_result = None
            if ordered:
                first = ordered[0]
                started = time.monotonic()
                capture: list[dict[str, float | int]] = []
                first_result = a2a._chunked_member_scan(
                    archive, first, dataset_id="cgmacros", seed=seed, delimiter=",", has_header=True,
                    progress=progress.add_bytes, runtime_capture=capture)
                elapsed = max(time.monotonic() - started, 1e-9)
                first_result = _retag_sampled(first_result, f"{len(first_result['sampled_chunks']['value'])}/{max(1, math.ceil(first.file_size / a2a.CHUNK_SIZE))}")
                streams.append(first_result)
                progress.file_done()
                measured_rate = first.file_size / elapsed / 1_000_000
                projected = total_csv_bytes * elapsed / max(first.file_size, 1)
                projection = {"sample_member": first.filename,
                              "sample_uncompressed_bytes": a2a.tagged(first.file_size, "exact"),
                              "sample_elapsed_seconds": a2a.tagged(elapsed, "exact"),
                              "measured_mb_s": a2a.tagged(measured_rate, "exact"),
                              "eligible_csv_uncompressed_bytes": a2a.tagged(total_csv_bytes, "exact"),
                              "projected_seconds": a2a.tagged(projected, "exact"),
                              "limit_seconds": a2a.tagged(a2a.MAX_RUNTIME_SECONDS, "exact"),
                              "method": "total eligible CSV uncompressed bytes * first-member end-to-end seconds / first-member uncompressed bytes; the first member is reused, never reread"}
                timing["throughput_projection"] = projection
                progress.timing_rows.append({"stage": "stream_decompress_count_sample_parse", "suffix": ".csv",
                                             "uncompressed_bytes": first.file_size, "seconds": elapsed})
                if projected > a2a.MAX_RUNTIME_SECONDS:
                    base.update({"status": "runtime_projection_exceeded", "archive_structure": structure,
                                 "streams": streams, "runtime_projection": projection,
                                 "open_issues": ["Stopped after the representative member because the measured projection exceeded the configured limit; remaining CSV members were not scanned."]})
                    timing["file_metrics"] = progress.timing_rows
                    elapsed_total = time.monotonic() - structure_started
                    timing["dataset_elapsed_seconds"] = a2a.tagged(elapsed_total, "exact")
                    base["audit_timing"] = _timing_record(progress, elapsed_total, projection)
                    return base
            for member in ordered[1:]:
                started = time.monotonic()
                try:
                    result = a2a._chunked_member_scan(
                        archive, member, dataset_id="cgmacros", seed=seed, delimiter=",", has_header=True,
                        progress=progress.add_bytes)
                    fraction = f"{len(result['sampled_chunks']['value'])}/{max(1, math.ceil(member.file_size / a2a.CHUNK_SIZE))}"
                    streams.append(_retag_sampled(result, fraction))
                    elapsed = time.monotonic() - started
                    progress.timing_rows.append({"stage": "stream_decompress_count_sample_parse", "suffix": ".csv",
                                                 "uncompressed_bytes": member.file_size, "seconds": elapsed})
                except Exception:
                    failures.append({"member": member.filename, "traceback": traceback.format_exc()})
                finally:
                    progress.file_done()
        participant_streams = [row for row in streams if re.match(r"CGMacros/CGMacros-\d+/", row["file"])]
        auxiliary_streams = [row for row in streams if row not in participant_streams]
        columns = _column_facts(participant_streams)
        participant_headers = set(columns)
        sample_availability = {name: _aggregate_sampled_column(participant_streams, name)
                               for name in sorted(participant_headers)}
        glucose_columns = sorted(name for name in participant_headers
                                 if re.search(r"\b(glucose|blood sugar|cgm|gl)\b", name, re.I))
        auxiliary_glucose = sorted({name for row in auxiliary_streams for name in row.get("sampled_headers", [])
                                    if re.search(r"\b(glucose|blood sugar|cgm|fingerstick|glu|a1c)\b", name, re.I)})
        glucose_ranges = {}
        for name in glucose_columns:
            glucose_ranges[name] = _aggregate_sampled_column(participant_streams, name)
        for name in auxiliary_glucose:
            glucose_ranges[name] = _aggregate_sampled_column(auxiliary_streams, name)
        participant_durations = [row.get("sampled_timestamp_summary", {}).get("duration_seconds", {}).get("value")
                                 for row in participant_streams]
        participant_durations = [value for value in participant_durations if isinstance(value, (int, float))]
        timestamp_hours = sum(participant_durations) / 3600 if participant_durations else None
        rate_hz = [row.get("sampled_timestamp_summary", {}).get("rate_hz", {}).get("value")
                   for row in participant_streams]
        rate_hz = [value for value in rate_hz if isinstance(value, (int, float)) and value > 0]
        for label, facts in _labels_from_headers(columns).items():
            for name in facts["columns"]:
                sample = sample_availability.get(name)
                if sample and sample["files_with_any_sampled_numeric_value"]["value"] == 0:
                    facts["status"] = "header present; no numeric values in sampled chunks"
                elif sample and sample["sampled_missing_fraction_minimum"]["value"] < 1:
                    facts["sampled_data_availability"] = sample
        date_time = []
        durations = []
        sampled_rates = []
        for row in participant_streams:
            summary = row.get("sampled_timestamp_summary", {})
            if summary.get("combined") or summary.get("column"):
                date_time.append({"file": row["file"], "summary": summary})
            rate = summary.get("rate_hz")
            if rate is not None:
                sampled_rates.append({"file": row["file"], "rate_hz": rate})
            duration = summary.get("duration_seconds")
            if duration is not None:
                durations.append({"file": row["file"], "duration_seconds": duration})
        base.update({
            "archive_structure": structure,
            "streams": streams,
            "csv_row_count_total": a2a.tagged(sum(row["row_count"]["value"] for row in streams), "exact"),
            "csv_members_scanned": a2a.tagged(len(streams), "exact"),
            "csv_members_failed": a2a.tagged(len(failures), "exact"),
            "member_failures": failures,
            "subject_evidence": {"candidate_identifiers_from_member_paths": subject_ids,
                                 "candidate_count": a2a.tagged(len(subject_ids), "exact"),
                                 "interpretation": "Archive directory names provide candidate participant identifiers; their subject meaning is not independently documented in local archive files inspected."},
            "sessions_per_subject": _unknown(),
            "participant_csv_columns_and_units": columns,
            "sampled_availability_by_participant_column": sample_availability,
            "auxiliary_csv_headers": [{"file": row["file"], "headers": row.get("sampled_headers", []),
                                       "row_count": row["row_count"]} for row in auxiliary_streams],
            "native_sampling_rates_by_csv": sampled_rates,
            "duration_seconds_by_csv": durations,
            "unique_recording_hours_by_modality": {"timestamped participant-recording span": a2a.tagged(timestamp_hours, "sampled(1/1)") if timestamp_hours is not None else _unknown()},
            "timestamped_recording_span_caveat": "Summed per-participant first-to-last sampled Timestamp span. It is a recorded row-stream span, not device-on duration; no distinct modality boundary was documented locally.",
            "sampled_timestamp_findings": date_time,
            "timestamp_convention": "Unknown unless supported by sampled CSV timestamp columns; timezone remains unspecified absent local documentation.",
            "labels": _labels_from_headers(columns),
            "glucose": {"candidate_columns": sorted(set(glucose_columns) | set(auxiliary_glucose)),
                        "source_evidence_in_header_names": sorted({name for row in streams for name in row.get("sampled_headers", [])
                              if re.search(r"\b(libre|dexcom|fingerstick|contour|lab|a1c)\b", name, re.I)}),
                        "source": "Header names identify candidate Libre/Dexcom, Contour/Fingerstick, and A1c/Lab fields; source mapping and collection method are not documented locally.",
                        "timestamped_row_cadence_hz": a2a.tagged(float(np.median(rate_hz)), "sampled(1/1)") if rate_hz else _unknown(),
                        "cadence_caveat": "This is the sampled participant row timestamp cadence, not an independently documented sensor measurement cadence.",
                        "units": "not established unless explicit in header/documentation",
                        "sampled_ranges_by_column": glucose_ranges,
                        "sampled_missingness_by_column": {name: sample_availability[name] for name in glucose_columns},
                        "gaps": "see sampled timestamp summaries; exhaustive gap scan not performed"},
            "population": "unknown; no population documentation was present in the inspected ZIP member inventory, and no population claim is made from names or filenames",
            "population_evidence": "No cohort/population documentation member was present in the ZIP inventory. Auxiliary bio.csv contains self-report/demographic fields; these fields do not establish a population label.",
            "demographic_fields": sorted({name for row in auxiliary_streams for name in row.get("sampled_headers", [])
                                           if re.fullmatch(r"(?:age|gender|sex|bmi|body weight|weight|height|self identify|diagnosis|diabetes status)",
                                                           re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip())}),
            "demographic_field_sampled_ranges": {name: stream["sampled_value_ranges"].get(name)
                for stream in auxiliary_streams for name in stream.get("sampled_headers", [])
                if name in {field for row in auxiliary_streams for field in row.get("sampled_headers", [])
                            if re.fullmatch(r"(?:age|gender|sex|bmi|body weight|weight|height|self identify|diagnosis|diabetes status)",
                                            re.sub(r"[^a-z0-9]+", " ", field.casefold()).strip())}},
            "missing_corrupt_sections": "No exhaustive corruption scan performed; member-level read failures are listed in member_failures.",
            "sampled_obvious_anomalies": "Only sampled ranges, NaN fractions, and gaps are represented; exhaustive anomaly/flatline/dropout scanning is deferred to A5.",
            "runtime_projection": projection,
            "open_issues": ["Column-name matches are candidates, not semantic confirmation; local documentation is required to establish units, glucose source, population, and meaning."],
            "source_evidence": ["CGMacros_dateshifted365.zip central directory", "CSV member headers and seeded sampled chunks", "SHA256SUMS.txt (listed as local integrity evidence; not treated as semantic documentation)"],
            "role_assessment": {"role": "glucose-linked, supported by participant headers Libre GL and Dexcom GL and auxiliary Contour Fingerstick GLU/A1c PDL (Lab) names",
                                "qualification": "Source names are header evidence; units, measurement protocol and cadence remain unconfirmed."},
        })
        if failures:
            base["status"] = "failed"
        timing["file_metrics"] = progress.timing_rows
        elapsed_total = time.monotonic() - structure_started
        timing["dataset_elapsed_seconds"] = a2a.tagged(elapsed_total, "exact")
        base["audit_timing"] = _timing_record(progress, elapsed_total, projection)
    except Exception:
        base.update({"status": "failed", "traceback": traceback.format_exc(), "archive_structure": structure,
                     "streams": streams})
    return base


def _render_markdown(result: Mapping[str, Any]) -> str:
    return f"# {result.get('display_name', result.get('dataset_id'))} — A2b audit\n\n```json\n" + json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n```\n"


def _timing_markdown(timings: Mapping[str, Any], workers: int) -> str:
    lines = ["# A2b timing report", "", f"Configured worker count: `{json.dumps(a2a.tagged(workers, 'exact'))}`.", "",
             "Projection is based on one representative eligible CSV member streamed end-to-end (decompression, exact LF count, and sampled vectorized parse). Its result is reused as audit output; it is not reopened. Projected eligible work is total CSV uncompressed bytes multiplied by sample elapsed time divided by sample member bytes. JPGs are listed only and excluded from payload parsing.", "",
             "Parallelism was not comparatively measured in A2b; do not infer benefit from configured workers.", ""]
    for dataset, detail in sorted(timings.items()):
        lines.extend([f"## {dataset}", ""])
        if not detail:
            lines.append("No throughput test: no dataset payload eligible for scanning.")
            lines.append("")
            continue
        projection = detail.get("projection")
        if projection:
            lines.append(f"- Throughput sample and projection: `{json.dumps(projection, sort_keys=True)}`")
        byte_count = detail.get("csv_uncompressed_bytes")
        seconds = detail.get("csv_elapsed_seconds")
        member_count = detail.get("csv_member_count")
        if byte_count and seconds and seconds.get("value"):
            rate = byte_count["value"] / 1_000_000 / seconds["value"]
            lines.append("- Actual CSV scan: bytes `" + json.dumps(byte_count) + "`; elapsed seconds `" +
                         json.dumps(seconds) + "`; members `" + json.dumps(member_count) + "`; aggregate MB/s `" +
                         json.dumps(a2a.tagged(rate, "exact")) + "`.")
        if detail.get("structural_index_elapsed_seconds"):
            lines.append(f"- ZIP central-directory indexing elapsed: `{json.dumps(detail['structural_index_elapsed_seconds'])}` seconds.")
        if detail.get("dataset_elapsed_seconds"):
            lines.append(f"- Dataset elapsed: `{json.dumps(detail['dataset_elapsed_seconds'])}` seconds.")
        lines.append("")
    return "\n".join(lines)


def run_a2b(*, repository_root: Path | None = None, seed: int | None = None,
            workers: int | None = None) -> dict[str, Any]:
    root = (repository_root or Path(__file__).resolve().parents[3]).resolve()
    paths = load_paths(root / "configs/paths.yaml")
    with (root / "configs/audit.yaml").open(encoding="utf-8") as stream:
        import yaml
        config = yaml.safe_load(stream)
    settings = config.get("a2a", {})
    audit_seed = int(settings.get("sample_seed", 0) if seed is None else seed)
    worker_count = int(settings.get("workers", 1) if workers is None else workers)
    a2a.MAX_RUNTIME_SECONDS = int(settings.get("max_projected_seconds", a2a.MAX_RUNTIME_SECONDS))
    a2a.CHUNK_SIZE = int(settings.get("chunk_size_bytes", a2a.CHUNK_SIZE))
    raw_root, out = paths["raw_root"], paths["reports_root"] / "audit"
    manifest_path = paths["manifests_root"] / "raw_manifest.json"
    with manifest_path.open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    registry = load_registry(root / "configs/dataset_registry.yaml")
    specs = {row["id"]: row for row in registry["datasets"]}
    jobs = []
    for dataset in DATASETS:
        entries = _raw_entries(manifest, specs[dataset]["local_path"])
        jobs.append((dataset, a2a._dataset_hash(entries)))
    assert_not_under_raw(out, raw_root)
    out.mkdir(parents=True, exist_ok=True)
    heartbeat = out / "A2b.heartbeat.json"
    timings: dict[str, Any] = {}
    def worker(dataset: str) -> dict[str, Any]:
        local = specs[dataset]["local_path"]
        if dataset == "hupa_ucm":
            timings[dataset] = {}
            return _audit_hupa(root, manifest, local)
        return _audit_cgmacros(root, raw_root, manifest, local, audit_seed, heartbeat,
                               timings.setdefault(dataset, {}))
    results, skipped = a2a.execute_resumable(jobs, worker, out, raw_root, worker_count,
                                             filename_by_dataset=FILE_STEMS,
                                             code_version=CODE_VERSION)
    for result in results:
        if result.get("dataset_id") == "cgmacros" and result.get("audit_timing"):
            timings["cgmacros"] = result["audit_timing"]
    provenance_inputs = {"raw_manifest": manifest_path, "registry": root / "configs/dataset_registry.yaml",
                         "audit_config": root / "configs/audit.yaml"}
    for result in results:
        dataset = result["dataset_id"]
        stem = FILE_STEMS[dataset]
        report = out / f"{stem}.json"
        stamp_artifact(report, provenance_inputs, config, audit_seed)
        marker = out / f"{stem}.done.json"
        if result.get("status") == "complete" and marker.exists():
            stamp_artifact(marker, provenance_inputs, config, audit_seed)
        markdown = out / f"{stem}.md"
        a2a._atomic_text(markdown, _render_markdown(result), raw_root)
        stamp_artifact(markdown, provenance_inputs, config, audit_seed)
    timing_path = out / "timing_A2b.md"
    a2a._atomic_text(timing_path, _timing_markdown(timings, worker_count), raw_root)
    stamp_artifact(timing_path, provenance_inputs, config, audit_seed)
    return {"results": sorted(results, key=lambda row: row["dataset_id"]), "workers": worker_count,
            "skipped": skipped, "timings": timings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", nargs="?", default="run", choices=("run",))
    parser.add_argument("--seed", type=int)
    parser.add_argument("--workers", type=int)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run_a2b(seed=args.seed, workers=args.workers)
    print(json.dumps({"datasets": [{"id": row["dataset_id"], "status": row["status"]} for row in result["results"]],
                      "workers": result["workers"], "skipped": result["skipped"]}, sort_keys=True))
    return 0 if all(row.get("status") in {"complete", "incomplete_data"} for row in result["results"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
