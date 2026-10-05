# YAG-VI Canonical Representation Specification

This document is the immutable A3 representation contract for canonical metadata and shards. A4 adapters may populate it; A3 does not convert real datasets.

## 1. Schema version

The amended A3 canonical schema version is **`2.0.0`**. This literal is locked and immutable for the amended contract and appears in `src/yagvi/canonical/schema.py` and `configs/canonical.yaml`. Version 2.0.0 supersedes the incompatible 1.0.0 single-shard representation; validators for 2.0.0 reject legacy single-file shard references.

## 2. Record types

Exactly four record types are defined:

- `signal_only`: at least one available physiological signal channel, `glucose_tracks` is empty, labels may be present, and context tracks may be empty or present.
- `signal_glucose`: at least one available physiological signal channel and at least one glucose track; labels and context tracks may also be present.
- `glucose_only`: at least one glucose track, no available channels, and no labels. Context tracks may be empty or present.
- `context_only`: `channels` and `glucose_tracks` are empty, `labels` is empty, and `context_tracks` is non-empty.

`context` and `activity` are not physiological signal channel modalities: context belongs in `context_tracks`, and activity labels/annotations belong in `labels` or `context_tracks`. The validator uses one explicit physiological-channel predicate based on the A2-backed signal modality set. An available channel with unresolved `unknown` modality cannot determine the record type and is rejected. No record may have none of the meaningful track types. CGMacros glucose/context therefore uses `glucose_only` with context represented as context tracks, or `context_only` when glucose is absent.

## 3. Global record identity

`record_id` is exactly `<dataset_id>:<subject_id>:<session_id>`. `dataset_id` is one of the IDs in `configs/dataset_registry.yaml` and is immutable after A3. Subject IDs are dataset-local opaque strings and must not be assumed comparable across datasets. Cross-dataset deduplication belongs to A7. Session IDs are dataset-local. If explicit session boundaries do not exist, A4 must assign session IDs deterministically from a stable property of the raw source. This specifies a future rule and does not implement A4.

## 4. BIDMC subject assumption

Each WFDB record is treated as one subject unless `Fix.txt` explicitly states otherwise. The available captured audit evidence identifies BIDMC `*_Fix.txt` documentation and reports unresolved distinct-person identity; it does not capture a contrary statement in `Fix.txt`. This is therefore a record-level operational assumption, not a claim that distinct-person identity is established. See `reports/gates/A2a.md`, `reports/audit/documentation_resolution.md`, and `src/yagvi/tools/a2a.py`'s captured `bidmc_csv/bidmc_<record>_Fix.txt` reference. A4 must retain that distinction.

## 5. Channel entry schema

Each entry in `channels` contains all fields below. Unknown or undocumented facts use JSON `null`; the literal string `unknown` is permitted only where retaining an audited source vocabulary is useful, and is never a substitute for a numeric value. `units_original` preserves the source description; `units_canonical` is a supported canonical symbol or `null` when the source unit is unresolved. A null placement/device means undocumented. `shard_ref` is a reference object or `null` under the availability rules in section 6.

| Field | Type | Meaning |
|---|---|---|
| `name` | non-empty string | Stable source channel name; do not silently rename ambiguous axes. |
| `dataset_source` | non-empty string | Source channel/header/column name or faithful source description. |
| `modality` | enum string | One of `ppg`, `ecg`, `acc`, `gyro`, `eda`, `resp`, `temp`, `contact`, `hr_derived`, `ibi`, `magnetometer`, `reference_hr`, `spo2`, `pressure`, `physiology_other`, `activity`, `context`, `unknown`. Additional values preserve audited channel categories or represent unresolved source semantics; `context`/`activity` are not signal modalities. |
| `rate_hz` | positive finite number or `null` | Declared native rate; never inferred from value ranges. |
| `rate_class` | enum string | `fixed`, `low_rate_summary`, `event_based`, or `unknown`. |
| `rate_depth_tag` | string or `null` | Audit evidence depth such as `header-derived`, `sampled(timestamp deltas)`, or `unknown`; preserves provenance of a rate claim. |
| `units_original` | string or `null` | Exact documented/source unit description, or null if absent. |
| `units_canonical` | canonical unit symbol or `null` | Harmonized unit under section 14; null is required when the source unit is unresolved. |
| `placement` | string or `null` | Documented placement only; null if unknown. |
| `device` | string or `null` | Documented device only; null if unknown. |
| `derived` | boolean | Whether the source/audit explicitly identifies the channel as derived. |
| `M_i` | integer exactly `0` or `1` | Session-level channel availability (section 6). Booleans are not accepted as integers here. |
| `shard_ref` | object or `null` | Under schema 2.0.0, one logical channel has one shard reference containing one or more ordered immutable shard groups. Its exact structure and invariants are defined below. |

