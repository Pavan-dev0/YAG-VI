"""Streaming, read-only raw-data inventory and A2 audit report generator."""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import hashlib
import io
import json
import math
import multiprocessing
import os
import pickle
import re
import statistics
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Iterable, Mapping

import yaml
import numpy as np

from yagvi.paths import load_paths
from yagvi.provenance import stamp_artifact
from yagvi.raw_guard import assert_not_under_raw
from yagvi.registry import AVAILABLE_IDS, load_registry


def _parse_timestamp(value: str) -> tuple[float, str, str] | None:
    value = value.strip()
    if not value:
        return None
    try:
        number = float(value)
        if math.isfinite(number):
            if number > 100_000_000:
                return number, "unix_epoch_seconds", value
            return number, "relative_seconds", value
    except ValueError:
        pass
    text = value.replace("Z", "+00:00")
    try:
        stamp = dt.datetime.fromisoformat(text)
    except ValueError:
        stamp = None
        for pattern in (
            "%d/%m/%Y %H:%M:%S.%f",
            "%d/%m/%Y %H:%M:%S",
            "%m/%d/%y %H:%M:%S.%f",
            "%m/%d/%y %H:%M:%S",
            "%m/%d/%y %H:%M",
            "%m/%d/%Y %H:%M:%S.%f",
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
        ):
            try:
                stamp = dt.datetime.strptime(value, pattern)
                break
            except ValueError:
                continue
    if stamp is None:
        return None
    if stamp.tzinfo is not None:
        return stamp.timestamp(), "timezone_aware_datetime", value
    epoch = dt.datetime(1970, 1, 1)
    return (stamp - epoch).total_seconds(), "timezone_naive_datetime", value


class NumericStats:
    def __init__(self, repeat_threshold: int) -> None:
        self.count = 0
        self.missing = 0
        self.non_numeric = 0
        self.non_finite = 0
        self.minimum: float | None = None
        self.maximum: float | None = None
        self.previous: float | None = None
        self.current_run = 0
        self.longest_run = 0
        self.candidate_runs = 0
        self.repeat_threshold = repeat_threshold
        self._candidate_open = False

    def add(self, raw: str) -> None:
        value_text = raw.strip()
        if not value_text:
            self.missing += 1
            self._close_run()
            return
        try:
            value = float(value_text)
        except ValueError:
            self.non_numeric += 1
            self._close_run()
            return
        if not math.isfinite(value):
            self.non_finite += 1
            self._close_run()
            return
        self.count += 1
        self.minimum = value if self.minimum is None else min(self.minimum, value)
        self.maximum = value if self.maximum is None else max(self.maximum, value)
        if self.previous is not None and value == self.previous:
            self.current_run += 1
            self.longest_run = max(self.longest_run, self.current_run)
            if self.current_run >= self.repeat_threshold and not self._candidate_open:
                self.candidate_runs += 1
                self._candidate_open = True
        else:
            self.current_run = 1
            self._candidate_open = False
        self.previous = value

    def _close_run(self) -> None:
        self.current_run = 0
        self.previous = None
        self._candidate_open = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "numeric_count": self.count,
            "missing_or_non_numeric": self.missing,
            "non_numeric_text_values": self.non_numeric,
            "non_finite": self.non_finite,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "longest_identical_run_samples": self.longest_run,
            "flatline_candidate_runs": self.candidate_runs,
        }


class TimeStats:
    def __init__(self) -> None:
        self.count = 0
        self.invalid = 0
        self.duplicates = 0
        self.backwards = 0
        self.first_value: str | None = None
        self.last_value: str | None = None
        self.first: float | None = None
        self.last: float | None = None
        self.kind: str | None = None
        self.intervals: collections.Counter[float] = collections.Counter()
        self.interval_count = 0

    def add(self, value: str) -> None:
        parsed = _parse_timestamp(value)
        if parsed is None:
            self.invalid += bool(value.strip())
            return
        stamp, kind, literal = parsed
        if self.count == 0:
            self.first = stamp
            self.first_value = literal
            self.kind = kind
        if self.last is not None:
            delta = stamp - self.last
            if delta == 0:
                self.duplicates += 1
            elif delta < 0:
                self.backwards += 1
            else:
                self.intervals[round(delta, 9)] += 1
                self.interval_count += 1
        self.last = stamp
        self.last_value = literal
        self.count += 1

    def as_dict(self, gap_ratio: float) -> dict[str, Any]:
        mode_delta = None
        if self.intervals:
            mode_delta = self.intervals.most_common(1)[0][0]
        gap_count = 0
        if mode_delta and mode_delta > 0:
            gap_count = sum(
                count for interval, count in self.intervals.items() if interval > mode_delta * gap_ratio
            )
        duration = self.last - self.first if self.last is not None and self.first is not None else None
        return {
            "timestamp_count": self.count,
            "timestamp_parse_failures": self.invalid,
            "first_timestamp": self.first_value,
            "last_timestamp": self.last_value,
            "timestamp_kind": self.kind,
            "duration_seconds": duration,
            "modal_positive_interval_seconds": mode_delta,
            "modal_interval_rate_hz": (1.0 / mode_delta) if mode_delta else None,
            "duplicate_timestamps": self.duplicates,
            "backwards_timestamps": self.backwards,
            "intervals_over_configured_gap_ratio": gap_count,
            "gap_ratio_threshold": gap_ratio,
        }


def scan_csv_stream(
    stream: BinaryIO,
    *,
    repeat_threshold: int,
    gap_ratio: float,
    encoding: str = "utf-8-sig",
) -> dict[str, Any]:
    """Scan a headered delimited text file incrementally; retain summaries only."""
    text_stream = io.TextIOWrapper(stream, encoding=encoding, errors="replace", newline="")
    reader = csv.reader(text_stream)
    try:
        headers = next(reader)
    except StopIteration:
        return {"headers": [], "rows": 0, "empty": True, "channels": {}, "timestamps": {}}
    headers = [name.strip().lstrip("\ufeff") for name in headers]
    normalized = [name.casefold() for name in headers]
    timestamp_index = next(
        (
            index
            for index, name in enumerate(normalized)
            if "timestamp" in name or "datetime" in name or name == "time" or name.startswith("time [")
        ),
        None,
    )
    date_index = next((index for index, name in enumerate(normalized) if name == "date"), None)
    time_index = next((index for index, name in enumerate(normalized) if name == "time"), None)
    timestamp_indices: set[int] = set()
    paired_date_time = timestamp_index is None and date_index is not None and time_index is not None
    if timestamp_index is not None:
        timestamp_indices.add(timestamp_index)
    elif paired_date_time:
        timestamp_indices.update((date_index, time_index))
    channels = {header: NumericStats(repeat_threshold) for i, header in enumerate(headers) if i not in timestamp_indices}
    category_columns = {
        index: collections.Counter()
        for index, name in enumerate(normalized)
        if any(key in name for key in ("event type", "event subtype", "meal type", "activity", "label", "gender"))
    }
    times = TimeStats()
    rows = 0
    empty_rows = 0
    malformed_rows = 0
    for row in reader:
        if not row or not any(cell.strip() for cell in row):
            empty_rows += 1
            continue
        rows += 1
        if len(row) != len(headers):
            malformed_rows += 1
        if timestamp_index is not None or paired_date_time:
            if paired_date_time:
                raw_time = " ".join(
                    row[index] if index is not None and index < len(row) else ""
                    for index in (date_index, time_index)
                ).strip()
            else:
                raw_time = row[timestamp_index] if timestamp_index < len(row) else ""
            if raw_time.strip():
                times.add(raw_time)
        for index, header in enumerate(headers):
            if index in timestamp_indices:
                continue
            channels[header].add(row[index] if index < len(row) else "")
            if index in category_columns and index < len(row) and row[index].strip():
                value = row[index].strip()
                if value in category_columns[index] or len(category_columns[index]) < 100:
                    category_columns[index][value] += 1
    return {
        "headers": headers,
        "rows": rows,
        "empty_rows": empty_rows,
        "malformed_rows": malformed_rows,
        "empty": rows == 0,
        "channels": {name: stats.as_dict() for name, stats in channels.items()},
        "timestamps": times.as_dict(gap_ratio) if timestamp_index is not None or paired_date_time else {},
        "categorical_values": {headers[index]: dict(sorted(counter.items())) for index, counter in category_columns.items()},
    }


def _inventory_for(
    dataset: Mapping[str, Any], manifest_files: list[Mapping[str, Any]]
) -> dict[str, Any]:
    prefix = dataset["local_path"].rstrip("/") + "/"
    entries = [dict(item) for item in manifest_files if item["path"].startswith(prefix)]
    formats = collections.Counter(PurePosixPath(item["path"]).suffix.lower() or "<no extension>" for item in entries)
    total_bytes = sum(item["size"] for item in entries)
    folders: set[str] = set()
    for item in entries:
        parts = PurePosixPath(item["path"]).parts[:-1]
        folders.update("/".join(parts[:depth]) for depth in range(1, len(parts) + 1))
    return {
        "raw_file_count": len(entries),
        "raw_bytes": total_bytes,
        "formats": dict(sorted(formats.items())),
        "folder_structure": sorted(folders),
        "files": entries,
    }


def _zip_inventory(path: Path, structure_limit: int) -> dict[str, Any]:
    with zipfile.ZipFile(path, "r") as archive:
        infos = archive.infolist()
        file_infos = [item for item in infos if not item.is_dir()]
        extensions = collections.Counter(PurePosixPath(item.filename).suffix.lower() or "<no extension>" for item in file_infos)
        dirs = sorted({str(PurePosixPath(item.filename).parent) for item in infos if PurePosixPath(item.filename).parent != PurePosixPath(".")})
        return {
            "archive": path.name,
            "member_count_including_directories": len(infos),
            "file_count": len(file_infos),
            "uncompressed_bytes": sum(item.file_size for item in file_infos),
            "formats": dict(sorted(extensions.items())),
            "directories": dirs[:structure_limit],
            "directory_list_truncated": len(dirs) > structure_limit,
            "members": file_infos,
        }


