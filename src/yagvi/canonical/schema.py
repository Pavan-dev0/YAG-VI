"""Metadata-only validator for the locked A3 canonical contract."""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

from .units import CANONICAL_UNITS as _UNIT_CATEGORIES
from yagvi.paths import load_paths

__all__ = ["CanonicalSchemaError", "validate_record"]

SCHEMA_VERSION = "1.0.0"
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
    "timestamps_origin", "non_numeric_tokens", "shard_ref",
}
LABEL_FIELDS = {"name", "units", "cadence_hz", "source", "depth_tag", "shard_ref"}
CONTEXT_FIELDS = {"name", "source", "timestamps_origin", "shard_ref"}
_CANONICAL_ROOT = load_paths()["canonical_root"]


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


def _shard_ref(ref: Any, path: str, dataset_root: Path, *, timestamps_required: bool = False) -> None:
    if not isinstance(ref, dict):
        _fail(path, "must be an object")
    if set(ref) != {"values_path", "timestamps_path"}:
        _fail(path, "must contain exactly values_path and timestamps_path")
    values = ref.get("values_path")
    if not isinstance(values, str) or not values.endswith(".npy"):
        _fail(f"{path}.values_path", "must be a relative .npy path")
    times = ref.get("timestamps_path")
    if times is not None and (not isinstance(times, str) or not times.endswith(".npy")):
        _fail(f"{path}.timestamps_path", "must be a relative .npy path or null")
    if timestamps_required and times is None:
        _fail(f"{path}.timestamps_path", "is required for this timestamped track")
    for field, value in (("values_path", values), ("timestamps_path", times)):
        if value is None:
            continue
        candidate = Path(value)
        if candidate.is_absolute() or ".." in candidate.parts:
            _fail(f"{path}.{field}", "must remain within the dataset canonical root")
        resolved = (dataset_root / candidate).resolve()
        try:
            resolved.relative_to(dataset_root)
        except ValueError:
            _fail(f"{path}.{field}", "resolved shard path escapes its canonical root")
        if not resolved.is_file():
            _fail(f"{path}.{field}", f"shard file does not exist: {value}")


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
            _shard_ref(channel["shard_ref"], f"{p}.shard_ref", dataset_root)
            if rate_class == "event_based" and channel["shard_ref"]["timestamps_path"] is None:
                _fail(f"{p}.shard_ref.timestamps_path", "is required for event_based channels")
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
        _shard_ref(track["shard_ref"], f"{p}.shard_ref", dataset_root)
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
        if not isinstance(track["non_numeric_tokens"], list) or any(not isinstance(x, str) for x in track["non_numeric_tokens"]):
            _fail(f"{p}.non_numeric_tokens", "must be a list of preserved strings")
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
        _shard_ref(track["shard_ref"], f"{p}.shard_ref", dataset_root, timestamps_required=True)
        if "metadata" in track and not isinstance(track["metadata"], dict):
            _fail(f"{p}.metadata", "must be an object")
    return signal_present, bool(labels), bool(glucose), bool(context)


def validate_record(envelope: dict) -> None:
    """Validate envelope metadata without opening array contents."""
    if not isinstance(envelope, dict):
        _fail("envelope", "must be an object")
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
