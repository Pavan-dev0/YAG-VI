# A2e gate — D1NAMO

**Result: PASS.** The corrected A2e D1NAMO run passed the measurement and R4 gates. A2f and A2g remain unstarted.

## What was fixed

- Corrected the pilot/member path key and retain each pilot result for the accepted audit. The same archive and member handles feed the central-directory inventory and each member scan.
- Replaced the historical fixed pilot throughput with a current-run pilot throughput measurement. The projection is computed before the full scan and stops the run if it exceeds the configured limit.
- Fixed vectorized parsing for the observed wearable `Time` values. They use `DD/MM/YYYY HH:MM:SS.mmm`; date order is checked against the session-folder date. Glucose `Date` and `Time` fields are selected and combined before other timestamp columns, including both minute- and second-resolution formats.
- Added sampled glucose duplicate, gap, non-numeric-token and per-measurement-type cadence metrics in the member pass. The overlap CSV now has participant, subset and total rows.

## R4 and member-open evidence

- Scanned {value: 873, depth: exact} CSV members across {value: 6, depth: exact} ZIP archives. Each member’s open counter is {value: 1, depth: exact} for all {value: 873, depth: exact} members; count histogram: `{1: 873}`.
- The {value: 6, depth: exact} current-run pilot streams were reused in the accepted result. `pilot_members_reused` and the complete per-member `member_open_counts` map are in `reports/audit/D1NAMO.json`.
- `decompression_passes` is {value: 1, depth: exact} per member. No archive was extracted. Images and documentation were inventoried/count-only and not decoded.

## Timestamp and rate findings

The corrected regression-fit estimates cover all {value: 131, depth: exact} files of each raw waveform type. Values below are observed per-file ranges; sample-depth tags are pooled per stream and per-file values are retained in JSON.

| Raw waveform stream | Sampled regression-fit rate range | Files | Timestamp resolution |
|---|---|---:|---:|
| ECG | {value: 249.999976–250.000003 Hz, depth: sampled(518/38741)} | {value: 131, depth: exact} | {value: 0.001 s, depth: sampled(518/38741)} |
| Accelerometer | {value: 100.000000–100.000007 Hz, depth: sampled(518/20879)} | {value: 131, depth: exact} | {value: 0.001 s, depth: sampled(518/20879)} |
| Respiration | {value: 25.000000–25.000001 Hz, depth: sampled(511/4346)} | {value: 131, depth: exact} | {value: 0.001 s, depth: sampled(511/4346)} |

- Timestamp strings with fractional seconds are quantized at {value: 0.001 s, depth: sampled(4/4)} resolution. The parse format and resolution are recorded per file. Glucose parse formats are `%Y-%m-%d %H:%M, %Y-%m-%d %H:%M:%S`; both separate date/time columns and midnight crossing have fixture coverage.
- Time zone is **unspecified**. No timestamp was shifted, converted to another zone, or aligned. Documentation comparison for native rates, units, device model and placement remains unknown because R4 requires documentation members to be listed/count-only.
- Session-folder boundaries, session counts per participant, glucose first/last timestamps, per-file row counts, columns, ranges, NaN fractions and sampled gap observations are in the D1NAMO JSON. Sampled annotation type values contained no sleep label; dataset-wide sleep-label presence remains unknown because documentation contents were not decoded.

## Glucose and waveform overlap/data-bearing hours

Interval overlap is labeled **upper bound; ignores internal gaps; naive local clock**. Data-bearing hours use exact row counts divided by the sampled verified rate and describe each whole waveform stream; they do not locate rows within the glucose interval. All {value: 29, depth: exact} participants with glucose have {value: 3, depth: exact} non-null participant rows; the CSV also contains subset and total aggregates.

| Subset | Stream | Interval overlap hours | Data-bearing hours: exact rows / verified rate |
|---|---|---:|---:|
| diabetes_subset | ECG | {value: 637.027416, depth: sampled(182/11236)} | {value: 450.714723, depth: sampled(182/11236)} |
| diabetes_subset | Accelerometer | {value: 637.027406, depth: sampled(182/6058)} | {value: 450.714722, depth: sampled(182/6058)} |
| diabetes_subset | Respiration | {value: 637.027356, depth: sampled(179/1268)} | {value: 450.714723, depth: sampled(179/1268)} |
| healthy_subset | ECG | {value: 1643.993787, depth: sampled(336/27505)} | {value: 1103.581388, depth: sampled(336/27505)} |
| healthy_subset | Accelerometer | {value: 1643.993778, depth: sampled(336/14821)} | {value: 1103.581389, depth: sampled(336/14821)} |
| healthy_subset | Respiration | {value: 1643.993737, depth: sampled(332/3078)} | {value: 1103.581389, depth: sampled(332/3078)} |
| all_participants | ECG | {value: 2281.021203, depth: sampled(518/38741)} | {value: 1554.296111, depth: sampled(518/38741)} |
| all_participants | Accelerometer | {value: 2281.021185, depth: sampled(518/20879)} | {value: 1554.296111, depth: sampled(518/20879)} |
| all_participants | Respiration | {value: 2281.021093, depth: sampled(511/4346)} | {value: 1554.296112, depth: sampled(511/4346)} |