def _stream_archive_csv(
    archive: zipfile.ZipFile,
    member: zipfile.ZipInfo,
    *,
    repeat_threshold: int,
    gap_ratio: float,
) -> dict[str, Any]:
    with archive.open(member, "r") as stream:
        return scan_csv_stream(stream, repeat_threshold=repeat_threshold, gap_ratio=gap_ratio)


def _empatica_stream(
    archive: zipfile.ZipFile,
    member: zipfile.ZipInfo,
    *,
    repeat_threshold: int,
) -> dict[str, Any]:
    stats: list[NumericStats] = []
    with archive.open(member, "r") as binary:
        text = io.TextIOWrapper(binary, encoding="utf-8-sig", errors="replace")
        start_line = text.readline().strip()
        rate_line = text.readline().strip()
        try:
            starts = [float(token.strip()) for token in start_line.split(",")]
        except ValueError:
            starts = []
        try:
            rates = [float(token.strip()) for token in rate_line.split(",")]
        except ValueError:
            rates = []
        rows = 0
        malformed_rows = 0
        for line in text:
            values = [token.strip() for token in line.strip().split(",")]
            if not values or not any(values):
                continue
            if len(stats) < len(values):
                stats.extend(NumericStats(repeat_threshold) for _ in range(len(values) - len(stats)))
            if len(values) != len(rates) and len(rates) > 1:
                malformed_rows += 1
            for index, value in enumerate(values):
                stats[index].add(value)
            rows += 1
    rate = rates[0] if rates else None
    start = starts[0] if starts else None
    duration = rows / rate if rate and rate > 0 else None
    return {
        "headers": [],
        "rows": rows,
        "empty": rows == 0,
        "malformed_rows": malformed_rows,
        "sample_count": rows,
        "declared_start_epoch_seconds": start,
        "declared_sample_rates_hz": rates,
        "duration_seconds_from_declared_rate": duration,
        "timestamps": {
            "timestamp_kind": "unix_epoch_seconds in first line; generated sample positions, not per-sample timestamps",
            "sample_rate_empirical_from_timestamps": False,
            "rate_source": "second line of sensor CSV, described in archive-local info.txt",
            "start_timezone": "UTC per archive-local info.txt",
        },
        "channels": {f"column_{i + 1}": value.as_dict() for i, value in enumerate(stats)},
    }


class RestrictedNumpyUnpickler(pickle.Unpickler):
    """Read numeric WESAD pickle arrays without permitting arbitrary globals."""

    def find_class(self, module: str, name: str) -> Any:
        allowed = {
            ("builtins", "dict"): dict,
            ("builtins", "list"): list,
            ("builtins", "tuple"): tuple,
            ("builtins", "set"): set,
            ("builtins", "frozenset"): frozenset,
            ("builtins", "str"): str,
            ("builtins", "bytes"): bytes,
            ("builtins", "int"): int,
            ("builtins", "float"): float,
            ("builtins", "slice"): slice,
            ("numpy", "ndarray"): np.ndarray,
            ("numpy", "dtype"): np.dtype,
            ("numpy.core.multiarray", "_reconstruct"): np.core.multiarray._reconstruct,
            ("numpy._core.multiarray", "_reconstruct"): np.core.multiarray._reconstruct,
            ("numpy.core.multiarray", "scalar"): np.core.multiarray.scalar,
            ("numpy._core.multiarray", "scalar"): np.core.multiarray.scalar,
        }
        try:
            return allowed[(module, name)]
        except KeyError as exc:
            raise pickle.UnpicklingError(f"global not permitted in dataset pickle: {module}.{name}") from exc


def _array_info(value: Any) -> dict[str, Any]:
    array = np.asarray(value)
    if not array.size or not np.issubdtype(array.dtype, np.number):
        return {"shape": list(array.shape), "dtype": str(array.dtype), "count": int(array.size)}
    finite = array[np.isfinite(array)]
    return {
        "shape": list(array.shape),
        "dtype": str(array.dtype),
        "count": int(array.size),
        "minimum": float(finite.min()) if finite.size else None,
        "maximum": float(finite.max()) if finite.size else None,
        "finite_count": int(finite.size),
    }


def _audit_ppg_dalia(dataset: Mapping[str, Any], raw_root: Path, repeat_threshold: int) -> dict[str, Any]:
    from scipy.io import loadmat

    directory = raw_root / dataset["local_path"]
    subjects: set[str] = set()
    per_subject: collections.Counter[str] = collections.Counter()
    activities: collections.Counter[str] = collections.Counter()
    signals: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    reference_hr: list[float] = []
    demographics: dict[str, dict[str, Any]] = {}
    issues: list[str] = []
    for path in sorted(directory.glob("*.mat")):
        try:
            payload = loadmat(path, variable_names=["data"], squeeze_me=True, struct_as_record=False)
            records = np.asarray(payload["data"], dtype=object).reshape(-1)
        except Exception as exc:
            issues.append(f"{path.name}: MATLAB read failed: {type(exc).__name__}: {exc}")
            continue
        for record in records:
            fix = record.fix
            subject = str(fix.subj_name)
            activity = str(fix.activity)
            subjects.add(subject)
            per_subject[subject] += 1
            activities[activity] += 1
            demographics[subject] = {
                "age": int(fix.age),
                "weight": int(fix.weight),
                "height": int(fix.height),
                "gender": str(fix.gender),
                "skin_type": int(fix.skin_type),
                "exercise_freq": int(fix.exercise_freq),
                "units_metadata_fields": {
                    name: str(getattr(fix.units, name)) for name in fix.units._fieldnames
                },
            }
            for key, label in (
                ("ppg", "PPG"),
                ("ecg", "ECG"),
                ("acc_ppg_site", "ACC"),
                ("eda_w", "EDA"),
                ("temp_w", "temperature"),
            ):
                signal = getattr(record, key)
                values = np.asarray(signal.v)
                fs = float(signal.fs)
                finite = values[np.isfinite(values)]
                numeric = NumericStats(repeat_threshold)
                for value in values:
                    numeric.add(str(value))
                signals[label].append(
                    {
                        "file": path.name,
                        "subject_id": subject,
                        "recording_label": activity,
                        "sample_count": int(values.size),
                        "stored_sample_rate_hz": fs,
                        "rate_empirically_verified_from_timestamps": False,
                        "duration_seconds_from_sample_count_and_stored_rate": float(values.size / fs) if fs else None,
                        "minimum": float(finite.min()) if finite.size else None,
                        "maximum": float(finite.max()) if finite.size else None,
                        "constant_whole_channel": bool(finite.size and np.all(finite == finite[0])),
                        "flatline_candidate_runs_100_samples_or_more": numeric.candidate_runs,
                    }
                )
            try:
                hr = np.asarray(record.ref.param.hr).reshape(-1)
                reference_hr.extend(float(item) for item in hr if np.isfinite(item))
            except (AttributeError, TypeError, ValueError):
                issues.append(f"{path.name}/{subject}: reference HR field could not be interpreted")
    rates = {name: sorted({item["stored_sample_rate_hz"] for item in values}) for name, values in signals.items()}
    return {
        "subjects": {"count": len(subjects), "identifiers": sorted(subjects)},
        "sessions_per_subject": {key: per_subject[key] for key in sorted(per_subject)},
        "recordings_by_activity_file_label": dict(sorted(activities.items())),
        "channels": {
            name: {"unit": "not stated in loaded MATLAB fields", "observed_rates_hz": rates.get(name, [])}
            for name in ("PPG", "ECG", "ACC", "EDA", "temperature")
        } | {"reference HR": {"unit": "not stated in loaded MATLAB fields", "value_count": len(reference_hr)}},
        "recording_measurements": {key: values for key, values in sorted(signals.items())},
        "demographic_fields_observed": ["age", "weight", "height", "gender", "skin_type", "exercise_freq"],
        "demographic_values_by_subject": demographics,
        "timestamp_convention": "No per-sample timestamp array is present in loaded signal fields. Stored fs fields and sample counts were used for duration only; no timezone or timestamp origin could be verified.",
        "labels": {"activity": "activity string stored in fix.activity", "HR": "reference values in ref.param.hr; unit/source details not stated in loaded fields", "SpO2": "not found", "respiration": "not found", "affect_stress": "not found", "sleep_stage": "not found", "glucose": "not found"},
        "population": "No cohort-level population label found in inspected fields; per-subject demographic fields are present.",
        "open_issues": issues,
    }


