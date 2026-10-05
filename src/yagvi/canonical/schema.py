"""Metadata-only validator for the locked A3 canonical contract."""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from .units import CANONICAL_UNITS as _UNIT_CATEGORIES
from yagvi.paths import load_paths

__all__ = ["CanonicalSchemaError", "validate_record"]

SCHEMA_VERSION = "2.0.0"
RECORD_TYPES = {"signal_only", "signal_glucose", "glucose_only", "context_only"}
TIMESTAMP_ORIGINS = {"absolute_utc", "absolute_local_unverified", "derived:header_rate"}
MODALITIES = {
    "ppg", "ecg", "acc", "gyro", "eda", "resp", "temp", "contact", "hr_derived",
    "ibi", "magnetometer", "reference_hr", "spo2", "pressure", "physiology_other",
    "activity", "context", "unknown",
}
RATE_CLASSES = {"fixed", "low_rate_summary", "event_based", "unknown"}
PHYSIOLOGICAL_SIGNAL_MODALITIES = {
    "ppg", "ecg", "acc", "gyro", "eda", "resp", "temp", "contact", "hr_derived",
    "ibi", "magnetometer", "reference_hr", "spo2", "pressure", "physiology_other",
}
DATASET_IDS = {
    "ppg_dalia", "wesad", "mhealth", "bidmc", "d1namo", "cgmacros", "physiocgm",
    "hupa_ucm", "big_ideas_v1_1_3", "vitaldb",
}
CANONICAL_UNITS = set(_UNIT_CATEGORIES)
PROVENANCE_FIELDS = {
    "audit_done_marker_hash", "raw_manifest_entry_hash", "adapter_version", "core_version",
    "schema_version", "git_commit", "seed", "created_at",
}
TOP_LEVEL_FIELDS = {
    "record_id", "dataset_id", "subject_id", "session_id", "schema_version", "record_type",
    "timestamps_origin", "channels", "quality_tracks", "labels", "glucose_tracks",
    "context_tracks", "provenance", "population_tags",
}
CHANNEL_FIELDS = {
    "name", "dataset_source", "modality", "rate_hz", "rate_class", "rate_depth_tag",
    "units_original", "units_canonical", "placement", "device", "derived", "M_i", "shard_ref",
}
GLUCOSE_FIELDS = {
    "source_type", "device", "units_original", "units_canonical", "cadence_description",
    "timestamps_origin", "non_numeric_events", "shard_ref",
}
LABEL_FIELDS = {"name", "units", "cadence_hz", "source", "depth_tag", "shard_ref"}
CONTEXT_FIELDS = {"name", "source", "timestamps_origin", "shard_ref"}
_CANONICAL_ROOT = load_paths()["canonical_root"]
_CONFIG_PATH = Path(__file__).resolve().parents[3] / "configs" / "canonical.yaml"
with _CONFIG_PATH.open("r", encoding="utf-8") as _config_stream:
    _CANONICAL_CONFIG = yaml.safe_load(_config_stream)
_STORAGE_CONFIG = _CANONICAL_CONFIG["storage"]
MAX_SHARD_BYTES = _STORAGE_CONFIG["max_shard_bytes"]
CANONICAL_DTYPES = {
    "continuous_values": "<f8",
    "timestamps": "<f8",
    "integer_codes": "<i8",
    "binary_flags": "|b1",
    "string_values": "numpy_fixed_width_unicode",
}


def _is_physiological_signal_channel(channel: dict[str, Any]) -> bool:
    """Return whether an available channel has an A2-backed signal modality."""
    return channel["M_i"] == 1 and channel["modality"] in PHYSIOLOGICAL_SIGNAL_MODALITIES


def _canonical_dataset_root(dataset_id: str) -> Path:
    """Resolve refs under the configured canonical dataset root.

    YAGVI_CANONICAL_DATASET_ROOT is an explicit fixture/alternate-root override;
    production envelopes never carry private path metadata.
    """
    override = os.environ.get("YAGVI_CANONICAL_DATASET_ROOT")
    if override:
        return Path(override).resolve()
    return (_CANONICAL_ROOT / dataset_id).resolve()


class CanonicalSchemaError(ValueError):
    """Raised when a canonical envelope violates the A3 contract."""