Glucose measurement labels/counts are `cgm` {value: 8055, depth: sampled(29/29)} and `manual` {value: 166, depth: sampled(29/29)}. Sampled totals across glucose files: duplicate timestamps {value: 4, depth: sampled(29/29)}; sampled gaps {value: 151, depth: sampled(29/29)}; non-numeric glucose tokens {value: 1, depth: sampled(29/29)}. Cadence by `cgm` and `manual` is retained per participant file in JSON. Original units are not stated in sampled headers; values were not converted.

## Runtime projection versus actual

- Current-run pilot throughput: {value: 223.190 MB/s, depth: exact}.
- Projected runtime: {value: 304.637 seconds, depth: exact} against limit {value: 1200, depth: exact}.
- Actual audit elapsed: {value: 357.051 seconds, depth: exact}. Archives were processed sequentially with configured worker count {value: 1, depth: exact}. See [timing report](../audit/timing_A2e.md).

## Tests, raw verification and remaining conditions

- `pytest -q`: **{value: 61, depth: exact} passed; {value: 38, depth: exact} subtests passed**. Fixtures cover single-open counting, quote-aware parsing, non-signal image handling, date/time midnight crossing, observed timestamp-format/rate parsing, quantized-rate fixtures, glucose type separation and quality metrics, overlap/data-bearing gap calculations, determinism, resumability and fault isolation.
- `git diff --check`: passed.
- `verify_raw` before and after the final scan: passed both times; added paths `[]`, removed paths `[]`, changed paths `[]`.
- The valid D1NAMO done-marker contains the current dataset raw-manifest hash and audit-code version `a2e-d1namo-sparse-2`. BIG IDEAs Task 0 artifacts were not rewritten during this remediation; the completed addendum remains at [BIG IDEAs report](../audit/BIG_IDEAs.md) and [overlap CSV](../audit/BIG_IDEAs_glucose_waveform_overlap.csv).
- Remaining unknowns are limited to claims that would require decoding documentation members (device/placement, units, population wording, rate comparison and dataset-wide sleep-label status); they are left unknown to comply with R4. Interval overlap remains an upper bound as labeled. These limitations do not invalidate the measured scan or its gate.
- No raw file was modified. No commit or push was made. A2f and A2g were not started.

## Exact git status

```text
 M configs/audit.yaml
 M reports/audit/BIG_IDEAs.done.json
 M reports/audit/BIG_IDEAs.done.json.provenance.json
 M reports/audit/BIG_IDEAs.json
 M reports/audit/BIG_IDEAs.json.provenance.json
 M reports/audit/BIG_IDEAs.md
 M reports/audit/BIG_IDEAs.md.provenance.json
 M reports/audit/BIG_IDEAs_glucose_waveform_overlap.csv
 M reports/audit/BIG_IDEAs_glucose_waveform_overlap.csv.provenance.json
 M src/yagvi/tools/a2a.py
 M tests/test_a2a.py
?? TODo/
?? reports/audit/A2e.heartbeat.json
?? reports/audit/D1NAMO.done.json
?? reports/audit/D1NAMO.json
?? reports/audit/D1NAMO.json.provenance.json
?? reports/audit/D1NAMO.md
?? reports/audit/D1NAMO.md.provenance.json
?? reports/audit/D1NAMO_glucose_waveform_overlap.csv
?? reports/audit/D1NAMO_glucose_waveform_overlap.csv.provenance.json
?? reports/audit/timing_A2e.md
?? reports/audit/timing_A2e.md.provenance.json
?? reports/gates/A2e.md
?? reports/gates/A2e.md.provenance.json
?? src/yagvi/tools/a2e.py
?? tests/test_a2e.py
```

## BIG IDEAs Task 0

Computed only from exact stored row counts and the stored sampled-verified rates. Interval overlaps retain their stored values and are labeled **upper bound; ignores internal gaps; naive local clock**. The new field is **data-bearing hours: exact rows / verified rate**. Difference is interval-overlap hours minus the whole-stream data-bearing hours; stored counts do not localize rows within the overlap interval.