def _audit_wesad(
    dataset: Mapping[str, Any], raw_root: Path, repeat_threshold: int, gap_ratio: float, structure_limit: int
) -> dict[str, Any]:
    archive_path = next((raw_root / dataset["local_path"]).glob("*.zip"))
    subjects: set[str] = set()
    sessions: collections.Counter[str] = collections.Counter()
    e4_streams: list[dict[str, Any]] = []
    pickle_records: list[dict[str, Any]] = []
    issues: list[str] = []
    archive_layout = _zip_inventory(archive_path, structure_limit)
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            match = re.match(r"WESAD/(S\d+)/", member.filename)
            if not match:
                continue
            subject = match.group(1)
            subjects.add(subject)
            if member.filename.endswith(".pkl"):
                sessions[subject] += 1
                try:
                    with archive.open(member) as binary:
                        payload = RestrictedNumpyUnpickler(binary).load()
                    signal_info: dict[str, Any] = {}
                    for location, branches in payload.get("signal", {}).items():
                        signal_info[location] = {
                            name: _array_info(value) for name, value in branches.items()
                        }
                    labels = np.asarray(payload.get("label", []))
                    label_values, label_counts = np.unique(labels, return_counts=True) if labels.size else ([], [])
                    pickle_records.append(
                        {
                            "member": member.filename,
                            "subject_identifier_in_pickle": str(payload.get("subject", "not present")),
                            "signal_branches": signal_info,
                            "label_value_counts": {str(value): int(count) for value, count in zip(label_values, label_counts)},
                            "pickle_sample_timestamps_present": False,
                        }
                    )
                    payload = None
                except Exception as exc:
                    issues.append(f"{member.filename}: restricted pickle inspection failed: {type(exc).__name__}: {exc}")
            elif "_E4_Data/" in member.filename and member.filename.lower().endswith(".csv"):
                with archive.open(member) as binary:
                    if member.filename.endswith("/IBI.csv"):
                        # IBI is relative-time/event data, not a regularly sampled stream.
                        parsed = _scan_ibi_member(binary, repeat_threshold=repeat_threshold, gap_ratio=gap_ratio)
                    elif member.filename.endswith("/tags.csv"):
                        parsed = {"rows": sum(1 for _ in binary), "timestamps": {}, "channels": {}, "event_file": True}
                    else:
                        parsed = _empatica_stream(archive, member, repeat_threshold=repeat_threshold)
                channel = PurePosixPath(member.filename).name.removesuffix(".csv")
                e4_streams.append({"member": member.filename, "subject_id": subject, "channel": channel, **parsed})
    observed_channels: set[str] = set()
    for row in pickle_records:
        observed_channels.update(
            f"{where}.{name}" for where, values in row["signal_branches"].items() for name in values
        )
    for row in e4_streams:
        if row["channel"] not in {"IBI", "tags"}:
            observed_channels.add(f"wrist_e4.{row['channel']}")
    return {
        "archive_inventory": {key: value for key, value in archive_layout.items() if key != "members"},
        "subjects": {"count": len(subjects), "identifiers": sorted(subjects, key=lambda value: int(value[1:]))},
        "sessions_per_subject": {subject: sessions[subject] for subject in sorted(sessions)},
        "channels_observed": sorted(observed_channels),
        "pickle_streams": pickle_records,
        "empatica_streams": e4_streams,
        "timestamp_convention": "E4 files use a Unix start timestamp (UTC) and a sample-rate row; individual samples have no timestamp column. IBI timestamps are relative seconds. Pickle arrays expose no timestamp vectors in their inspected structure.",
        "labels": {"HR": "wrist E4 HR and pickle label/signal structures present; exact physiological target semantics not mapped in local docs", "SpO2": "not observed", "respiration": "Resp channel found in chest pickle branches where decoded", "activity": "pickle label values observed; value-to-class mapping not confirmed from local documentation", "affect_stress": "pickle label values observed; value-to-class mapping not confirmed from local documentation", "sleep_stage": "no documented sleep-stage field or code mapping found", "glucose": "not observed"},
        "population": "Subject-level readme files contain demographic questionnaire fields; the audit reports fields present without assigning a cohort diagnosis.",
        "open_issues": issues + ["Chest/wrist pickle sample rates and label class meanings could not be verified from per-sample timestamps; do not infer them from the pickle array shapes."],
    }


def _empatica_stream_from_binary(member: zipfile.ZipInfo, archive: zipfile.ZipFile, repeat_threshold: int) -> dict[str, Any]:
    return _empatica_stream(archive, member, repeat_threshold=repeat_threshold)


def _audit_mhealth(dataset: Mapping[str, Any], raw_root: Path) -> dict[str, Any]:
    archive_path = raw_root / dataset["local_path"] / "mhealth+dataset.zip"
    subjects: list[str] = []
    row_counts: dict[str, int] = {}
    labels: collections.Counter[str] = collections.Counter()
    malformed: dict[str, int] = {}
    minimums: list[float | None] = [None] * 24
    maximums: list[float | None] = [None] * 24
    with zipfile.ZipFile(archive_path) as archive:
        for member in sorted((i for i in archive.infolist() if i.filename.endswith(".log")), key=lambda item: item.filename):
            match = re.search(r"mHealth_subject(\d+)\.log$", member.filename, re.I)
            subject = match.group(1) if match else member.filename
            subjects.append(subject)
            rows = bad_rows = 0
            with archive.open(member) as raw:
                for line in raw:
                    fields = line.decode("utf-8", errors="replace").split()
                    if not fields:
                        continue
                    rows += 1
                    if len(fields) != 24:
                        bad_rows += 1
                        continue
                    for index, token in enumerate(fields):
                        try:
                            value = float(token)
                        except ValueError:
                            continue
                        minimums[index] = value if minimums[index] is None else min(minimums[index], value)
                        maximums[index] = value if maximums[index] is None else max(maximums[index], value)
                    labels[fields[-1]] += 1
            row_counts[subject] = rows
            malformed[subject] = bad_rows
    names = [
        "chest_acc_x", "chest_acc_y", "chest_acc_z", "chest_ecg_lead1", "chest_ecg_lead2",
        "ankle_acc_x", "ankle_acc_y", "ankle_acc_z", "ankle_gyro_x", "ankle_gyro_y", "ankle_gyro_z",
        "column_12_magnetometer_axis_unresolved_readme_column_number_conflict", "column_13_magnetometer_axis_unresolved_readme_column_number_conflict", "column_14_magnetometer_axis_unresolved_readme_column_number_conflict",
        "arm_acc_x", "arm_acc_y", "arm_acc_z", "arm_gyro_x", "arm_gyro_y", "arm_gyro_z",
        "arm_magnetometer_x", "arm_magnetometer_y", "arm_magnetometer_z", "activity_label",
    ]
    channels: dict[str, Any] = {}
    for index, name in enumerate(names):
        unit = (
            "activity code" if index == 23 else
            "m/s^2" if index in (0, 1, 2, 5, 6, 7, 14, 15, 16) else
            "deg/s" if index in (8, 9, 10, 17, 18, 19) else
            "unit not documented in README" if index in (11, 12, 13) else
            "local magnetic-field unit" if index in (20, 21, 22) else "mV"
        )
        channels[name] = {
            "unit": unit,
            "observed_minimum": minimums[index],
            "observed_maximum": maximums[index],
            "sample_rate_hz": 50.0,
            "rate_source": "archive-local README; log rows contain no timestamps, so rate is not independently verified",
        }
    return {
        "subjects": {"count": len(subjects), "identifiers": sorted(subjects, key=int)},
        "sessions_per_subject": {subject: 1 for subject in sorted(subjects, key=int)},
        "rows_per_subject": row_counts,
        "duration_seconds_per_recording_using_readme_50_hz": {subject: rows / 50 for subject, rows in row_counts.items()},
        "channels": channels,
        "labels": {"activity": {"observed_code_row_counts": dict(sorted(labels.items()))}, "HR": "not found", "SpO2": "not found", "respiration": "not found", "affect_stress": "not found", "sleep_stage": "not found", "glucose": "not found"},
        "timestamp_convention": "No timestamps are present in the tabular logs. The 50 Hz rate is stated in archive-local README and was not empirically verified from timestamps.",
        "population": "README describes ten volunteers of diverse profile; no diagnosis is stated in the checked README.",
        "anomalies": {"malformed_row_count_by_subject": malformed, "empty_recordings": [subject for subject, rows in row_counts.items() if rows == 0]},
        "open_issues": ["The README repeats Column 13 for two magnetometer axes although the 24-column file layout has distinct positions; labels were assigned by column position and the documentation discrepancy is flagged."],
    }


def _audit_bidmc(
    dataset: Mapping[str, Any], raw_root: Path, repeat_threshold: int, gap_ratio: float, structure_limit: int
) -> dict[str, Any]:
    archive_path = next((raw_root / dataset["local_path"]).glob("*.zip"))
    recordings: set[str] = set()
    streams: list[dict[str, Any]] = []
    channel_units: dict[str, str] = {}
    issues: list[str] = []
    archive_layout = _zip_inventory(archive_path, structure_limit)
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            if not member.filename.lower().endswith(".hea") or "/bidmc" not in member.filename.lower():
                continue
            try:
                with archive.open(member) as binary:
                    lines = io.TextIOWrapper(binary, encoding="utf-8", errors="replace").read().splitlines()
                if not lines:
                    issues.append(f"{member.filename}: empty WFDB header")
                    continue
                header_fields = lines[0].split()
                if len(header_fields) >= 4:
                    record_id = header_fields[0].removesuffix("n")
                    recordings.add(record_id)
                    for line in lines[1:]:
                        fields = line.split()
                        if len(fields) < 3:
                            continue
                        name = fields[-1]
                        unit_match = re.search(r"\[([^]]+)\]", line)
                        if unit_match:
                            channel_units[name] = unit_match.group(1)
            except Exception as exc:
                issues.append(f"{member.filename}: WFDB header read error: {type(exc).__name__}: {exc}")
        for member in archive.infolist():
            if not member.filename.lower().endswith(".csv"):
                continue
            match = re.search(r"bidmc_(\d+)_(Signals|Numerics|Breaths)\.csv$", member.filename, re.I)
            if not match:
                continue
            record, kind = match.group(1), match.group(2).lower()
            recordings.add(f"bidmc{record}")
            try:
                result = _stream_archive_csv(archive, member, repeat_threshold=repeat_threshold, gap_ratio=gap_ratio)
                streams.append({"path": member.filename, "record_id": record, "stream_kind": kind, "file_size": member.file_size, **result})
            except Exception as exc:
                issues.append(f"{member.filename}: CSV scan error (possible truncation/CRC issue): {type(exc).__name__}: {exc}")
    rates_by_channel: dict[str, list[float]] = collections.defaultdict(list)
    duration_by_kind: dict[str, float] = collections.defaultdict(float)
    for stream in streams:
        timestamps = stream.get("timestamps", {})
        rate = timestamps.get("modal_interval_rate_hz")
        if rate:
            for channel in stream.get("channels", {}):
                rates_by_channel[channel].append(rate)
        duration = timestamps.get("duration_seconds")
        if duration is not None:
            duration_by_kind[stream["stream_kind"]] += duration
    ids = sorted(recordings)
    return {
        "archive_inventory": {key: value for key, value in archive_layout.items() if key != "members"},
        "subjects": {"count": None, "identifiers": [], "recording_ids": ids, "record_count": len(ids), "reason": "README identifies 53 recordings, but separate unique person identifiers are not consistently exposed in the CSV inventory."},
        "sessions_per_subject": "not established; the available files are keyed by recording number and patient/session identity is not proven equivalent",
        "channels": {
            "units_from_WFDB_headers": channel_units,
            "empirical_rates_hz_by_CSV_column": {name: sorted(values) for name, values in sorted(rates_by_channel.items())},
        },
        "stream_measurements": streams,
        "recording_duration_seconds_sum_by_file_kind": dict(sorted(duration_by_kind.items())),
        "timestamp_convention": "CSV Time [s] is relative to recording start; cadence was measured from adjacent values. Timezone is not represented in relative seconds.",
        "labels": {"HR": "Numerics CSV", "SpO2": "Numerics CSV", "respiration": "RESP waveform/numeric and Breaths CSV annotations", "activity": "not found", "affect_stress": "not found", "sleep_stage": "not found", "glucose": "not found"},
        "population": "Archive README describes ICU stays at Beth Israel Deaconess Medical Centre. Fixed demographic fields are included per recording; they were not individually interpreted in this pass.",
        "open_issues": issues + ["WFDB binary waveform files were inventoried but not decoded; corresponding CSV signal files were streamed and timestamp-checked."],
    }