def _fail(path: str, message: str) -> None:
    raise CanonicalSchemaError(f"{path}: {message}")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _string(value: Any, path: str, *, nullable: bool = False) -> None:
    if nullable and value is None:
        return
    if not isinstance(value, str) or not value.strip():
        _fail(path, "must be a non-empty string" + (" or null" if nullable else ""))


def _timestamp_origin(value: Any, path: str) -> None:
    if not isinstance(value, str) or value not in TIMESTAMP_ORIGINS:
        _fail(path, f"must be one of {sorted(TIMESTAMP_ORIGINS)}")


def _dtype(value: Any, path: str, *, allow_categorical: bool = False, allow_binary: bool = False) -> np.dtype:
    if not isinstance(value, str):
        _fail(path, "must be a canonical NumPy dtype string")
    try:
        result = np.dtype(value)
    except (TypeError, ValueError) as exc:
        _fail(path, f"invalid NumPy dtype {value!r}")
        raise AssertionError from exc
    permitted = (result.str == "<f8")
    if allow_categorical:
        permitted = permitted or result.str in {"<i8", "|b1"} or (result.kind == "U" and result.str.startswith("<U") and result.itemsize > 0)
    elif allow_binary:
        permitted = permitted or result.str == "|b1"
    if not permitted:
        expected = "<f8, <i8, |b1, or <U<n>" if allow_categorical else ("<f8 or |b1" if allow_binary else "<f8")
        _fail(path, f"must use canonical dtype {expected}; got {result.str!r}")
    return result


def _read_npy_header(path: Path, field_path: str) -> tuple[tuple[int, ...], np.dtype]:
    """Read NPY metadata only; never deserialize array contents."""
    try:
        with path.open("rb") as stream:
            version = np.lib.format.read_magic(stream)
            if version == (1, 0):
                shape, _fortran, dtype = np.lib.format.read_array_header_1_0(stream)
            elif version in {(2, 0), (3, 0)}:
                shape, _fortran, dtype = np.lib.format.read_array_header_2_0(stream)
            else:
                _fail(field_path, f"unsupported .npy format version {version!r}")
    except CanonicalSchemaError:
        raise
    except (OSError, ValueError, EOFError) as exc:
        _fail(field_path, f"cannot read .npy header: {exc}")
    return tuple(shape), np.dtype(dtype)


def _resolve_shard_path(value: Any, field_path: str, dataset_root: Path) -> Path:
    if not isinstance(value, str) or not value.endswith(".npy"):
        _fail(field_path, "must be a relative .npy path")
    candidate = Path(value)
    if candidate.is_absolute() or ".." in candidate.parts:
        _fail(field_path, "must remain within the dataset canonical root")
    resolved = (dataset_root / candidate).resolve()
    try:
        resolved.relative_to(dataset_root.resolve())
    except ValueError:
        _fail(field_path, "resolved shard path escapes its canonical root")
    if not resolved.is_file():
        _fail(field_path, f"shard file does not exist: {value}")
    return resolved