| Stream | Interval overlap hours | Data-bearing hours | Difference | Depth of data-bearing/difference |
|---|---:|---:|---:|---|
| BVP | {value: 2968.331988, depth: exact} | {value: 2607.200091, depth: sampled(64/19601)} | {value: 361.131897, depth: sampled(64/19601)} | sampled(64/19601) |
| ACC | {value: 2968.331910, depth: exact} | {value: 2607.200313, depth: sampled(64/12543)} | {value: 361.131597, depth: sampled(64/12543)} | sampled(64/12543) |
| EDA | {value: 2968.331250, depth: exact} | {value: 2607.187500, depth: sampled(64/1324)} | {value: 361.143750, depth: sampled(64/1324)} | sampled(64/1324) |
| TEMP | {value: 2968.331111, depth: exact} | {value: 2607.172222, depth: sampled(64/1116)} | {value: 361.158889, depth: sampled(64/1116)} | sampled(64/1116) |

The per-participant values are in `reports/audit/BIG_IDEAs_glucose_waveform_overlap.csv` and the JSON. The scope caveat above applies to each reported difference.

## Standing rules (from `docs/audit_rules.md`)

R1. Two passes.

STRUCTURAL:
- file inventory
- archive member listing from the ZIP central directory or TAR index without extraction
- header parsing for rates, channel names, units and durations
- WFDB .hea
- EDF headers
- CSV header
- documentation files
- label and column inventory including any sleep-related columns

SAMPLED:
- a seeded sample of chunks per recording to verify:
  - sampling rate from timestamp deltas
  - value ranges
  - NaN fraction
  - gaps

Exhaustive flatline, dropout and anomaly scanning is NOT done here; it belongs to phase A5.

R2. Depth tags.

Every number in every report must be tagged as exactly one of:
- exact
- header-derived
- sampled(<fraction>)
- unknown

Never present a sampled number as exact.

R3. Compressed members cannot be randomly accessed.

For a compressed CSV member (ZIP deflate, gzip):
- perform ONE streaming decompression
- read fixed-size byte chunks
- count newlines at byte level for an exact row count
- detect quote characters during that pass. For quoted CSVs at or below the configured small-file limit, fully parse with the quote-aware CSV parser and report logical data records. For larger quoted CSVs, report the physical-line count with the explicit depth tag `exact for physical lines; logical record count sampled`.
- fully parse only:
  - the first chunk
  - a seeded set of other chunks
  - the last chunk, maintained using a rolling buffer
- skip parsing for all other chunks

The configurable `a2a.small_quoted_csv_max_bytes` value defaults to 16 MiB. A physical-line count is never described as an exact logical CSV record count when quoted fields may contain embedded newlines.

For uncompressed files on disk, seek to the sampled chunk offsets instead.

R4. One open per file.

Feed one stream to every consumer.

For example, one pass may produce both general statistics and glucose-specific statistics.

Never reopen or re-decompress an archive or member per question.

Never extract archives to disk.

Non-signal files such as images and documents are listed and counted only; never decode.

R5. Vectorized parsing only.

Use chunked pandas, pyarrow, or numpy.

No per-row Python loops over signal data.

Pickle files may be loaded one at a time, only after verify_raw passes.

R6. Persist per dataset atomically.

As each dataset finishes:
- write its report to a temporary file
- atomically rename it into place
- write a done-marker containing:
  - the raw-manifest hash of that dataset's files
  - the audit-code version

On rerun, skip datasets with a valid done-marker.

Use as-completed scheduling.

Never use a collect-all completion barrier.

R7. Fault isolation.

If a dataset or archive fails:
- record status "failed"
- record the traceback in its report
- continue with the other datasets

One failure must never block persistence of the others.

R8. Progress.

Every 30 seconds log:
- files done
- files total
- MB/s
- elapsed time
- ETA

Also update a heartbeat file.

R9. Runtime projection.

Before auditing a dataset:
- measure throughput on a small sample
- project total runtime

If projected runtime exceeds 20 minutes:
STOP and report:
- measured throughput
- projected runtime
- proposed reduction

Do not proceed into a long-running audit without an acceptable projection.

R10. Workers.

Dataset-level parallelism is allowed because results are persisted per dataset.

Within a dataset, process archives sequentially.

Make worker count a configuration value.

Record timing so the effect of worker count can be judged.

Do not assume maximum CPU-thread utilization is optimal.

R11. Timestamps.