def _d1namo_modality(member_name: str) -> str:
    name = PurePosixPath(member_name).name.casefold()
    for token, modality in (
        ("_ecg.csv", "ECG"),
        ("_accel.csv", "ACC"),
        ("_breathing.csv", "respiration waveform"),
        ("_summary.csv", "derived physiological summary"),
        ("_bb.csv", "beat-to-beat interval events"),
        ("_rr.csv", "R-to-R interval events"),
        ("glucose.csv", "glucose"),
        ("food.csv", "food events"),
        ("insulin.csv", "insulin events"),
        ("annotations.csv", "annotations"),
    ):
        if name.endswith(token):
            return modality
    return "unclassified CSV"


def _audit_d1namo(
    dataset: Mapping[str, Any], raw_root: Path, repeat_threshold: int, gap_ratio: float, structure_limit: int
) -> dict[str, Any]:
    directory = raw_root / dataset["local_path"]
    archives = sorted(directory.glob("*.zip"))
    archive_reports: list[dict[str, Any]] = []
    streams: list[dict[str, Any]] = []
    subject_cohorts: dict[str, set[str]] = collections.defaultdict(set)
    session_sets: dict[str, set[str]] = collections.defaultdict(set)
    open_issues: list[str] = []
    glucose_type_counts: collections.Counter[str] = collections.Counter()
    for path in archives:
        archive_layout = _zip_inventory(path, structure_limit)
        cohort = "diabetes" if "diabetes_subset" in path.name else "healthy" if "healthy_subset" in path.name else "unclassified"
        with zipfile.ZipFile(path) as archive:
            csv_members = [member for member in archive.infolist() if member.filename.lower().endswith(".csv")]
            for member in csv_members:
                parts = PurePosixPath(member.filename).parts
                subject = next((part for part in parts if part.isdigit()), None)
                if subject and cohort != "unclassified":
                    subject_cohorts[cohort].add(subject)
                session = next((part for part in parts if re.fullmatch(r"\d{4}_\d{2}_\d{2}-\d{2}_\d{2}_\d{2}", part)), None)
                if subject and session and cohort != "unclassified":
                    session_sets[f"{cohort}:{subject}"].add(session)
                try:
                    result = _stream_archive_csv(archive, member, repeat_threshold=repeat_threshold, gap_ratio=gap_ratio)
                except Exception as exc:
                    open_issues.append(f"{member.filename}: CSV read/CRC error: {type(exc).__name__}: {exc}")
                    continue
                modality = _d1namo_modality(member.filename)
                if modality == "glucose":
                    for column, values in result.get("categorical_values", {}).items():
                        if column.casefold() == "type":
                            glucose_type_counts.update(values)
                streams.append(
                    {
                        "archive": path.name,
                        "cohort_path_label": cohort,
                        "member": member.filename,
                        "subject_id_with_cohort": f"{cohort}:{subject}" if subject else None,
                        "modality_classification_from_filename": modality,
                        "file_size_uncompressed": member.file_size,
                        **result,
                    }
                )
        archive_reports.append({key: value for key, value in archive_layout.items() if key != "members"})
    ids = sorted(f"{cohort}:{subject}" for cohort, values in subject_cohorts.items() for subject in values)
    channels = sorted(
        {
            header
            for stream in streams
            for header in stream.get("headers", [])
            if header.casefold() not in {"time", "date"}
        }
    )
    modality_durations: dict[str, float] = collections.defaultdict(float)
    rates: dict[str, list[float]] = collections.defaultdict(list)
    for stream in streams:
        time = stream.get("timestamps", {})
        if time.get("duration_seconds") is not None:
            modality_durations[stream["modality_classification_from_filename"]] += time["duration_seconds"]
        if time.get("modal_interval_rate_hz"):
            rates[stream["modality_classification_from_filename"]].append(time["modal_interval_rate_hz"])
    diabetes_glucose = [row for row in streams if row["modality_classification_from_filename"] == "glucose"]
    return {
        "archive_inventory": archive_reports,
        "subjects": {"count": len(ids), "identifiers": ids, "cohort_subject_counts": {name: len(values) for name, values in sorted(subject_cohorts.items())}},
        "sessions_per_subject": {key: len(value) for key, value in sorted(session_sets.items())},
        "csv_stream_count": len(streams),
        "channels_from_csv_headers": channels,
        "units": "Units are not stated in the inspected local CSV headers for ECG, acceleration, breathing, summary, and interval fields.",
        "empirical_modal_interval_rates_hz_by_file_class": {key: rates[key] for key in sorted(rates)},
        "duration_seconds_summed_by_file_class": dict(sorted(modality_durations.items())),
        "stream_measurements": streams,
        "labels": {"HR": "derived HR column in Summary CSV", "SpO2": "not found", "respiration": "Breathing waveform and derived BR fields present", "activity": "Activity and Posture fields in Summary CSV", "affect_stress": "not found", "sleep_stage": "not found", "glucose": {"files": len(diabetes_glucose), "row_type_counts": dict(sorted(glucose_type_counts.items())), "source_class": "CSV glucose.csv type field includes cgm and manual; device or manual measurement procedure is not documented", "units": "not stated in CSV header or checked documentation", "value_ranges": [stream.get("channels", {}).get("glucose", {}) for stream in diabetes_glucose], "cadence_and_gaps": [stream.get("timestamps", {}) for stream in diabetes_glucose]}},
        "timestamp_convention": "Sensor/ECG CSV Time column contains day-first local datetime strings with millisecond precision and no timezone offset. Rates are computed from adjacent parsed timestamps; timezone is unspecified. Glucose files split date and time columns and carry no timezone marker.",
        "population": "Archive paths distinguish healthy_subset and diabetes_subset cohorts; the local paths do not document the diabetes type or participant demographics in the inspected CSVs.",
        "open_issues": open_issues + ["Subject identifiers repeat across healthy and diabetes archive subsets; they are kept cohort-qualified and were not assumed to identify the same/different persons across subsets."],
    }


def _audit_cgmacros(
    dataset: Mapping[str, Any], raw_root: Path, repeat_threshold: int, gap_ratio: float, structure_limit: int
) -> dict[str, Any]:
    archive_path = next((raw_root / dataset["local_path"]).glob("*.zip"))
    layout = _zip_inventory(archive_path, structure_limit)
    streams: list[dict[str, Any]] = []
    participant_files: dict[str, list[str]] = collections.defaultdict(list)
    issues: list[str] = []
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            if not member.filename.lower().endswith(".csv"):
                continue
            match = re.search(r"(CGMacros-\d+)", member.filename)
            subject = match.group(1) if match else "unknown"
            participant_files[subject].append(member.filename)
            try:
                result = _stream_archive_csv(archive, member, repeat_threshold=repeat_threshold, gap_ratio=gap_ratio)
                streams.append({"member": member.filename, "subject_id": subject, "file_size_uncompressed": member.file_size, **result})
            except Exception as exc:
                issues.append(f"{member.filename}: CSV read/CRC error: {type(exc).__name__}: {exc}")
    channels = sorted({header for stream in streams for header in stream.get("headers", [])})
    duration_sum = sum(
        stream.get("timestamps", {}).get("duration_seconds") or 0.0 for stream in streams
    )
    rates = [
        stream["timestamps"]["modal_interval_rate_hz"]
        for stream in streams
        if stream.get("timestamps", {}).get("modal_interval_rate_hz")
    ]
    return {
        "archive_inventory": {key: value for key, value in layout.items() if key != "members"},
        "subjects": {"count": len(participant_files), "identifiers": sorted(participant_files)},
        "csv_files_by_subject": {key: sorted(value) for key, value in sorted(participant_files.items())},
        "sessions_per_subject": "CSV files are participant-level merged tables; session boundaries are not separately identified.",
        "channels_from_headers": channels,
        "units": "No units are present in the inspected CGMacros table header/documentation. `Libre GL`, `Dexcom GL`, and `HR` are the exact source column labels.",
        "timestamp_convention": "Timestamp values are timezone-naive date/time strings. Cadence is computed empirically from row timestamps.",
        "observed_modal_rates_hz": sorted(set(rates)),
        "sum_of_stream_durations_seconds": duration_sum,
        "stream_measurements": streams,
        "labels": {"HR": "HR column", "SpO2": "not found", "respiration": "not found", "activity": "Calories (Activity) and METs columns", "affect_stress": "not found", "sleep_stage": "not found", "glucose": {"columns": [name for name in channels if "gl" in name.casefold()], "source_class": "not stated; the table names Libre GL and Dexcom GL, but the local header does not document sensor modality", "units": "not stated", "cadence": sorted(set(rates)), "value_ranges": {stream["subject_id"]: {key: value for key, value in stream.get("channels", {}).items() if "gl" in key.casefold()} for stream in streams}}},
        "population": "No cohort-level population description or demographics table was present among inspected archive documentation; not determined from filenames or values.",
        "open_issues": issues + ([f"{subject} has {len(files)} CSV files; the files do not describe whether these are separate sessions or duplicate exports." for subject, files in sorted(participant_files.items()) if len(files) != 1]),
    }