The exact `shard_ref` object is:

```json
{
  "storage_format": "npy",
  "values_dtype": "<f8",
  "timestamps_dtype": null,
  "total_length": 10,
  "shards": [
    {
      "index": 0,
      "start": 0,
      "length": 6,
      "values_path": "shards/sub-01/ses-01/ppg/000000-values.npy",
      "timestamps_path": null,
      "nbytes": 176
    },
    {
      "index": 1,
      "start": 6,
      "length": 4,
      "values_path": "shards/sub-01/ses-01/ppg/000001-values.npy",
      "timestamps_path": null,
      "nbytes": 160
    }
  ]
}
```

The example byte counts are illustrative. The object contains exactly `storage_format`, `values_dtype`, `timestamps_dtype`, `total_length`, and `shards`. `storage_format` is exactly `npy`. `values_dtype` is one canonical dtype for all value shards in the logical track. `timestamps_dtype` is `<f8` when timestamps are present and null otherwise. `total_length` is positive and equals the sum of all shard lengths. `shards` is a non-empty list for an available track. Each shard object contains exactly `index`, `start`, `length`, `values_path`, `timestamps_path`, and `nbytes`. Indices are zero-based, contiguous, and ordered. `start` is the zero-based logical offset; the first is zero and each next start is the previous start plus its length. Lengths are positive. Values and timestamps in a group have the same one-dimensional length. Paths are unique within their respective value/timestamp roles, relative `.npy` paths under the dataset canonical root. `nbytes` is the exact sum of the on-disk sizes of that group's referenced `.npy` files, including NumPy headers. Paths and files are checked as described in section 18. A null timestamps path is allowed only where the track contract permits implicit native-rate timing.

The A3 dtype policy is frozen: continuous physiological values and numeric glucose values use little-endian float64 (`<f8`); POSIX timestamps use `<f8`; integer label and categorical/event codes use little-endian int64 (`<i8`); binary flags use NumPy bool (`|b1`); string categorical/event values use fixed-width NumPy Unicode (`<U<n>`), where `n` is the maximum Unicode code-point width for that logical track. The boolean channel representation applies to explicitly binary contact flags; other physiological signal channels use `<f8`. One values dtype is used throughout a logical track. Mixed types are not allowed. Integer labels remain integers, strings remain strings, and no category-code mapping is invented. The validator may inspect `.npy` headers for dtype, shape, and dimension without reading array values.

Rate consistency: `event_based` requires `rate_hz: null`; `fixed` and `low_rate_summary` require positive finite rates. A2 contains channels whose rate is genuinely unknown, so A3 explicitly permits `rate_class: unknown` with `rate_hz: null`. This is a necessary exception to a literal “null iff event-based” rule: forcing an unknown-rate channel into either event-based or a fabricated numeric rate would change the evidence. `unknown` does not mean event-based.

## 6. M_i semantics