def _shard_ref(
    ref: Any,
    path: str,
    dataset_root: Path,
    *,
    timestamps_required: bool = False,
    allow_categorical: bool = False,
    allow_binary: bool = False,
) -> None:
    if not isinstance(ref, dict):
        _fail(path, "must be an object")
    expected = {"storage_format", "values_dtype", "timestamps_dtype", "total_length", "shards"}
    if set(ref) != expected:
        _fail(path, f"must contain exactly {', '.join(sorted(expected))}; legacy single-file references are invalid")
    if ref["storage_format"] != "npy":
        _fail(f"{path}.storage_format", "must equal 'npy'")
    values_dtype = _dtype(
        ref["values_dtype"], f"{path}.values_dtype",
        allow_categorical=allow_categorical, allow_binary=allow_binary,
    )
    timestamps_dtype_value = ref["timestamps_dtype"]
    if timestamps_dtype_value is None:
        timestamps_dtype = None
    else:
        timestamps_dtype = _dtype(timestamps_dtype_value, f"{path}.timestamps_dtype")
        if timestamps_dtype.str != "<f8":
            _fail(f"{path}.timestamps_dtype", "must be '<f8'")
    if timestamps_required and timestamps_dtype is None:
        _fail(f"{path}.timestamps_dtype", "timestamps are required for this track")
    total_length = ref["total_length"]
    if type(total_length) is not int or total_length <= 0:
        _fail(f"{path}.total_length", "must be a positive integer")
    shards = ref["shards"]
    if not isinstance(shards, list) or not shards:
        _fail(f"{path}.shards", "must be a non-empty list")
    required_shard_fields = {
        "index", "start", "length", "values_path", "timestamps_path", "nbytes",
    }
    seen_values: set[str] = set()
    seen_timestamps: set[str] = set()
    seen_all_paths: set[str] = set()
    expected_start = 0
    total_n = 0
    for i, shard in enumerate(shards):
        shard_path = f"{path}.shards[{i}]"
        if not isinstance(shard, dict) or set(shard) != required_shard_fields:
            _fail(shard_path, f"must be an object containing exactly {', '.join(sorted(required_shard_fields))}")
        if type(shard["index"]) is not int or shard["index"] != i:
            _fail(f"{shard_path}.index", "must be contiguous, zero-based, and ordered")
        if type(shard["start"]) is not int or shard["start"] != expected_start:
            _fail(f"{shard_path}.start", f"must equal the next contiguous logical offset {expected_start}")
        length = shard["length"]
        if type(length) is not int or length <= 0:
            _fail(f"{shard_path}.length", "must be a positive integer")
        value_file = _resolve_shard_path(shard["values_path"], f"{shard_path}.values_path", dataset_root)
        if shard["values_path"] in seen_values:
            _fail(f"{shard_path}.values_path", "duplicate values path within logical track")
        seen_values.add(shard["values_path"])
        if shard["values_path"] in seen_all_paths:
            _fail(f"{shard_path}.values_path", "shard paths must be unique within logical track")
        seen_all_paths.add(shard["values_path"])
        shape, actual_dtype = _read_npy_header(value_file, f"{shard_path}.values_path")
        if len(shape) != 1 or shape[0] != length:
            _fail(f"{shard_path}.values_path", f"array shape must be ({length},); got {shape}")
        if actual_dtype.str != values_dtype.str:
            _fail(f"{shard_path}.values_path", f"header dtype {actual_dtype.str!r} does not match values_dtype {values_dtype.str!r}")
        actual_nbytes = value_file.stat().st_size
        timestamps_path = shard["timestamps_path"]
        if timestamps_dtype is None:
            if timestamps_path is not None:
                _fail(f"{shard_path}.timestamps_path", "must be null when timestamps_dtype is null")
        else:
            time_file = _resolve_shard_path(timestamps_path, f"{shard_path}.timestamps_path", dataset_root)
            if timestamps_path in seen_timestamps:
                _fail(f"{shard_path}.timestamps_path", "duplicate timestamps path within logical track")
            seen_timestamps.add(timestamps_path)
            if timestamps_path in seen_all_paths:
                _fail(f"{shard_path}.timestamps_path", "shard paths must be unique within logical track")
            seen_all_paths.add(timestamps_path)
            time_shape, actual_time_dtype = _read_npy_header(time_file, f"{shard_path}.timestamps_path")
            if len(time_shape) != 1 or time_shape[0] != length:
                _fail(f"{shard_path}.timestamps_path", f"array shape must be ({length},); got {time_shape}")
            if actual_time_dtype.str != timestamps_dtype.str:
                _fail(f"{shard_path}.timestamps_path", f"header dtype {actual_time_dtype.str!r} does not match timestamps_dtype {timestamps_dtype.str!r}")
            actual_nbytes += time_file.stat().st_size
        declared_nbytes = shard["nbytes"]
        if type(declared_nbytes) is not int or declared_nbytes < 0:
            _fail(f"{shard_path}.nbytes", "must be a nonnegative integer")
        if declared_nbytes != actual_nbytes:
            _fail(f"{shard_path}.nbytes", f"declares {declared_nbytes} bytes but referenced files total {actual_nbytes}")
        if type(MAX_SHARD_BYTES) is not int or MAX_SHARD_BYTES <= 0:
            _fail("configs/canonical.yaml.storage.max_shard_bytes", "must be a positive integer")
        if actual_nbytes > MAX_SHARD_BYTES:
            _fail(f"{shard_path}.nbytes", f"shard group exceeds MAX_SHARD_BYTES ({MAX_SHARD_BYTES})")
        expected_start += length
        total_n += length
    if total_n != total_length:
        _fail(f"{path}.total_length", f"must equal the sum of shard lengths ({total_n})")