def _scan_glucose_event_export(
    stream: BinaryIO, *, gap_ratio: float, glucose_name_candidates: tuple[str, ...]
) -> dict[str, Any]:
    text = io.TextIOWrapper(stream, encoding="utf-8-sig", errors="replace", newline="")
    reader = csv.reader(text)
    headers: list[str] = []
    timestamp = TimeStats()
    glucose = NumericStats(100)
    row_count = 0
    event_counts: collections.Counter[str] = collections.Counter()
    devices: collections.Counter[str] = collections.Counter()
    glucose_index = event_index = time_index = device_index = None
    for row in reader:
        if not headers:
            headers = [cell.strip() for cell in row]
            normalized = [cell.casefold() for cell in headers]
            glucose_index = next((i for i, name in enumerate(normalized) if any(candidate in name for candidate in glucose_name_candidates)), None)
            event_index = next((i for i, name in enumerate(normalized) if name in {"event type", "type"}), None)
            time_index = next((i for i, name in enumerate(normalized) if "timestamp" in name or name in {"date", "time"}), None)
            device_index = next((i for i, name in enumerate(normalized) if "device info" in name), None)
            continue
        if not row or not any(cell.strip() for cell in row):
            continue
        row_count += 1
        event = row[event_index].strip() if event_index is not None and event_index < len(row) else ""
        if event:
            event_counts[event] += 1
        if device_index is not None and device_index < len(row) and row[device_index].strip():
            devices[row[device_index].strip()] += 1
        if event_index is not None and event.casefold() not in {"egv", "cgm", "glucose"}:
            continue
        raw_value = row[glucose_index] if glucose_index is not None and glucose_index < len(row) else ""
        if raw_value.strip():
            glucose.add(raw_value)
            if time_index is not None and time_index < len(row):
                timestamp.add(row[time_index])
    return {
        "headers": headers,
        "data_rows_after_header": row_count,
        "event_type_counts": dict(sorted(event_counts.items())),
        "device_info_values": dict(sorted(devices.items())),
        "glucose": glucose.as_dict(),
        "timestamps": timestamp.as_dict(gap_ratio),
    }


def _audit_physiocgm(
    dataset: Mapping[str, Any], raw_root: Path, repeat_threshold: int, gap_ratio: float, structure_limit: int
) -> dict[str, Any]:
    directory = raw_root / dataset["local_path"]
    archive_paths = sorted(directory.glob("*_raw*.zip"))
    archive_reports: list[dict[str, Any]] = []
    streams: list[dict[str, Any]] = []
    patient_metadata: dict[str, Any] = {}
    glucose_reports: list[dict[str, Any]] = []
    issues: list[str] = []
    sync_by_session: dict[str, list[tuple[str, float]]] = collections.defaultdict(list)
    modality_durations: dict[str, float] = collections.defaultdict(float)
    for path in archive_paths:
        layout = _zip_inventory(path, structure_limit)
        archive_report: dict[str, Any] = {
            key: value for key, value in layout.items() if key != "members"
        }
        session_dirs: set[str] = set()
        archive_streams: list[dict[str, Any]] = []
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                parts = PurePosixPath(member.filename).parts
                if len(parts) >= 3 and parts[0] == "e4" and not member.is_dir():
                    session_dirs.add(parts[1])
                if member.filename == "cgm.csv":
                    try:
                        with archive.open(member) as raw:
                            glucose = _scan_glucose_event_export(
                                raw, gap_ratio=gap_ratio, glucose_name_candidates=("glucose value",)
                            )
                        glucose_reports.append({"archive": path.name, **glucose})
                        archive_report["cgm_export"] = glucose
                        patient_metadata[path.name] = {
                            "event_types": glucose["event_type_counts"],
                            "device_info_values": glucose["device_info_values"],
                        }
                    except Exception as exc:
                        issues.append(f"{path.name}/cgm.csv: read/CRC error: {type(exc).__name__}: {exc}")
                    continue
                if not member.filename.lower().endswith(".csv") or not member.filename.startswith("e4/"):
                    continue
                channel = PurePosixPath(member.filename).name.removesuffix(".csv")
                session = parts[1] if len(parts) > 1 else "unknown"
                try:
                    if channel in {"BVP", "ACC", "EDA", "HR", "TEMP"}:
                        measurement = _empatica_stream(archive, member, repeat_threshold=repeat_threshold)
                    else:
                        with archive.open(member) as binary:
                            if channel == "IBI":
                                measurement = _scan_ibi_member(binary, repeat_threshold=repeat_threshold, gap_ratio=gap_ratio)
                            else:
                                measurement = scan_csv_stream(binary, repeat_threshold=repeat_threshold, gap_ratio=gap_ratio)
                    entry = {
                        "archive": path.name,
                        "session_directory": session,
                        "member": member.filename,
                        "channel": channel,
                        "file_size_uncompressed": member.file_size,
                        **measurement,
                    }
                    archive_streams.append(entry)
                    streams.append(entry)
                    start = measurement.get("declared_start_epoch_seconds")
                    if start is not None:
                        sync_by_session[f"{path.name}:{session}"].append((channel, start))
                    modality = _physiocgm_modality(channel)
                    duration = measurement.get("duration_seconds_from_declared_rate")
                    if modality and duration is not None:
                        modality_durations[modality] += duration
                except Exception as exc:
                    issues.append(f"{path.name}/{member.filename}: read/CRC error: {type(exc).__name__}: {exc}")
        archive_report["e4_session_directory_count"] = len(session_dirs)
        archive_report["e4_session_directories"] = sorted(session_dirs)
        archive_report["e4_csv_stream_count"] = len(archive_streams)
        archive_report["e4_streams"] = archive_streams
        archive_reports.append(archive_report)
    alignment = []
    for session, values in sorted(sync_by_session.items()):
        timestamps = [stamp for _, stamp in values]
        alignment.append(
            {
                "session": session,
                "stream_start_count": len(values),
                "streams": [{"channel": channel, "start_epoch_seconds": stamp} for channel, stamp in values],
                "start_spread_seconds": max(timestamps) - min(timestamps) if timestamps else None,
            }
        )
    all_cgm_values = [item["glucose"] for item in glucose_reports]
    return {
        "raw_archives": [path.name for path in archive_paths],
        "raw_archive_count": len(archive_paths),
        "archive_subaudits": archive_reports,
        "subjects": {"count": len(archive_paths), "identifiers": [item["archive"] for item in archive_reports], "identity_basis": "10 distinct raw archives named c1s01..c2s05; cgm Patient Info rows provide participant labels"},
        "sessions_per_archive": {item["archive"]: item["e4_session_directory_count"] for item in archive_reports},
        "channels": {"E4 channels": sorted({_physiocgm_modality(row["channel"]) for row in streams if _physiocgm_modality(row["channel"])}), "documented_units": {"ACC": "1/64 g", "EDA": "microsiemens", "TEMP": "degrees Celsius", "IBI": "seconds", "BVP": "not stated", "HR": "unit not stated in info.txt"}},
        "empatica_streams": streams,
        "synchronization_evidence": {"method": "Per-file Unix start timestamps and UTC note in each archive-local info.txt; compare channel start offsets within the same E4 session. No per-sample timestamp columns.", "per_session_start_alignment": alignment},
        "duration_seconds_summed_by_modality_from_declared_E4_rate": dict(sorted(modality_durations.items())),
        "glucose": {"measurement_source": "cgm.csv metadata identifies Dexcom G5/G6 app exports; event rows include EGV (estimated glucose value) records", "unit_from_header": "mg/dL", "per_archive": glucose_reports, "overall_observed_ranges": {"minimum": min((item["minimum"] for item in all_cgm_values if item["minimum"] is not None), default=None), "maximum": max((item["maximum"] for item in all_cgm_values if item["maximum"] is not None), default=None)}, "cadence": "measured from timestamp intervals per archive; see per_archive", "gaps": "intervals exceeding configured 1.5 x modal-interval threshold are counted per archive"},
        "timestamp_convention": "E4 starts are Unix seconds documented UTC, with sample-rate rows rather than per-sample timestamps. CGM export Timestamp is timezone-naive ISO-like local datetime; timezone is not identified in the file.",
        "population": "No cohort-level diagnosis was inferred from CGM presence. PatientInfo demographics were not parsed beyond device/event metadata.",
        "open_issues": issues + ["E4 rates come from in-file rate rows, not independently measured sample timestamps; durations use those declared rates.", "XLSX and shortcut members are inventoried but not interpreted; undocumented columns remain unresolved."],
    }


def _physiocgm_modality(channel: str) -> str | None:
    return {"ACC": "accelerometry", "BVP": "PPG/BVP", "EDA": "EDA", "HR": "derived HR", "TEMP": "temperature", "IBI": "IBI"}.get(channel)


def _scan_ibi_member(
    stream: BinaryIO, *, repeat_threshold: int, gap_ratio: float
) -> dict[str, Any]:
    text = io.TextIOWrapper(stream, encoding="utf-8-sig", errors="replace", newline="")
    reader = csv.reader(text)
    time = TimeStats()
    values = NumericStats(repeat_threshold)
    rows = malformed = 0
    for row in reader:
        if not row or not row[0].strip():
            continue
        try:
            float(row[0])
        except ValueError:
            continue
        rows += 1
        time.add(row[0])
        values.add(row[1] if len(row) > 1 else "")
        malformed += len(row) != 2
    return {"rows": rows, "malformed_rows": malformed, "empty": rows == 0, "timestamps": time.as_dict(gap_ratio), "channels": {"IBI_seconds": values.as_dict()}, "rate_empirical_from_timestamp_intervals": False, "interpretation": "irregular inter-beat interval event series; no fixed sample rate"}


