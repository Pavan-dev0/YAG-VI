"""Synthetic-only tests for the A3 canonical metadata contract."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import numpy as np
import pytest
import yaml

from yagvi.canonical.schema import CanonicalSchemaError, validate_record
from yagvi.canonical import schema as schema_module
from yagvi.canonical.units import CANONICAL_UNITS, UnitConversionError, convert

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> dict:
    envelope = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return envelope


@pytest.fixture(autouse=True)
def configure_fixture_root(monkeypatch):
    monkeypatch.setenv("YAGVI_CANONICAL_DATASET_ROOT", str(FIXTURES))


VALID = sorted(path.name for path in FIXTURES.glob("*.json"))


@pytest.mark.parametrize("name", VALID)
def test_every_valid_synthetic_fixture_passes(name: str) -> None:
    assert validate_record(fixture(name)) is None


@pytest.mark.parametrize(
    ("name", "record_type"),
    [
        ("signal_only.json", "signal_only"),
        ("signal_glucose.json", "signal_glucose"),
        ("glucose_only.json", "glucose_only"),
        ("context_only.json", "context_only"),
    ],
)
def test_all_record_types_are_covered(name: str, record_type: str) -> None:
    assert fixture(name)["record_type"] == record_type
    validate_record(fixture(name))


def test_special_fixture_contracts_are_hand_built_and_structural() -> None:
    event = fixture("event_based_channel.json")["channels"][0]
    assert event["rate_class"] == "event_based" and event["rate_hz"] is None
    event_ref = event["shard_ref"]
    assert len(event_ref["shards"]) == 2
    assert event_ref["timestamps_dtype"] == "<f8"
    assert np.load(FIXTURES / event_ref["shards"][0]["timestamps_path"], mmap_mode="r").dtype == np.float64
    assert np.issubdtype(np.load(FIXTURES / event_ref["shards"][0]["values_path"], mmap_mode="r").dtype, np.number)
    assert fixture("low_rate_summary.json")["channels"][0]["rate_hz"] == 0.5
    missing = fixture("missing_channel.json")["channels"][0]
    assert missing["M_i"] == 0 and missing["shard_ref"] is None
    assert not (FIXTURES / "shards" / "absent_gyro.npy").exists()
    tokens = fixture("glucose_non_numeric_events.json")["glucose_tracks"][0]
    assert [event["token"] for event in tokens["non_numeric_events"]] == ["Low", "High"]
    assert [event["source_index"] for event in tokens["non_numeric_events"]] == sorted(
        event["source_index"] for event in tokens["non_numeric_events"]
    )
    assert fixture("label_map_metadata.json")["labels"][0]["label_map"] == {}
    label_ref = fixture("label_map_metadata.json")["labels"][0]["shard_ref"]
    assert label_ref["values_dtype"] == "<i8"
    assert np.load(FIXTURES / label_ref["shards"][0]["values_path"], mmap_mode="r").dtype == np.int64
    assert fixture("empty_population_tags.json")["population_tags"] == []
    assert fixture("signal_only.json")["labels"][0]["shard_ref"]["timestamps_dtype"] is None
    reference = fixture("ppg_reference_hr.json")["labels"][0]
    assert reference["cadence_hz"] == 0.5
    assert "one value per two-second window" in reference["source"]
    assert fixture("signal_only.json")["quality_tracks"] == []
    channel = fixture("units_original_differs.json")["channels"][0]
    assert channel["units_original"] != channel["units_canonical"]


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (lambda x: x["channels"][0].update(M_i=2), "M_i"),
        (lambda x: x["channels"][0].update(rate_hz=None), "rate_hz"),
        (lambda x: x["channels"][0].update(rate_class="event_based"), "rate_hz"),
        (lambda x: x["provenance"].pop("seed"), "provenance"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][0].update(values_path="missing.npy"), "shard_ref.shards[0].values_path"),
        (lambda x: x.update(record_type="glucose_only"), "channels"),
        (lambda x: x["channels"][0].update(units_canonical="mystery"), "units_canonical"),
        (lambda x: x.update(schema_version="9.9.9"), "schema_version"),
        (lambda x: x.update(channels="not-a-list"), "channels"),
        (lambda x: x.pop("population_tags"), "envelope"),
        (lambda x: x["provenance"].update(unreviewed_extension="value"), "provenance"),
        (lambda x: x["channels"][0].update(units_original=None), "units_canonical"),
    ],
)
def test_negative_cases_raise_field_specific_errors(mutate, field: str) -> None:
    envelope = fixture("signal_only.json")
    mutate(envelope)
    with pytest.raises(CanonicalSchemaError) as error:
        validate_record(envelope)
    assert field in str(error.value)


@pytest.mark.parametrize(
    ("name", "mutate", "field"),
    [
        ("signal_only.json", lambda x: x["channels"][0].update(modality="context"), "channels[0].modality"),
        ("signal_only.json", lambda x: x["glucose_tracks"].append(copy.deepcopy(fixture("glucose_only.json")["glucose_tracks"][0])), "record_type"),
        ("signal_glucose.json", lambda x: x.update(channels=[]), "record_type"),
        ("glucose_only.json", lambda x: x["labels"].extend(copy.deepcopy(fixture("signal_only.json")["labels"])), "record_type"),
        ("signal_only.json", lambda x: x["channels"][0].update(M_i=0, shard_ref=None), "record_type"),
    ],
)
def test_invalid_record_type_combinations_are_rejected(name, mutate, field):
    envelope = fixture(name)
    mutate(envelope)
    with pytest.raises(CanonicalSchemaError) as error:
        validate_record(envelope)
    assert field in str(error.value)


def test_context_only_rejects_any_channel_entry() -> None:
    envelope = fixture("context_only.json")
    envelope["channels"] = [copy.deepcopy(fixture("missing_channel.json")["channels"][0])]
    with pytest.raises(CanonicalSchemaError, match="record_type"):
        validate_record(envelope)


def test_context_tracks_are_allowed_orthogonally_on_signal_and_glucose_records() -> None:
    context = copy.deepcopy(fixture("context_only.json")["context_tracks"])
    signal = fixture("signal_only.json")
    signal["context_tracks"] = context
    assert validate_record(signal) is None
    glucose = fixture("glucose_only.json")
    glucose["context_tracks"] = context
    assert validate_record(glucose) is None


def test_glucose_requires_source_timestamp_array() -> None:
    envelope = fixture("glucose_only.json")
    envelope["glucose_tracks"][0]["shard_ref"]["timestamps_dtype"] = None
    for shard in envelope["glucose_tracks"][0]["shard_ref"]["shards"]:
        shard["timestamps_path"] = None
    with pytest.raises(CanonicalSchemaError, match=r"glucose_tracks\[0\]\.shard_ref\.timestamps_dtype"):
        validate_record(envelope)


def test_glucose_canonical_unit_cannot_be_set_without_original_unit() -> None:
    envelope = fixture("glucose_only.json")
    envelope["glucose_tracks"][0]["units_canonical"] = "mg/dL"
    with pytest.raises(CanonicalSchemaError, match=r"glucose_tracks\[0\]\.units_canonical"):
        validate_record(envelope)


def test_label_map_rejects_non_metadata_values() -> None:
    envelope = fixture("label_map_metadata.json")
    envelope["labels"][0]["label_map"] = {1: "condition"}
    with pytest.raises(CanonicalSchemaError, match=r"labels\[0\]\.label_map"):
        validate_record(envelope)


def test_quality_tracks_uses_list_placeholder_and_leaves_a5_entries_to_a5() -> None:
    envelope = fixture("signal_only.json")
    envelope["quality_tracks"] = [{"future_a5_extension": "opaque to A3"}]
    assert validate_record(envelope) is None
    envelope["quality_tracks"] = {}
    with pytest.raises(CanonicalSchemaError, match="quality_tracks"):
        validate_record(envelope)


def test_canonical_record_does_not_need_private_envelope_directory() -> None:
    envelope = fixture("signal_only.json")
    assert "_envelope_dir" not in envelope
    assert validate_record(envelope) is None


def test_canonical_storage_config_has_valid_shard_limit() -> None:
    config = yaml.safe_load((Path(__file__).parents[2] / "configs" / "canonical.yaml").read_text())
    assert config["schema_version"] == "2.0.0"
    assert config["storage"]["format"] == "npy"
    max_shard_bytes = config["storage"]["max_shard_bytes"]
    assert type(max_shard_bytes) is int and max_shard_bytes == 256 * 1024 * 1024
    assert config["storage"]["max_shard_bytes_scope"] == "grouped_npy_files_including_headers"
    assert config["storage"]["dtypes"] == {
        "continuous_values": "<f8", "timestamps": "<f8", "integer_codes": "<i8",
        "binary_flags": "|b1", "string_values": "numpy_fixed_width_unicode",
    }


def test_all_available_track_types_use_multiple_shards() -> None:
    refs = [
        fixture("signal_only.json")["channels"][0]["shard_ref"],
        fixture("signal_only.json")["labels"][0]["shard_ref"],
        fixture("glucose_only.json")["glucose_tracks"][0]["shard_ref"],
        fixture("context_only.json")["context_tracks"][0]["shard_ref"],
    ]
    for ref in refs:
        assert ref["storage_format"] == "npy"
        assert len(ref["shards"]) == 2
        assert [s["index"] for s in ref["shards"]] == [0, 1]
        assert ref["shards"][0]["start"] == 0
        assert ref["shards"][1]["start"] == ref["shards"][0]["length"]
        assert ref["total_length"] == sum(s["length"] for s in ref["shards"])
        for shard in ref["shards"]:
            paths = [shard["values_path"]]
            if shard["timestamps_path"]:
                paths.append(shard["timestamps_path"])
            assert shard["nbytes"] == sum((FIXTURES / p).stat().st_size for p in paths)


def test_binary_and_unicode_categorical_dtypes_are_preserved() -> None:
    contact = fixture("binary_contact_channel.json")["channels"][0]["shard_ref"]
    assert contact["values_dtype"] == "|b1"
    assert np.load(FIXTURES / contact["shards"][0]["values_path"], mmap_mode="r").dtype == np.dtype("|b1")
    categorical = fixture("categorical_context.json")["context_tracks"][0]["shard_ref"]
    assert categorical["values_dtype"] == "<U4"
    assert np.load(FIXTURES / categorical["shards"][0]["values_path"], mmap_mode="r").dtype == np.dtype("<U4")


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (lambda x: x["channels"][0]["shard_ref"]["shards"][1].update(index=3), "shards[1].index"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][1].update(index=0), "shards[1].index"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"].reverse(), "shards[0].index"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][1].update(start=99), "shards[1].start"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][1].update(start=1), "shards[1].start"),
        (lambda x: x["channels"][0]["shard_ref"].update(total_length=100), "total_length"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][0].update(length=0), "shards[0].length"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][0].update(length=-1), "shards[0].length"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][0].update(values_path="/tmp/a.npy"), "shards[0].values_path"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][0].update(values_path="../escape.npy"), "shards[0].values_path"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][0].update(values_path="missing.npy"), "shards[0].values_path"),
        (lambda x: x["channels"][0]["shard_ref"].update(values_dtype="<f4"), "values_dtype"),
        (lambda x: x["channels"][0]["shard_ref"].update(values_dtype="<i8"), "values_dtype"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][0].update(nbytes=0), "shards[0].nbytes"),
        (lambda x: x["channels"][0]["shard_ref"].update(shards=[{"values_path":"x.npy","timestamps_path":None}]), "shard_ref"),
        (lambda x: x["channels"][0]["shard_ref"]["shards"][0].update(length=99), "shards[0].values_path"),
    ],
)
def test_multi_shard_negative_invariants(mutate, field: str) -> None:
    envelope = fixture("signal_only.json")
    mutate(envelope)
    with pytest.raises(CanonicalSchemaError) as error:
        validate_record(envelope)
    assert field in str(error.value)


def test_shard_group_maximum_is_enforced_from_file_metadata(monkeypatch) -> None:
    envelope = fixture("signal_only.json")
    monkeypatch.setattr(schema_module, "MAX_SHARD_BYTES", 1)
    with pytest.raises(CanonicalSchemaError, match=r"shard_ref\.shards\[0\]\.nbytes"):
        validate_record(envelope)


def test_timestamp_path_must_exist_and_match_header_dtype_and_shape() -> None:
    envelope = fixture("glucose_only.json")
    shard = envelope["glucose_tracks"][0]["shard_ref"]["shards"][0]
    shard["timestamps_path"] = "shards/not-present.npy"
    with pytest.raises(CanonicalSchemaError, match=r"shards\[0\]\.timestamps_path"):
        validate_record(envelope)

    envelope = fixture("glucose_only.json")
    shard = envelope["glucose_tracks"][0]["shard_ref"]["shards"][0]
    shard["timestamps_path"] = "shards/v2-header-int64-five.npy"
    shard["nbytes"] = sum((FIXTURES / name).stat().st_size for name in (shard["values_path"], shard["timestamps_path"]))
    with pytest.raises(CanonicalSchemaError, match=r"timestamps_path.*header dtype"):
        validate_record(envelope)

    envelope = fixture("glucose_only.json")
    shard = envelope["glucose_tracks"][0]["shard_ref"]["shards"][0]
    shard["timestamps_path"] = "shards/v2-header-float64-four.npy"
    shard["nbytes"] = sum((FIXTURES / name).stat().st_size for name in (shard["values_path"], shard["timestamps_path"]))
    with pytest.raises(CanonicalSchemaError, match=r"timestamps_path.*array shape"):
        validate_record(envelope)


def test_m_i_controls_multi_shard_reference_presence() -> None:
    envelope = fixture("missing_channel.json")
    envelope["channels"][0]["shard_ref"] = fixture("signal_only.json")["channels"][0]["shard_ref"]
    with pytest.raises(CanonicalSchemaError, match=r"channels\[0\]\.shard_ref.*M_i is 0"):
        validate_record(envelope)
    envelope = fixture("signal_only.json")
    envelope["channels"][0]["shard_ref"] = None
    with pytest.raises(CanonicalSchemaError, match=r"channels\[0\]\.shard_ref.*M_i is 1"):
        validate_record(envelope)


def test_values_header_shape_must_match_declared_shard_length() -> None:
    envelope = fixture("signal_only.json")
    envelope["channels"][0]["shard_ref"]["shards"][0]["length"] = 99
    with pytest.raises(CanonicalSchemaError, match=r"shards\[0\]\.values_path.*array shape"):
        validate_record(envelope)


def test_duplicate_values_and_timestamp_paths_are_rejected() -> None:
    envelope = fixture("event_based_channel.json")
    shard = envelope["channels"][0]["shard_ref"]["shards"][0]
    shard["values_path"] = shard["timestamps_path"]
    with pytest.raises(CanonicalSchemaError, match=r"shard paths must be unique"):
        validate_record(envelope)


def test_legacy_single_file_shard_ref_is_rejected() -> None:
    envelope = fixture("signal_only.json")
    envelope["channels"][0]["shard_ref"] = {
        "values_path": "shards/signal-only-values.npy", "timestamps_path": None,
    }
    with pytest.raises(CanonicalSchemaError, match=r"channels\[0\]\.shard_ref"):
        validate_record(envelope)


@pytest.mark.parametrize(
    ("event", "field"),
    [
        ({"timestamp_posix": 1.0, "token": "Low"}, "source_index"),
        ({"source_index": -1, "timestamp_posix": 1.0, "token": "Low"}, "source_index"),
        ({"source_index": 1, "timestamp_posix": float("inf"), "token": "Low"}, "timestamp_posix"),
        ({"source_index": 1, "timestamp_posix": 1.0, "token": ""}, "token"),
        ({"source_index": 1, "timestamp_posix": 1.0, "token": "Low", "extra": 1}, "non_numeric_events"),
    ],
)
def test_non_numeric_glucose_event_validation(event, field: str) -> None:
    envelope = fixture("glucose_non_numeric_events.json")
    envelope["glucose_tracks"][0]["non_numeric_events"] = [event]
    with pytest.raises(CanonicalSchemaError) as error:
        validate_record(envelope)
    assert field in str(error.value)


@pytest.mark.parametrize("origin", ["utc", "absolute_timezone_unknown", "derived_header_rate"])
def test_noncanonical_timestamp_origins_are_rejected(origin: str) -> None:
    envelope = fixture("signal_only.json")
    envelope["timestamps_origin"] = origin
    with pytest.raises(CanonicalSchemaError, match="timestamps_origin"):
        validate_record(envelope)


@pytest.mark.parametrize(
    ("source", "target", "factor"),
    [
        ("m/s^2", "m/s^2", 1.0),
        ("1/64 g (E4 info.txt)", "m/s^2", 9.80665 / 64.0),
        ("m/s^2", "1/64 g (E4 info.txt)", 64.0 / 9.80665),
        ("deg/s", "deg/s", 1.0),
        ("degrees Celsius (E4 info.txt)", "degC", 1.0),
        ("degC", "degrees Celsius (E4 info.txt)", 1.0),
        ("degrees Celsius", "degC", 1.0),
        ("degC", "degrees Celsius", 1.0),
        ("mg/dL", "mg/dL", 1.0),
        ("Hz", "Hz", 1.0),
        ("bpm, derived from BVP (E4 info.txt)", "bpm", 1.0),
        ("bpm", "bpm, derived from BVP (E4 info.txt)", 1.0),
        ("microsiemens (E4 info.txt)", "uS", 1.0),
        ("uS", "microsiemens (E4 info.txt)", 1.0),
        ("mV", "mV", 1.0),
        ("s", "s", 1.0),
    ],
)
def test_documented_unit_conversions_are_invertible(source: str, target: str, factor: float) -> None:
    sample = 12.375
    converted = convert(sample, source, target)
    assert converted == pytest.approx(sample * factor, rel=1e-7, abs=1e-7)
    assert convert(converted, target, source) == pytest.approx(sample, rel=1e-6, abs=1e-6)


@pytest.mark.parametrize(
    "unit",
    [
        "local magnetic-field unit",
        "local magnetic-field unit; axis assignment conflicts in README",
        "activity code",
        "undocumented",
        "not specified in local info.txt",
        "unknown CGMacros glucose unit",
    ],
)
def test_unsupported_or_unresolved_units_are_rejected(unit: str) -> None:
    with pytest.raises(UnitConversionError, match="source unit"):
        convert(123.0, unit, "mg/dL")


def test_cgmacros_unresolved_glucose_remains_unconverted() -> None:
    track = fixture("glucose_only.json")["glucose_tracks"][0]
    assert track["units_original"] is None and track["units_canonical"] is None
    with pytest.raises(UnitConversionError):
        convert(123.0, "unknown CGMacros glucose unit", "mg/dL")


def test_validation_is_deterministic_and_unit_table_static() -> None:
    first = fixture("signal_glucose.json")
    second = copy.deepcopy(first)
    assert validate_record(first) == validate_record(second) is None
    assert CANONICAL_UNITS == {
        "m/s^2": "acceleration", "deg/s": "angular_velocity", "s": "time",
        "degC": "temperature", "mg/dL": "glucose", "Hz": "frequency",
        "bpm": "heart_rate", "uS": "electrodermal_activity", "mV": "voltage",
    }


def test_validator_never_loads_shard_arrays(monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("metadata validation attempted to load an array")

    monkeypatch.setattr(np, "load", forbidden)
    validate_record(fixture("signal_only.json"))


def test_specification_has_all_21_numbered_sections() -> None:
    text = (Path(__file__).parents[2] / "docs" / "canonical_spec.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## (\d+)\.", text, flags=re.MULTILINE)
    assert headings == [str(i) for i in range(1, 22)]