def _check_tracks(envelope: dict[str, Any]) -> tuple[bool, bool, bool, bool]:
    """Validate tracks and return signal, label, glucose, context presence."""
    dataset_root = _canonical_dataset_root(envelope["dataset_id"])
    channels = envelope["channels"]
    if not isinstance(channels, list):
        _fail("channels", "must be a list")
    signal_present = False
    for i, channel in enumerate(channels):
        p = f"channels[{i}]"
        if not isinstance(channel, dict):
            _fail(p, "must be an object")
        missing = CHANNEL_FIELDS - channel.keys()
        if missing:
            _fail(p, f"missing required fields: {', '.join(sorted(missing))}")
        for field in ("name", "dataset_source"):
            _string(channel[field], f"{p}.{field}")
        if not isinstance(channel["modality"], str) or channel["modality"] not in MODALITIES:
            _fail(f"{p}.modality", f"unsupported modality {channel['modality']!r}")
        if not isinstance(channel["rate_class"], str) or channel["rate_class"] not in RATE_CLASSES:
            _fail(f"{p}.rate_class", f"unsupported rate class {channel['rate_class']!r}")
        rate = channel["rate_hz"]
        rate_class = channel["rate_class"]
        if rate_class == "event_based" and rate is not None:
            _fail(f"{p}.rate_hz", "must be null for event_based channels")
        if rate_class in {"fixed", "low_rate_summary"} and (not _is_number(rate) or rate <= 0):
            _fail(f"{p}.rate_hz", "must be a positive finite number for non-event channels")
        if rate_class == "unknown" and rate is not None:
            _fail(f"{p}.rate_hz", "must be null when rate_class is unknown")
        for field in ("rate_depth_tag", "units_original", "placement", "device"):
            _string(channel[field], f"{p}.{field}", nullable=True)
        unit = channel["units_canonical"]
        if unit is not None and (not isinstance(unit, str) or unit not in CANONICAL_UNITS):
            _fail(f"{p}.units_canonical", f"unknown canonical unit symbol {unit!r}")
        if unit is not None and channel["units_original"] is None:
            _fail(f"{p}.units_canonical", "cannot be set when units_original is unresolved")
        if not isinstance(channel["derived"], bool):
            _fail(f"{p}.derived", "must be a boolean")
        if type(channel["M_i"]) is not int or channel["M_i"] not in (0, 1):
            _fail(f"{p}.M_i", "must be integer 0 or 1")
        if channel["M_i"] == 0:
            if channel["shard_ref"] is not None:
                _fail(f"{p}.shard_ref", "must be null when M_i is 0")
        else:
            if channel["modality"] in {"context", "activity"}:
                _fail(f"{p}.modality", "context/activity annotations belong in context_tracks or labels, not channels")
            if channel["shard_ref"] is None:
                _fail(f"{p}.shard_ref", "is required when M_i is 1")
            _shard_ref(
                channel["shard_ref"], f"{p}.shard_ref", dataset_root,
                allow_binary=channel["modality"] == "contact",
            )
            if rate_class == "event_based" and channel["shard_ref"]["timestamps_dtype"] is None:
                _fail(f"{p}.shard_ref.timestamps_dtype", "is required for event_based channels")
            if channel["modality"] == "unknown":
                _fail(f"{p}.modality", "available unknown modality cannot determine record_type")
            signal_present = signal_present or _is_physiological_signal_channel(channel)

    labels = envelope["labels"]
    if not isinstance(labels, list):
        _fail("labels", "must be a list")
    for i, track in enumerate(labels):
        p = f"labels[{i}]"
        if not isinstance(track, dict):
            _fail(p, "must be an object")
        if LABEL_FIELDS - track.keys():
            _fail(p, f"missing required fields: {', '.join(sorted(LABEL_FIELDS - track.keys()))}")
        for field in ("name", "source"):
            _string(track[field], f"{p}.{field}")
        for field in ("units", "depth_tag"):
            _string(track[field], f"{p}.{field}", nullable=True)
        cadence = track["cadence_hz"]
        if cadence is not None and (not _is_number(cadence) or cadence <= 0):
            _fail(f"{p}.cadence_hz", "must be a positive finite number or null")
        _shard_ref(track["shard_ref"], f"{p}.shard_ref", dataset_root, allow_categorical=True)
        if "label_map" in track:
            label_map = track["label_map"]
            if not isinstance(label_map, dict):
                _fail(f"{p}.label_map", "must be an object of metadata, not array data")
            if any(not isinstance(code, str) or not code.lstrip("-").isdigit() or not isinstance(description, str)
                   for code, description in label_map.items()):
                _fail(f"{p}.label_map", "keys must be stringified integer codes and values must be descriptions")

    glucose = envelope["glucose_tracks"]
    if not isinstance(glucose, list):
        _fail("glucose_tracks", "must be a list")
    for i, track in enumerate(glucose):
        p = f"glucose_tracks[{i}]"
        if not isinstance(track, dict):
            _fail(p, "must be an object")
        if GLUCOSE_FIELDS - track.keys():
            _fail(p, f"missing required fields: {', '.join(sorted(GLUCOSE_FIELDS - track.keys()))}")
        if not isinstance(track["source_type"], str) or track["source_type"] not in {"cgm", "fingerstick", "lab", "unknown"}:
            _fail(f"{p}.source_type", "must be cgm, fingerstick, lab, or unknown")
        for field in ("device", "units_original", "units_canonical", "cadence_description"):
            _string(track[field], f"{p}.{field}", nullable=True)
        unit = track["units_canonical"]
        if unit is not None and (not isinstance(unit, str) or unit not in CANONICAL_UNITS):
            _fail(f"{p}.units_canonical", f"unknown canonical unit symbol {unit!r}")
        if unit is not None and track["units_original"] is None:
            _fail(f"{p}.units_canonical", "cannot be set when units_original is unresolved")
        if unit is None and track["units_original"] is not None:
            _fail(f"{p}.units_canonical", "may be null only when original units are unresolved")
        _timestamp_origin(track["timestamps_origin"], f"{p}.timestamps_origin")
        events = track["non_numeric_events"]
        if not isinstance(events, list):
            _fail(f"{p}.non_numeric_events", "must be a list")
        previous_source_index = -1
        for event_index, event in enumerate(events):
            event_path = f"{p}.non_numeric_events[{event_index}]"
            if not isinstance(event, dict) or set(event) != {"source_index", "timestamp_posix", "token"}:
                _fail(event_path, "must contain exactly source_index, timestamp_posix, and token")
            source_index = event["source_index"]
            if type(source_index) is not int or source_index < 0:
                _fail(f"{event_path}.source_index", "must be a nonnegative integer")
            if source_index <= previous_source_index:
                _fail(f"{event_path}.source_index", "events must preserve strictly increasing source order")
            previous_source_index = source_index
            if not _is_number(event["timestamp_posix"]):
                _fail(f"{event_path}.timestamp_posix", "must be a finite numeric POSIX timestamp")
            _string(event["token"], f"{event_path}.token")
        _shard_ref(track["shard_ref"], f"{p}.shard_ref", dataset_root, timestamps_required=True)

    context = envelope["context_tracks"]
    if not isinstance(context, list):
        _fail("context_tracks", "must be a list")
    for i, track in enumerate(context):
        p = f"context_tracks[{i}]"
        if not isinstance(track, dict):
            _fail(p, "must be an object")
        if CONTEXT_FIELDS - track.keys():
            _fail(p, f"missing required fields: {', '.join(sorted(CONTEXT_FIELDS - track.keys()))}")
        _string(track["name"], f"{p}.name")
        _string(track["source"], f"{p}.source")
        _timestamp_origin(track["timestamps_origin"], f"{p}.timestamps_origin")
        _shard_ref(track["shard_ref"], f"{p}.shard_ref", dataset_root, timestamps_required=True, allow_categorical=True)
        if "metadata" in track and not isinstance(track["metadata"], dict):
            _fail(f"{p}.metadata", "must be an object")
    return signal_present, bool(labels), bool(glucose), bool(context)