def _audit_big_ideas(
    dataset: Mapping[str, Any], raw_root: Path, repeat_threshold: int, gap_ratio: float
) -> dict[str, Any]:
    directory = raw_root / dataset["local_path"]
    csv_paths = sorted(directory.rglob("*.csv"))
    streams: list[dict[str, Any]] = []
    subjects: set[str] = set()
    modalities: dict[str, list[float]] = collections.defaultdict(list)
    duration_by_modality: dict[str, float] = collections.defaultdict(float)
    glucose_reports: list[dict[str, Any]] = []
    demographic_report: dict[str, Any] = {}
    issues: list[str] = []
    for path in csv_paths:
        rel = path.relative_to(directory).as_posix()
        participant = PurePosixPath(rel).parts[0] if len(PurePosixPath(rel).parts) > 1 else "unknown"
        if participant.isdigit():
            subjects.add(participant)
        try:
            with path.open("rb") as raw:
                result = scan_csv_stream(raw, repeat_threshold=repeat_threshold, gap_ratio=gap_ratio)
            modality = _big_ideas_modality(path.name)
            if modality == "glucose export":
                with path.open("rb") as raw:
                    glucose = _scan_glucose_event_export(raw, gap_ratio=gap_ratio, glucose_name_candidates=("glucose value",))
                glucose_reports.append({"file": rel, **glucose})
            if path.name.casefold() == "demographics.csv":
                demographic_report = {
                    "rows": result["rows"],
                    "headers": result["headers"],
                    "gender_counts": result.get("categorical_values", {}).get("Gender", {}),
                    "field_ranges": result.get("channels", {}),
                }
            rate = result.get("timestamps", {}).get("modal_interval_rate_hz")
            duration = result.get("timestamps", {}).get("duration_seconds")
            if rate:
                modalities[modality].append(rate)
            if duration is not None:
                duration_by_modality[modality] += duration
            streams.append({"path": rel, "subject_directory": participant, "modality_classification_from_filename": modality, **result})
        except Exception as exc:
            issues.append(f"{rel}: CSV scan error: {type(exc).__name__}: {exc}")
    channels = sorted({name for row in streams for name in row.get("headers", [])})
    glucose_ranges = [item["glucose"] for item in glucose_reports]
    all_ranges = [item for item in glucose_ranges if item["minimum"] is not None]
    return {
        "subjects": {"count": len(subjects), "identifiers": sorted(subjects, key=lambda value: int(value))},
        "sessions_per_subject": "16 participant folders are present; each signal is a combined timestamped CSV, and separate session boundaries are not documented.",
        "channels_from_headers": channels,
        "wearable_signal_files": {"BVP": "BVP.csv per participant; timestamp rate measured from rows", "ACC": "ACC.csv with acc_x, acc_y, acc_z; timestamp rate measured from rows", "EDA": "EDA.csv; timestamp rate measured from rows", "HR": "HR.csv (derived heart-rate series, timestamp precision observed in file)", "IBI": "IBI.csv (event intervals)", "TEMP": "TEMP.csv"},
        "stream_measurements": streams,
        "empirical_modal_rates_hz_by_modality": {key: sorted(set(values)) for key, values in sorted(modalities.items())},
        "sum_of_recording_durations_seconds_by_modality": dict(sorted(duration_by_modality.items())),
        "glucose": {"measurement_source": "Dexcom export records are identified by file names and local CSV event/device fields; EGV events are selected for the measured value range", "unit_from_header": "mg/dL", "per_file": glucose_reports, "overall_value_range": {"minimum": min((item["minimum"] for item in all_ranges), default=None), "maximum": max((item["maximum"] for item in all_ranges), default=None)}, "cadence_and_gaps": "measured per exported file from timestamped EGV rows; see per_file"},
        "labels": {"HR": "HR.csv", "SpO2": "not found", "respiration": "not found", "activity": "accelerometry present; no activity class track observed", "affect_stress": "not found", "sleep_stage": "not found", "glucose": "Dexcom EGV event records present"},
        "timestamp_convention": "Sensor CSV timestamps are timezone-naive datetime strings; timezone/UTC offset is not recorded. Rates are measured from timestamp deltas, not taken from README.",
        "population": {"description": "No cohort diagnosis was inferred from the dataset title or glucose values.", "demographics_file": demographic_report},
        "open_issues": issues + ["Units for BVP, ACC, EDA, HR, IBI, and temperature are not stated in the local CSV headers or bundled documentation inspected.", "The demographics file contains gender and HbA1c fields but does not itself state a clinical population label or join key to folder identifiers."],
    }


def _big_ideas_modality(filename: str) -> str:
    stem = Path(filename).stem.casefold()
    if stem.startswith("dexcom"):
        return "glucose export"
    for token, modality in (("bvp", "BVP"), ("acc", "ACC"), ("eda", "EDA"), ("hr", "HR"), ("ibi", "IBI"), ("temp", "temperature"), ("food_log", "food events")):
        if stem.startswith(token):
            return modality
    return "demographics_or_other"


def _audit_hupa(dataset: Mapping[str, Any], raw_root: Path) -> dict[str, Any]:
    path = raw_root / dataset["local_path"] / "README_DOWNLOAD.txt"
    content = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    return {
        "audit_status": "payload_unavailable",
        "subjects": {"count": None, "identifiers": [], "reason": "No dataset payload files are present; the local directory contains only download instructions."},
        "sessions_per_subject": "not measurable",
        "channels": {},
        "sampling_rates": "not measurable",
        "durations": "not measurable",
        "labels": {key: "not measurable; payload unavailable" for key in ("HR", "SpO2", "respiration", "activity", "affect_stress", "sleep_stage", "glucose")},
        "population": "not measurable; payload unavailable",
        "local_download_note": content,
        "open_issues": ["The registry marks HUPA-UCM available, but raw_root contains only README_DOWNLOAD.txt and no dataset archive or signal/label data. No waveform, subject, channel, rate, duration, or label measurements are possible."],
    }


def _subject_count(audit: Mapping[str, Any]) -> int | None:
    subjects = audit.get("subjects", {})
    return subjects.get("count") if isinstance(subjects, Mapping) else None


def _recording_hours(audit: Mapping[str, Any]) -> dict[str, float | None]:
    dataset_id = audit["dataset_id"]
    output: dict[str, float | None] = {}
    if dataset_id == "ppg_dalia":
        for modality, records in audit.get("recording_measurements", {}).items():
            output[modality] = sum(row.get("duration_seconds_from_sample_count_and_stored_rate") or 0 for row in records) / 3600
    elif dataset_id == "wesad":
        grouped: dict[str, float] = {}
        for row in audit.get("empatica_streams", []):
            channel = row["channel"]
            if channel in {"IBI", "tags"}:
                continue
            name = {"BVP": "BVP", "ACC": "ACC", "EDA": "EDA", "HR": "HR", "TEMP": "temperature"}.get(channel, channel)
            grouped[name] = grouped.get(name, 0) + (row.get("duration_seconds_from_declared_rate") or 0)
        output = {key: value / 3600 for key, value in grouped.items()}
    elif dataset_id == "mhealth":
        hours = sum(audit.get("duration_seconds_per_recording_using_readme_50_hz", {}).values()) / 3600
        output = {"ACC": hours, "ECG": hours, "activity": hours}
    elif dataset_id == "bidmc":
        totals = audit.get("recording_duration_seconds_sum_by_file_kind", {})
        seconds = totals.get("signals", 0)
        output = {"ECG": seconds / 3600, "PPG": seconds / 3600, "respiration": seconds / 3600, "derived_numerics": totals.get("numerics", 0) / 3600}
    elif dataset_id == "d1namo":
        totals = audit.get("duration_seconds_summed_by_file_class", {})
        output = {key: value / 3600 for key, value in totals.items()}
    elif dataset_id == "cgmacros":
        rows = audit.get("stream_measurements", [])
        by_subject: dict[str, float] = {}
        for row in rows:
            stamp = row.get("timestamps", {})
            duration = stamp.get("duration_seconds")
            if duration is not None:
                by_subject[row["subject_id"]] = max(by_subject.get(row["subject_id"], 0), duration)
        output = {"timestamped_merged_table": sum(by_subject.values()) / 3600}
    elif dataset_id == "physiocgm":
        output = {key: value / 3600 for key, value in audit.get("duration_seconds_summed_by_modality_from_declared_E4_rate", {}).items()}
    elif dataset_id == "big_ideas_v1_1_3":
        output = {key: value / 3600 for key, value in audit.get("sum_of_recording_durations_seconds_by_modality", {}).items()}
    return output


def _channels_for_dictionary(dataset_id: str, audit: Mapping[str, Any]) -> list[dict[str, Any]]:
    channels: list[dict[str, Any]] = []
    direct = audit.get("channels")
    if dataset_id == "ppg_dalia" and isinstance(direct, Mapping):
        for name, details in direct.items():
            channels.append({"dataset_id": dataset_id, "channel": name, **details})
    elif dataset_id == "mhealth" and isinstance(direct, Mapping):
        for name, details in direct.items():
            channels.append({"dataset_id": dataset_id, "channel": name, **details})
    elif dataset_id == "bidmc" and isinstance(direct, Mapping):
        units = direct.get("units_from_WFDB_headers", {})
        for name, unit in sorted(units.items()):
            channels.append({"dataset_id": dataset_id, "channel": name, "unit": unit, "evidence": "WFDB .hea header"})
    for row in audit.get("empatica_streams", []):
        channel = row.get("channel")
        if channel and channel not in {"IBI", "tags"}:
            channels.append({"dataset_id": dataset_id, "channel": channel, "unit": None, "rate_hz": row.get("declared_sample_rates_hz", [None])[0] if row.get("declared_sample_rates_hz") else None, "evidence": "E4 CSV columns / info.txt; per-sample units noted in dataset report"})
    for row in audit.get("stream_measurements", []):
        for name in row.get("headers", []):
            if name.casefold() in {"time", "date", "timestamp", "datetime"}:
                continue
            channels.append({"dataset_id": dataset_id, "channel": name, "unit": None, "evidence": "raw file header; unit not documented unless stated in dataset report"})
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for item in channels:
        unique[(item["dataset_id"], item["channel"])] = item
    return [unique[key] for key in sorted(unique)]