`M_i = 0` means the modality/channel is entirely absent for that session and requires `shard_ref: null`. `M_i = 1` means the modality/channel exists for the session and requires a valid non-empty multi-shard reference whose total length is positive. `M_i = 1` does not guarantee continuity or quality. Per-window `M_i(t)` is not defined by A3; per-window availability belongs to downstream processing/A5 as specified by architecture review. Missing modalities are never represented by fake zero-valued signal arrays.

## 7. quality_tracks

`quality_tracks` is a JSON list and is empty (`[]`) in A3-created envelopes. This is a structural placeholder only. A3 validates the list container but does not define or validate its future entries. A5 owns quality-track production and defines its concrete representation as a versioned downstream extension. A3 defines no SQI thresholds, quality algorithms, handcrafted quality decisions, learned Q, or learned reliability. `M_i` means availability; quality means within-session signal quality; learned Q is a model/research output. No `quality_shard_ref` field is required by A3.

## 8. Label-track schema

Each `labels` entry contains exactly these fields: `name` (non-empty string), `units` (string or null), `cadence_hz` (positive finite number or null), `source` (non-empty string), `depth_tag` (string or null), and `shard_ref` (the section 5 multi-shard structure). A separate timestamp shard is optional and not required by the A3 label contract. WESAD retains raw integer label codes in `<i8`. `label_map` is optional metadata on the label-track entry and maps stringified integer codes to documented descriptions only when evidence exists. The A2 evidence says WESAD's integer-to-condition mapping is unknown; its label_map must therefore remain empty or absent until supported. `label_map` is metadata, not signal/label-array data. A4 must never convert WESAD label codes into strings in the data array.

## 9. PPG-DaLiA reference HR

Reference-HR cadence is **0.5 Hz**, one dataset-provided reference value per two-second window, with dataset-provided window-level semantics. It is represented as a label track whose `cadence_hz` is `0.5` and whose `source` documents the reference-HR/window semantics. A4 preserves the source representation faithfully. The A2 audit records unresolved window/shift detail and duration/timebase inconsistency (`reports/gates/A2c.md`); the A3 cadence statement does not resolve alignment details. A8 aligns to model windows.

## 10. Glucose-track schema