Detect separate Date and Time columns BEFORE choosing a timestamp column.

Combine them into one timestamp.

Record the parse format.

Record the time zone as "unspecified" unless the dataset documents it.

Never assume the local time zone.

Add a test fixture that crosses midnight.

R12. Determinism.

Use:
- sorted file lists
- seeded sampling
- seed derived from dataset id and file name
- stable JSON key order

## A2e prompt (as supplied)

PHASE: A2e — D1NAMO
Read docs/audit_rules.md and follow it.

TASK 0 (small addendum to A2d; no new raw reading)
In the BIG IDEAs glucose-waveform overlap table, add for every participant the DATA-BEARING hours of each waveform stream, computed from the exact row counts already stored and the verified rate: BVP rows / 64 / 3600, ACC rows / 32 / 3600, EDA rows / 4 / 3600, TEMP rows / 4 / 3600. Show them beside the interval-overlap hours already reported, and report the difference per participant and in total. The difference is time inside the interval for which no data exists.
Keep the existing interval-overlap numbers but label them "upper bound; ignores internal gaps; naive local clock". Label the new column "data-bearing hours: exact rows / verified rate". If the stored audit JSON lacks the row counts, stop and report; do not re-read the raw files.
Re-stamp the BIG IDEAs report and update its done-marker.

CONTEXT
D1NAMO is distributed as several large ZIP archives (the first A2 attempt found six). That attempt was too slow on its sensor archive (235 CSV members, about 1.08 GB compressed) because every row was parsed in Python. Under rules R3 and R4 this must be one streaming decompression per CSV member with sparse parsing. Do not assume the contents; measure them.

ARCHIVES
1. Inventory every archive from the zip central directory: name, member count by type, uncompressed size. Map each archive to its role (for example sensor data versus pictures, diabetes versus healthy subset) from file and folder names and documentation, citing the evidence.
2. Images and other non-signal files: list and count only; never decode. Never extract any archive to disk.

MEASURE
3. Participants: exact counts per subset, identifiers, sessions per participant, session start and end.
4. Wearable device and sensor placement as documented. If undocumented, say so.
5. For every distinct sensor file type: columns, units, native sampling rate (use the corrected regression-fit estimator on sampled chunks AND compare with the documentation), exact row counts, recording hours per participant and in total, timestamp format and resolution. Report any file whose timestamps are quantized.
6. Classify each file type as raw waveform or derived summary.
7. Glucose: which participants have glucose; file layout; separate Date and Time fields handled per rule R11 (include midnight crossing); measurement types if distinguishable (continuous sensor versus fingerstick, glucometer or manual entry); original units recorded, never converted; cadence per type; counts; value range; gaps; duplicate timestamps; any non-numeric tokens; first and last glucose time per participant.
8. Food and annotation files: file types, fields, how images relate to timestamps (structure only), counts per participant.
9. Sleep labels: present or absent, citing evidence.
10. Population: report only what the dataset's own documents state, citing the file. Do not infer.
11. Time conventions per stream. Flag any difference between sensor timestamps and glucose timestamps. Do not convert, shift or align.
12. Glucose-paired waveform hours: per participant, the interval overlap between glucose and each raw waveform stream, AND the data-bearing hours of each stream (exact rows / verified rate). Tag interval overlap "upper bound; ignores internal gaps; naive clock if no timezone is documented". Report per participant, per subset and in total.
13. Missing segments and anomalies from the sampled pass only.

PERFORMANCE
Per-archive and per-member progress logging, heartbeat, fault isolation per member and per archive, and the 20-minute projection rule based on a pilot of a few members. If the pilot projects over 20 minutes, stop and report the projection.

OUTPUTS
reports/audit/D1NAMO.md and .json with a done-marker; reports/audit/D1NAMO_glucose_waveform_overlap.csv; reports/audit/timing_A2e.md; updated BIG IDEAs report and overlap CSV; tests.

TESTS (fixtures)
- Task 0: data-bearing hours equal rows / rate on a hand-built participant; the interval-versus-data difference is reported
- separate Date and Time fields crossing midnight give a monotonic combined timestamp
- millisecond-quantized timestamps at three different rates are recovered by the estimator
- a ZIP with mixed member types: images counted and not decoded; CSV members parsed sparsely
- glucose file with two measurement types: kept separate and counted
- overlap versus data-bearing hours on a fixture that contains a gap
- determinism (run twice, identical output); resumability; fault isolation
- verify_raw passes before and after; no file under raw_root changed

STOP: write reports/gates/A2e.md and stop. Do not start A2f.
STOP after the A2e gate report.