def _role_decision(dataset_id: str, audit: Mapping[str, Any]) -> dict[str, Any]:
    roles: list[str]
    justification: str
    status = audit.get("audit_status", "measured")
    if dataset_id == "ppg_dalia":
        roles = ["pretraining", "physiological supervision"]
        justification = "15 subject identifiers, PPG/ECG/ACC/EDA/temperature signal arrays, activity labels, and reference HR fields were measured in the local MATLAB records."
    elif dataset_id == "wesad":
        roles = ["pretraining"]
        justification = "Wrist E4 streams and decoded chest/wrist signal arrays are present. Numeric pickle labels are present, but local class semantics are unresolved, so supervised affect/stress use is not confirmed."
    elif dataset_id == "mhealth":
        roles = ["pretraining", "physiological supervision"]
        justification = "10 subject logs contain chest ECG and multi-location inertial channels with activity codes; the channel and activity mapping is documented locally with one column-number discrepancy."
    elif dataset_id == "bidmc":
        roles = ["physiological supervision"]
        justification = "The 53 recording bundles contain timestamped ECG/PPG/respiration CSVs, HR/SpO2 numerics, and breath annotations."
    elif dataset_id == "d1namo":
        roles = ["glucose-linked"]
        justification = "Diabetes-subset glucose.csv exports contain timestamped glucose rows with `cgm` and `manual` type values alongside ECG and wearable sensor recordings."
    elif dataset_id == "cgmacros":
        roles = ["glucose-linked"]
        justification = "Participant CSVs include timestamped `Libre GL` and `Dexcom GL` fields plus HR, activity summary, and meal columns; device modality/units remain unresolved."
    elif dataset_id == "physiocgm":
        roles = ["glucose-linked"]
        justification = "All ten RAW archives contain Dexcom CGM exports and timestamp-anchored E4 BVP/ACC/EDA/HR/IBI/TEMP session streams."
    elif dataset_id == "big_ideas_v1_1_3":
        roles = ["glucose-linked"]
        justification = "16 participant folders contain Dexcom glucose export files and timestamped BVP/ACC/EDA/HR/IBI/TEMP series."
    else:
        roles = []
        justification = "The directory contains only README_DOWNLOAD.txt; no HUPA-UCM dataset payload was present to confirm a role."
        status = "unconfirmed_payload_missing"
    return {"dataset_id": dataset_id, "roles": roles, "decision_status": status, "justification": justification}


def _audit_one(
    dataset: Mapping[str, Any], raw_root: Path, manifest_files: list[Mapping[str, Any]], config: Mapping[str, Any]
) -> dict[str, Any]:
    repeat_threshold = int(config["flatline_candidate_min_repeated_samples"])
    gap_ratio = float(config["gap_interval_ratio"])
    structure_limit = int(config["archive_member_limit_for_structure"])
    dataset_id = dataset["id"]
    inventory = _inventory_for(dataset, manifest_files)
    if dataset_id == "ppg_dalia":
        details = _audit_ppg_dalia(dataset, raw_root, repeat_threshold)
    elif dataset_id == "wesad":
        archive = next((raw_root / dataset["local_path"]).glob("*.zip"))
        details = _audit_wesad(dataset, raw_root, repeat_threshold, gap_ratio, structure_limit)
    elif dataset_id == "mhealth":
        details = _audit_mhealth(dataset, raw_root)
    elif dataset_id == "bidmc":
        details = _audit_bidmc(dataset, raw_root, repeat_threshold, gap_ratio, structure_limit)
    elif dataset_id == "d1namo":
        details = _audit_d1namo(dataset, raw_root, repeat_threshold, gap_ratio, structure_limit)
    elif dataset_id == "cgmacros":
        details = _audit_cgmacros(dataset, raw_root, repeat_threshold, gap_ratio, structure_limit)
    elif dataset_id == "physiocgm":
        details = _audit_physiocgm(dataset, raw_root, repeat_threshold, gap_ratio, structure_limit)
    elif dataset_id == "hupa_ucm":
        details = _audit_hupa(dataset, raw_root)
    elif dataset_id == "big_ideas_v1_1_3":
        details = _audit_big_ideas(dataset, raw_root, repeat_threshold, gap_ratio)
    else:
        raise ValueError(f"A2 audit is restricted to the nine available dataset IDs: {dataset_id}")
    audit = {
        "schema_version": 1,
        "dataset_id": dataset_id,
        "display_name": dataset["display_name"],
        "registry_version": dataset["version"],
        "local_path_relative_to_raw_root": dataset["local_path"],
        "population": details.get("population", "not determined"),
        "file_inventory": inventory,
        "thresholds": {
            "gap_interval_ratio": gap_ratio,
            "flatline_candidate_min_repeated_samples": repeat_threshold,
            "notes": "These are audit screening thresholds, not signal-quality decisions. No samples were removed or changed.",
        },
        **details,
    }
    audit["unique_recording_hours_by_stream_or_modality"] = _recording_hours(audit)
    audit["role_decision"] = _role_decision(dataset_id, audit)
    return audit


def _dataset_markdown(audit: Mapping[str, Any]) -> str:
    inventory = audit["file_inventory"]
    lines = [
        f"# {audit['display_name']} raw audit",
        "",
        f"- Registry ID: `{audit['dataset_id']}`",
        f"- Local path: `data/raw/{audit['local_path_relative_to_raw_root']}`",
        f"- Audit status: `{audit.get('audit_status', 'measured')}`",
        f"- Local raw files: {inventory['raw_file_count']} ({inventory['raw_bytes']} bytes)",
        f"- Formats: `{json.dumps(inventory['formats'], sort_keys=True)}`",
        f"- Subjects: `{json.dumps(audit.get('subjects', {}), ensure_ascii=False, sort_keys=True)}`",
        f"- Sessions: `{json.dumps(audit.get('sessions_per_subject', 'not determined'), ensure_ascii=False, sort_keys=True)}`",
        f"- Unique recording hours: `{json.dumps(audit.get('unique_recording_hours_by_stream_or_modality', {}), sort_keys=True)}`",
        "",
        "## Channels, units, rates, and labels",
        "",
        f"```json\n{json.dumps(audit.get('channels', audit.get('channels_from_headers', audit.get('channels_observed', {}))), ensure_ascii=False, indent=2, sort_keys=True)}\n```",
        "",
        f"- Timestamp convention: {audit.get('timestamp_convention', 'not determined')}",
        f"- Labels: `{json.dumps(audit.get('labels', {}), ensure_ascii=False, sort_keys=True)}`",
        f"- Population: `{json.dumps(audit.get('population', 'not determined'), ensure_ascii=False, sort_keys=True)}`",
        "",
        "## Open issues",
        "",
    ]
    issues = audit.get("open_issues", [])
    lines.extend([f"- {issue}" for issue in issues] if issues else ["- None recorded."])
    if "stream_measurements" in audit:
        lines.extend(["", "## Per-stream measurements", "", f"Stream measurement records: {len(audit['stream_measurements'])} (full detail is in this dataset's JSON report)."])
    if "archive_subaudits" in audit:
        lines.extend(["", "## Ten RAW archive sub-audit", "", "| Archive | Members | Uncompressed bytes | E4 sessions | CSV streams |", "|---|---:|---:|---:|---:|"])
        for row in audit["archive_subaudits"]:
            lines.append(f"| `{row['archive']}` | {row['member_count_including_directories']} | {row['uncompressed_bytes']} | {row.get('e4_session_directory_count', 0)} | {row.get('e4_csv_stream_count', 0)} |")
    lines.append("")
    return "\n".join(lines)


def _derive_outputs(audits: list[dict[str, Any]], manifest: Mapping[str, Any]) -> dict[str, Any]:
    summary_rows: list[dict[str, Any]] = []
    channels: list[dict[str, Any]] = []
    anomaly_rows: list[dict[str, Any]] = []
    role_rows: list[dict[str, Any]] = []
    sleep_files: list[str] = []
    for audit in audits:
        dataset_id = audit["dataset_id"]
        summary_rows.append(
            {
                "dataset_id": dataset_id,
                "dataset": audit["display_name"],
                "subject_count": _subject_count(audit),
                "subject_identifiers": audit.get("subjects", {}).get("identifiers", []),
                "unique_recording_hours_by_stream_or_modality": audit.get("unique_recording_hours_by_stream_or_modality", {}),
                "raw_vs_derived": _raw_vs_derived(dataset_id),
                "rates_hz": _rates_for_summary(audit),
                "labels": audit.get("labels", {}),
                "glucose": audit.get("glucose", "not found or not audited"),
                "population": audit.get("population", "not determined"),
                "audit_status": audit.get("audit_status", "measured"),
            }
        )
        channels.extend(_channels_for_dictionary(dataset_id, audit))
        role_rows.append(audit["role_decision"])
        anomaly_rows.extend(_collect_anomalies(audit))
        if "sleep_stage" in audit.get("labels", {}) and audit["labels"]["sleep_stage"] not in {"not found", "not found in inspected data", "not measurable; payload unavailable"}:
            sleep_files.extend(audit.get("sleep_evidence_files", []))
    # VitalDB is metadata-only and outside the nine physiological audits. Its raw files are counted, but no waveform is opened.
    vital = next((row for row in _REGISTRY["datasets"] if row["id"] == "vitaldb"), None)
    if vital:
        inv = _inventory_for(vital, manifest["files"])
        summary_rows.append({
            "dataset_id": "vitaldb", "dataset": "VitalDB (metadata only)", "subject_count": None,
            "subject_identifiers": [], "unique_recording_hours_by_stream_or_modality": {},
            "raw_vs_derived": "Metadata CSVs only; waveform payload not processed.", "rates_hz": "not measured",
            "labels": "not audited; VitalDB metadata-only policy", "glucose": "not audited",
            "population": "not audited", "audit_status": f"metadata_only; {inv['raw_file_count']} files inventoried",
        })
    return {
        "summary_rows": summary_rows,
        "channel_dictionary": {"schema_version": 1, "channels": channels},
        "anomalies": anomaly_rows,
        "role_decisions": role_rows,
        "sleep_evidence_files": sorted(set(sleep_files)),
    }


def _raw_vs_derived(dataset_id: str) -> str:
    return {
        "ppg_dalia": "Raw PPG, ECG, ACC, EDA, temperature arrays; HR reference track.",
        "wesad": "Raw chest/wrist sensor arrays in pickle plus E4 wrist CSV streams; HR and inter-beat summaries also present.",
        "mhealth": "Raw ECG and inertial channels with activity labels.",
        "bidmc": "Raw timestamped ECG/PPG/respiration waveforms plus derived HR/PULSE/RESP/SpO2 numerics.",
        "d1namo": "Raw ECG, acceleration, breathing streams plus derived sensor summary; glucose CSV/photos and food/insulin events.",
        "cgmacros": "Minute-timestamped merged glucose, HR, activity summary, and meal table; no raw PPG/ECG/IMU files identified.",
        "physiocgm": "Raw E4 BVP/ACC/EDA/TEMP and derived HR/IBI plus CGM exports.",
        "hupa_ucm": "No dataset payload present; only download instructions.",
        "big_ideas_v1_1_3": "Timestamped BVP and tri-axis ACC series plus EDA/TEMP; HR/IBI derived series and Dexcom export.",
    }.get(dataset_id, "not determined")