Each `glucose_tracks` entry contains: `source_type` (`cgm`, `fingerstick`, `lab`, or `unknown`), `device` (string or null), `units_original` (string or null), `units_canonical` (known symbol or null when unresolved), `cadence_description` (string or null), `timestamps_origin` (one of section 16's exact vocabulary), `non_numeric_events` (list of preserved event objects), and `shard_ref` (the section 5 multi-shard structure). Glucose values are numeric `<f8`; timestamps are `<f8` POSIX seconds, required in every shard group, and remain source truth. Each `non_numeric_events` entry contains exactly `source_index` (nonnegative zero-based integer source-row position), `timestamp_posix` (finite POSIX seconds), and `token` (the exact original non-empty string token). Events retain source order and are never coerced into NaN or inserted into the numeric glucose arrays. `source_index` preserves their order relative to the source stream. CGM lag is not corrected by A3 or A4; policy belongs to E1.

## 11. Context-track schema

Context tracks describe information that is neither a signal, label, nor glucose track, such as meal logs, activity annotations, and contextual event annotations. Each entry contains `name` (non-empty string), `source` (non-empty string), `timestamps_origin` (section 16 vocabulary), `shard_ref` (the section 5 multi-shard structure with timestamps required), and optional `metadata` object. Categorical text values use the frozen fixed-width Unicode dtype. Preserve source semantics and do not invent transformations.

## 12. Provenance

The provenance object has exactly these fields (no extensions in schema version `2.0.0`):

```yaml
provenance:
  audit_done_marker_hash: string
  raw_manifest_entry_hash: string
  adapter_version: string
  core_version: string
  schema_version: string
  git_commit: string
  seed: integer
  created_at: string
```

A3 defines this structure. A4 later fills adapter-generated provenance. Provenance is part of the canonical contract. The provenance schema version must equal the envelope schema version.

## 13. population_tags

`population_tags` is `list[str]`. Each string must be supported by documentation/audit citations retained in record metadata/provenance. Use an empty list when documentation does not establish a claim. Never infer population attributes from raw numerical values.

## 14. Unit harmonization

Canonical unit symbols are static and explicit. The source descriptions below are the documented forms found in `reports/audit/channel_dictionary.json` and `reports/audit/documentation_resolution.md`; unknown descriptions are retained but not converted. Conversion is multiplication by the listed factor. Identity is factor 1.0. Each supported mapping is linear and has its reciprocal as inverse; no value-dependent inference occurs.

| Category | Source unit | Target unit | Conversion factor |
|---|---|---|---:|
| acceleration | `m/s^2` | `m/s^2` | 1 |
| acceleration | `1/64 g (E4 info.txt)` | `m/s^2` | 9.80665 / 64 |
| angular velocity | `deg/s` | `deg/s` | 1 |
| temperature | `degrees Celsius (E4 info.txt)` | `degC` | 1 |
| temperature | `degrees Celsius` | `degC` | 1 |
| glucose | `mg/dL` | `mg/dL` | 1 |
| frequency | `Hz` | `Hz` | 1 |
| heart rate | `bpm, derived from BVP (E4 info.txt)` | `bpm` | 1 |
| electrodermal activity | `microsiemens (E4 info.txt)` | `uS` | 1 |
| voltage | `mV` | `mV` | 1 |
| time | `s` | `s` | 1 |

Canonical categories without a documented source conversion may preserve their source unit as an explicitly selected canonical symbol only when semantics are established (for example, `s`, `bpm`, `uS`, `mV`, `deg/s`). The audited `local magnetic-field unit` descriptions have no established SI unit and are unsupported. `activity code`, `undocumented`, and `not specified in local info.txt` are not convertible units. Unsupported conversions raise `UnitConversionError`; there are no external runtime lookups.

## 15. CGMacros glucose-unit issue

`reports/audit/unresolved_unknowns.md` and `reports/audit/documentation_resolution.md` leave CGMacros native glucose units/device unresolved. The available headers/audit say candidate glucose columns are present but no admissible captured documentation establishes their units. A3 explicitly defers this: do not infer units from values, set `units_original` and `units_canonical` to null when unknown, preserve the raw numeric/token representation and source column, and make no glucose conversion. The validator accepts null canonical glucose units only when original units are also unresolved; `convert` rejects unknown/unresolved units. No canonical glucose unit is fabricated for CGMacros.

## 16. Timestamp representation

Canonical timestamps are float64 POSIX seconds. The only allowed `timestamps_origin` values are exactly `absolute_utc`, `absolute_local_unverified`, and `derived:header_rate`. Never assume or infer a timezone, and never convert timezone-unknown timestamps to UTC. Date + Time combinations follow audit rule R11: identify both columns before timestamp-column choice, combine them, record the parsing format, and record timezone as `unspecified` unless documented. The parser format and timezone are adapter/audit metadata, not private canonical-record fields. Header-derived timestamps use `start_time + sample_index / rate_hz`. `start_time` retains its documented clock semantics; the formula does not grant UTC semantics.

## 17. Native-rate preservation

Resampling is prohibited in A3 and A4. Each channel is retained at its native rate. Resampling and anti-aliasing belong to A8. Canonicalization performs no hidden interpolation or resampling.

## 18. Storage and chunking

Canonical signal and track data are stored as fixed-shape NumPy `.npy` shard groups. An individual `.npy` file is immutable after finalization; `.npy` itself is not appendable. Collection-level appendability means creating additional immutable shard files, not appending to or rewriting an existing finalized file. The `nbytes` value for a shard group is the combined on-disk size of its `.npy` files, including NumPy headers. This combined size must be at most `MAX_SHARD_BYTES = 268435456` bytes (256 MiB) by default. The setting is in `configs/canonical.yaml` with scope `grouped_npy_files_including_headers`. NumPy memory mapping (`mmap_mode="r"`) enables bounded slice reads without loading a shard into RAM. A later PyTorch Dataset/DataLoader can consume memory-mapped slices; PyTorch was not installed or exercised in A3. NumPy is already a project dependency (environment version 2.5.2); Zarr and HDF5/h5py are absent, so no dependency is added.

Canonical data root: `data/canonical/<dataset_id>/`. Shards are stored under `data/canonical/<dataset_id>/shards/<subject_id>/<session_id>/<channel-or-track>/<six-digit-index>-<array-role>.npy`. A shard group contains the values file and its timestamp file when required; its `nbytes` is their combined actual file size including headers. Every group must fit under the configured 256 MiB cap. The shard-reference JSON structure and contiguous index/offset rules are defined in section 5. Shard paths are relative to the configured dataset root; glucose, context, and event-based channels require timestamps, while labels and fixed-rate signals may omit them. Metadata envelope path is exactly `data/canonical/<dataset_id>/<record_id>.json`; colons in record_id are preserved in the Linux filename. The validator resolves refs under `configs/paths.yaml`'s canonical root and dataset ID. Tests may set `YAGVI_CANONICAL_DATASET_ROOT` to an explicit fixture root. A3 defines the contract only. A4 owns streaming writes, rotation, atomic finalization, size-limit enforcement, and the rule never to rewrite finalized shards. A3 validates synthetic files and the declared grouped-size contract; it does not implement a production writer or real-data rotation.

## 19. Transformations allowed in A3

Only: defining unit-conversion rules; defining the canonical schema and schema version; defining shard format; creating synthetic fixture shards; defining provenance structure; and creating hand-built synthetic fixtures. No real dataset transformation is allowed.

## 20. Transformations deferred

- Resampling → A8
- Anti-aliasing → A8
- Filtering → A5 or later
- SQI/quality scoring → A5
- Synchronization → A6
- Split assignment → A7
- Windowing → A8
- Normalization → A8/A9
- CGM lag correction → E1
- Timezone conversion from unknown/local to UTC → never

## 21. Memory constraint

This is a schema invariant. The validator operates on metadata envelopes, may use filesystem stat calls, and may read `.npy` headers for dtype/shape validation. It must never load array values or full signal arrays. Shard access is chunked/memory-mapped. No operation in A3 may require loading an entire dataset into RAM. The design respects the project's 8 GB RAM environment.

## A3 consistency resolutions and carried unknowns

The A2 unknowns marked as needed before A3 are addressed explicitly rather than silently erased:

- WESAD label-code mapping remains unknown; raw integers are retained and label_map stays empty/absent. This is safe because A3 defines representation, not label meaning.
- PPG-DaLiA ECG/accelerometer units and exact placement remain unknown; preserve source names and null unsupported metadata. Reference-HR's required interface cadence is 0.5 Hz, while A2's source-window/shift alignment remains unknown for A8.
- MHEALTH's repeated left-ankle magnetometer axis label remains ambiguous; preserve source labels without assigning an axis.
- CGMacros glucose native units/device and auxiliary-table semantics remain unknown; no unit conversion or unsupported feature interpretation is allowed.
- D1NAMO glucose units/device/timezone remain unknown; preserve source values/timestamps and leave unresolved metadata null.
- Population unknowns remain empty `population_tags`.

Consistency choices: `quality_tracks` is an empty list placeholder; A5 defines future entries as a versioned downstream extension. Every available logical channel/track has one multi-shard `shard_ref` using the frozen dtype and byte-accounting rules. Track timestamp origins use only the three frozen tokens in section 16. Record type uses the explicit signal-channel predicate and the track invariants in section 2. Unknown rates have their own `unknown` class, explicitly relaxing a literal event-only null-rate equivalence to preserve A2 evidence. Unknown unit claims are null, not a pseudo-unit. Schema version `2.0.0` is locked and rejects v1.0.0 single-file references. The public validator uses the configured canonical dataset root; canonical records do not carry private path helper fields.