def validate_record(envelope: dict) -> None:
    """Validate envelope metadata without opening array contents."""
    if not isinstance(envelope, dict):
        _fail("envelope", "must be an object")
    if _CANONICAL_CONFIG.get("schema_version") != SCHEMA_VERSION:
        _fail("configs/canonical.yaml.schema_version", f"must equal locked version {SCHEMA_VERSION}")
    if _STORAGE_CONFIG.get("format") != "npy":
        _fail("configs/canonical.yaml.storage.format", "must equal 'npy'")
    if _STORAGE_CONFIG.get("max_shard_bytes_scope") != "grouped_npy_files_including_headers":
        _fail("configs/canonical.yaml.storage.max_shard_bytes_scope", "must include all grouped .npy file bytes including headers")
    if _STORAGE_CONFIG.get("dtypes") != CANONICAL_DTYPES:
        _fail("configs/canonical.yaml.storage.dtypes", "does not match the locked A3 dtype policy")
    missing = TOP_LEVEL_FIELDS - envelope.keys()
    if missing:
        _fail("envelope", f"missing required fields: {', '.join(sorted(missing))}")
    _string(envelope["record_id"], "record_id")
    _string(envelope["dataset_id"], "dataset_id")
    _string(envelope["subject_id"], "subject_id")
    _string(envelope["session_id"], "session_id")
    if envelope["dataset_id"] not in DATASET_IDS:
        _fail("dataset_id", "must be an immutable ID listed in configs/dataset_registry.yaml")
    if any(":" in envelope[field] for field in ("dataset_id", "subject_id", "session_id")):
        _fail("record_id", "identity components must not contain ':'")
    expected_id = f"{envelope['dataset_id']}:{envelope['subject_id']}:{envelope['session_id']}"
    if envelope["record_id"] != expected_id:
        _fail("record_id", f"must equal {expected_id!r}")
    if not isinstance(envelope["schema_version"], str) or envelope["schema_version"] != SCHEMA_VERSION:
        _fail("schema_version", f"must equal locked A3 version {SCHEMA_VERSION}")
    if not isinstance(envelope["record_type"], str) or envelope["record_type"] not in RECORD_TYPES:
        _fail("record_type", f"must be one of {sorted(RECORD_TYPES)}")
    _timestamp_origin(envelope["timestamps_origin"], "timestamps_origin")
    if "timestamp_parse_format" in envelope:
        _string(envelope["timestamp_parse_format"], "timestamp_parse_format")
    if "timezone" in envelope:
        _string(envelope["timezone"], "timezone")
    if not isinstance(envelope["quality_tracks"], list):
        _fail("quality_tracks", "must be a list; A3 emits an empty list and A5 defines entries")
    provenance = envelope["provenance"]
    if not isinstance(provenance, dict):
        _fail("provenance", "must be an object")
    missing_provenance = PROVENANCE_FIELDS - provenance.keys()
    if missing_provenance:
        _fail("provenance", f"missing required fields: {', '.join(sorted(missing_provenance))}")
    extra_provenance = provenance.keys() - PROVENANCE_FIELDS
    if extra_provenance:
        _fail("provenance", f"unsupported fields: {', '.join(sorted(extra_provenance))}")
    for field in PROVENANCE_FIELDS - {"seed"}:
        _string(provenance[field], f"provenance.{field}")
    if type(provenance["seed"]) is not int:
        _fail("provenance.seed", "must be an integer")
    if provenance["schema_version"] != envelope["schema_version"]:
        _fail("provenance.schema_version", "must match envelope schema_version")
    if not isinstance(envelope["population_tags"], list) or any(not isinstance(x, str) for x in envelope["population_tags"]):
        _fail("population_tags", "must be a list of strings")

    signal, labels, glucose, context = _check_tracks(envelope)
    channels = envelope["channels"]
    if envelope["record_type"] == "context_only":
        valid = channels == [] and not glucose and not labels and context
    elif envelope["record_type"] == "signal_only":
        valid = signal and not glucose
    elif envelope["record_type"] == "signal_glucose":
        valid = signal and glucose
    else:  # glucose_only: context is orthogonal; label tracks are prohibited.
        valid = glucose and not signal and not labels
        if any(c["M_i"] == 1 for c in channels):
            _fail("channels", "glucose_only may not contain available channels; use context_tracks for context")
    actual = envelope["record_type"] if valid else None
    if actual is None:
        _fail("record_type", "track contents do not form one of the four defined record types")
    if envelope["record_type"] != actual:
        _fail("record_type", f"declares {envelope['record_type']!r}, but track contents require {actual!r}")