def _rates_for_summary(audit: Mapping[str, Any]) -> Any:
    for key in (
        "empirical_modal_rates_hz_by_modality",
        "empirical_modal_interval_rates_hz_by_file_class",
        "observed_modal_rates_hz",
    ):
        if key in audit:
            return audit[key]
    return audit.get("channels", {}).get("PPG", {}).get("observed_rates_hz", "not timestamp-verifiable")


def _collect_anomalies(audit: Mapping[str, Any]) -> list[dict[str, Any]]:
    dataset_id = audit["dataset_id"]
    output: list[dict[str, Any]] = []
    for file_entry in audit.get("file_inventory", {}).get("files", []):
        if file_entry["size"] == 0:
            output.append({"dataset_id": dataset_id, "path": file_entry["path"], "type": "empty raw file", "observed": "0 bytes per raw manifest"})
    if audit.get("audit_status") == "payload_unavailable":
        output.extend({"dataset_id": dataset_id, "type": "payload unavailable", "observed": item} for item in audit.get("open_issues", []))
    for stream in audit.get("stream_measurements", audit.get("empatica_streams", [])):
        stats = stream.get("timestamps", {})
        issues = []
        if stream.get("empty"):
            issues.append("empty stream")
        if stream.get("malformed_rows", 0):
            issues.append(f"{stream['malformed_rows']} malformed rows")
        if stats.get("timestamp_parse_failures", 0):
            issues.append(f"{stats['timestamp_parse_failures']} timestamp parse failures")
        if stats.get("duplicate_timestamps", 0):
            issues.append(f"{stats['duplicate_timestamps']} duplicate timestamps")
        if stats.get("backwards_timestamps", 0):
            issues.append(f"{stats['backwards_timestamps']} backwards timestamps")
        if stats.get("intervals_over_configured_gap_ratio", 0):
            issues.append(f"{stats['intervals_over_configured_gap_ratio']} intervals exceed the screening threshold")
        channel_stats = stream.get("channels", {})
        flatline_count = sum(item.get("flatline_candidate_runs", 0) for item in channel_stats.values() if isinstance(item, Mapping))
        if flatline_count:
            issues.append(f"{flatline_count} flatline candidate runs of at least 100 consecutive identical samples")
        if issues:
            output.append({"dataset_id": dataset_id, "path": stream.get("path", stream.get("member")), "type": "stream anomaly screen", "observed": issues})
    output.extend({"dataset_id": dataset_id, "type": "open issue", "observed": issue} for issue in audit.get("open_issues", []))
    return output


_REGISTRY: dict[str, Any] = {}


def _write_json(path: Path, value: Any) -> None:
    assert_not_under_raw(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write("\n")


def _stable_json_hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _reusable_audits(
    audit_dir: Path,
    dataset_ids: list[str],
    input_paths: Mapping[str, Path],
    config: Mapping[str, Any],
) -> list[dict[str, Any]] | None:
    """Reuse reports only when their recorded inputs and configuration still match."""
    expected_hashes = {name: _file_sha256(path) for name, path in input_paths.items()}
    expected_config_hash = _stable_json_hash(config)
    audits: list[dict[str, Any]] = []
    for dataset_id in dataset_ids:
        report = audit_dir / f"{dataset_id}.json"
        provenance = Path(f"{report}.provenance.json")
        try:
            with report.open("r", encoding="utf-8") as stream:
                audit = json.load(stream)
            with provenance.open("r", encoding="utf-8") as stream:
                stamp = json.load(stream)
        except (OSError, json.JSONDecodeError):
            return None
        if audit.get("dataset_id") != dataset_id:
            return None
        if stamp.get("input_hashes") != expected_hashes or stamp.get("config_hash") != expected_config_hash:
            return None
        audits.append(audit)
    return audits


def _summary_markdown(derived: Mapping[str, Any]) -> str:
    columns = ("dataset", "subject_count", "unique_recording_hours_by_stream_or_modality", "raw_vs_derived", "rates_hz", "labels", "glucose", "population")
    lines = ["# A2 raw-data audit summary", "", "Rates are empirical only where timestamp deltas were available. Declared rates and unverified rates are identified in the detailed reports.", "", "| Dataset | Subjects | Unique recording hours by modality | Raw vs derived | Rates (Hz) | Labels | Glucose | Population |", "|---|---:|---|---|---|---|---|---|"]
    for row in derived["summary_rows"]:
        cells = []
        for column in columns:
            value = row.get(column, "not determined")
            rendered = json.dumps(value, ensure_ascii=False, sort_keys=True) if not isinstance(value, str) else value
            cells.append(rendered.replace("|", "\\|").replace("\n", " "))
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "## Sleep-stage label finding", "", "No confirmed usable sleep-stage labels were identified in the inspected available datasets. WESAD contains numeric pickle labels, but the inspected local documentation does not establish class meanings; therefore those labels cannot be identified as sleep-stage labels. HUPA-UCM has no local payload to inspect. Other dataset reports state sleep-stage labels were not observed in the inspected structures.", ""])
    return "\n".join(lines)


def _table_markdown(title: str, header: list[str], rows: list[Mapping[str, Any]], keys: list[str], preamble: str = "") -> str:
    lines = [f"# {title}", ""]
    if preamble:
        lines.extend([preamble, ""])
    lines.extend(["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"])
    for row in rows:
        values = [row.get(key, "") for key in keys]
        cells = [json.dumps(value, ensure_ascii=False, sort_keys=True) if not isinstance(value, str) else value for value in values]
        lines.append("| " + " | ".join(value.replace("|", "\\|").replace("\n", " ") for value in cells) + " |")
    return "\n".join(lines) + "\n"


def _anomalies_markdown(items: list[Mapping[str, Any]]) -> str:
    if not items:
        return "# A2 anomalies and open issues\n\nNo anomaly entries were recorded.\n"
    return _table_markdown("A2 anomalies and open issues", ["Dataset", "Type", "Path", "Observation"], items, ["dataset_id", "type", "path", "observed"], f"Recorded entries: {len(items)}")


def _roles_markdown(rows: list[Mapping[str, Any]]) -> str:
    return _table_markdown("A2 confirmed role table", ["Dataset ID", "Confirmed role(s)", "Status", "Justification"], rows, ["dataset_id", "roles", "decision_status", "justification"], "Roles are audit conclusions, not a change to phase order or architecture. No validation dataset is designated because a frozen validation split is outside A2.")


def run_audit(*, repository_root: Path | None = None) -> dict[str, Any]:
    global _REGISTRY
    root = (repository_root or Path(__file__).resolve().parents[3]).resolve()
    paths = load_paths(root / "configs" / "paths.yaml")
    raw_root = paths["raw_root"]
    registry_path = root / "configs" / "dataset_registry.yaml"
    config_path = root / "configs" / "audit.yaml"
    manifest_path = paths["manifests_root"] / "raw_manifest.json"
    with config_path.open("r", encoding="utf-8") as stream:
        config = yaml.safe_load(stream)
    with manifest_path.open("r", encoding="utf-8") as stream:
        manifest = json.load(stream)
    _REGISTRY = load_registry(registry_path)
    available = [row for row in _REGISTRY["datasets"] if row["id"] in AVAILABLE_IDS]
    audit_dir = paths["reports_root"] / "audit"
    assert_not_under_raw(audit_dir)
    audit_dir.mkdir(parents=True, exist_ok=True)
    provenance_inputs = {"raw_manifest": manifest_path, "registry": registry_path, "audit_config": config_path}
    seed = int(config.get("seed", 0))
    audits = _reusable_audits(audit_dir, [row["id"] for row in available], provenance_inputs, config)
    if audits is None:
        worker_count = min(4, max(1, os.cpu_count() or 1), len(available))
        with ProcessPoolExecutor(max_workers=worker_count, mp_context=multiprocessing.get_context("fork")) as pool:
            audits = list(pool.map(
                _audit_one,
                available,
                [raw_root] * len(available),
                [manifest["files"]] * len(available),
                [config] * len(available),
            ))
    else:
        worker_count = 0
    derived = _derive_outputs(audits, manifest)
    generated: list[tuple[Path, Any, str]] = []
    for audit in audits:
        generated.append((audit_dir / f"{audit['dataset_id']}.json", audit, "json"))
        generated.append((audit_dir / f"{audit['dataset_id']}.md", audit, "dataset_md"))
    generated.extend([
        (audit_dir / "audit_summary.json", derived["summary_rows"], "json"),
        (audit_dir / "audit_summary.md", derived, "summary_md"),
        (audit_dir / "channel_dictionary.json", derived["channel_dictionary"], "json"),
        (audit_dir / "anomalies.json", derived["anomalies"], "json"),
        (audit_dir / "anomalies.md", derived["anomalies"], "anomalies_md"),
        (audit_dir / "confirmed_roles.json", derived["role_decisions"], "json"),
        (audit_dir / "confirmed_roles.md", derived["role_decisions"], "roles_md"),
    ])
    for path, value, kind in generated:
        assert_not_under_raw(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "json":
            _write_json(path, value)
        elif kind == "dataset_md":
            path.write_text(_dataset_markdown(value), encoding="utf-8")
        elif kind == "summary_md":
            path.write_text(_summary_markdown(value), encoding="utf-8")
        elif kind == "anomalies_md":
            path.write_text(_anomalies_markdown(value), encoding="utf-8")
        else:
            path.write_text(_roles_markdown(value), encoding="utf-8")
        stamp_artifact(path, provenance_inputs, config, seed)
    return {"dataset_count": len(audits), "dataset_ids": [row["dataset_id"] for row in audits], "summary_rows": len(derived["summary_rows"]), "anomaly_entries": len(derived["anomalies"]), "audit_dir": str(audit_dir)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stream a read-only A2 audit of the nine available YAG-VI datasets")
    parser.add_argument("run", nargs="?", choices=("run",), default="run")
    parser.parse_args(argv)
    parser.error("the failed aggregate A2 runner is disabled; A2a is scoped to BIDMC and MHEALTH via `python -m yagvi.tools.a2a run`")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
