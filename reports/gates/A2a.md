# Phase A2a — Audit framework + BIDMC + MHEALTH

## Status: PASS-WITH-CONDITIONS

The A2a framework, requested dataset audits, persistence behavior, and test suite pass. Conditions remain for the BIDMC CSV/WFDB rate discrepancy, MHEALTH's missing timestamps, and the demographic detail intentionally not decoded from BIDMC Fix documents.

## Repository state

- Branch: `main`.
- HEAD remains baseline `d47c7ec` (`feat: establish dataset registry and access policy`).
- No commit or push was made.
- The worktree contains the inherited, uncommitted A2 attempt plus A2a changes. `requirements.txt`, `configs/audit.yaml`, `reports/gates/A2.md`, `src/yagvi/tools/raw_audit.py`, and `tests/test_raw_audit.py` were already part of that failed A2 work. A2a did not overwrite the requirements file or discard that work. The existing audit config values were preserved and A2a settings were added.

## Retained and replaced

Retained: the A0 configured paths, raw guard, raw manifest and verifier, A1 dataset registry and loader, provenance helper, and the existing raw-audit scanner functions and tests as legacy/reference material. The failed aggregate `raw_audit run` command is now disabled so it cannot accidentally launch the all-dataset scan. Its helpers are not used by the A2a runner.

Replaced for A2a: all-dataset `pool.map` collection and the exhaustive per-row scanner. The new `yagvi.tools.a2a` path is restricted to BIDMC and MHEALTH, streams each compressed signal member once in fixed-size chunks, counts newline bytes exactly, parses only seeded selected chunks through NumPy, and records sampled statistics separately from exact and header-derived values. Separate Date and Time fields are detected before timestamp selection and combined. A dataset result and its done-marker are atomically persisted as each worker completes; valid manifest/code markers are reused on rerun. Dataset/archive failures are recorded and isolated. The configured worker count is `1` for this run.

## Files created or modified

- `docs/audit_rules.md` — the requested audit rules, written verbatim.
- `configs/audit.yaml` — preserved inherited A2 settings plus A2a chunk, sampling, worker, and projection settings.
- `src/yagvi/tools/a2a.py` — scoped audit framework, sampled stream scanner, runtime projection, as-completed persistence, resume, fault isolation, and progress heartbeat.
- `src/yagvi/tools/provenance_stamp.py` — provenance sidecar CLI.
- `src/yagvi/tools/raw_audit.py` — legacy aggregate CLI disabled; existing functions retained.
- `tests/test_a2a.py` — A2a contract tests.
- `reports/audit/BIDMC.md`, `reports/audit/BIDMC.json`, and a valid done-marker.
- `reports/audit/MHEALTH.md`, `reports/audit/MHEALTH.json`, and a valid done-marker.
- `reports/audit/timing_A2a.md`.
- This gate report.

Dataset reports, timing report, done-marker sidecars, and this gate have provenance sidecars. Audit JSON and Markdown are stable across reruns; provenance timestamps are intentionally separate.

## Coverage and measured results

| Dataset | Exact local path | Raw inventory | Archive inventory | Subjects / recordings | Unique hours | Rates and labels |
|---|---|---|---|---|---|---|
| BIDMC | `BDIMC` | `{value: 1, depth: exact}` archive, `{value: 217902224, depth: exact}` bytes | `{value: 484, depth: exact}` members; `{value: 217807814, depth: exact}` uncompressed bytes; `{value: 159, depth: exact}` CSV streams | `{value: 53, depth: exact}` recording IDs. Unique person count and sessions per person are unknown. | Signals `{value: 7.0667, depth: sampled(first/last timestamps)}` hours; Numerics `{value: 7.0667, depth: sampled(first/last timestamps)}` hours. | WFDB headers declare signal streams at `{value: 125, depth: header-derived}` Hz and numerics at `{value: 1, depth: header-derived}` Hz. CSV timestamps sampled at `{value: 100, depth: sampled(timestamp rows)}` Hz for Signals and `{value: 1, depth: sampled(timestamp rows)}` Hz for Numerics. HR, SpO2, and respiration headers are present. No sleep-stage label was found in inspected CSV/WFDB headers. |
| MHEALTH | `mhealth` | `{value: 1, depth: exact}` archive, `{value: 75567983, depth: exact}` bytes | `{value: 11, depth: exact}` members; `{value: 226819627, depth: exact}` uncompressed bytes; `{value: 10, depth: exact}` subject logs | `{value: 10, depth: exact}` subjects/log recordings; one log per subject. | `{value: 6.7541, depth: header-derived}` hours across the synchronized wearable sample streams. | README rate `{value: 50, depth: header-derived}` Hz; logs contain no timestamps, so it could not be empirically checked. Activity labels are in column 24. No sleep-stage label was found in the cited README/log structure. |

BIDMC member formats counted from the archive index: `{value: 159, depth: exact}` CSV, `{value: 106, depth: exact}` `.hea`, `{value: 106, depth: exact}` `.dat`, `{value: 53, depth: exact}` `.breath`, `{value: 54, depth: exact}` `.txt`, `{value: 5, depth: exact}` extensionless members, and `{value: 1, depth: exact}` MAT. MHEALTH contains `{value: 10, depth: exact}` `.log` and `{value: 1, depth: exact}` README text member. The logs contain `{value: 1215745, depth: exact}` total rows. BIDMC CSV files contain `{value: 3212941, depth: exact}` total data rows.

BIDMC channels and units came from local WFDB `.hea` headers and CSV headers. The sampled CSV `Time [s]` is relative seconds and its timezone is unspecified. MHEALTH channels/units and the documented `{value: 50, depth: header-derived}` Hz rate are cited to `MHEALTHDATASET/README.txt`; subject logs have no header row. The README repeats column `{value: 13, depth: exact}` for two left-ankle magnetometer axes, so columns `{value: 12, depth: exact}` through `{value: 14, depth: exact}` remain axis-unresolved. No axis was silently reassigned.

Sleep-stage result: neither dataset provides a usable sleep-stage label in this audit. BIDMC evidence inspected: `bidmc_csv/bidmc_<record>_{Signals,Numerics,Breaths}.csv` headers and WFDB `.hea` signal headers. MHEALTH evidence: `MHEALTHDATASET/README.txt` label/column descriptions and `MHEALTHDATASET/mHealth_subject<SUBJECT_ID>.log` structure. MHEALTH documents activity labels, not sleep labels.

Raw high-rate signal evidence: BIDMC contains WFDB `.dat` waveform members with `.hea` metadata for PLETH, ECG leads, respiration, and other signals; the waveform samples themselves were not decoded. MHEALTH subject logs contain sampled sensor values for chest ECG and accelerometer/gyroscope/magnetometer channels at the documented rate. HR, SpO2, and activity label availability are distinguished in the dataset JSON reports; no absent modality is represented as a zero signal.

## Timing and runtime projection

The configured stop threshold is `{value: 1200, depth: exact}` seconds. Before continuing each archive, the runner fully streams the largest eligible member once, parses only selected chunks, and projects the remaining member bytes using that member's measured end-to-end throughput.

- BIDMC projection: `{value: 16.1487, depth: exact}` seconds from `{value: 3583173, depth: exact}` bytes streamed in `{value: 0.377383, depth: exact}` seconds (`{value: 9.4948, depth: exact}` MB/s). Observed dataset audit time: `{value: 15.8464, depth: exact}` seconds.
- MHEALTH projection: `{value: 3.2215, depth: exact}` seconds from `{value: 30019680, depth: exact}` bytes streamed in `{value: 0.426377, depth: exact}` seconds (`{value: 70.4065, depth: exact}` MB/s). Observed dataset audit time: `{value: 3.5318, depth: exact}` seconds.
- Combined one-pass CSV decompression, exact newline counting, and sampled NumPy parsing: BIDMC `{value: 153328190, depth: exact}` uncompressed CSV bytes in `{value: 15.789161, depth: exact}` seconds (`{value: 9.711, depth: exact}` MB/s); MHEALTH `{value: 226814430, depth: exact}` uncompressed log bytes in `{value: 3.527519, depth: exact}` seconds (`{value: 64.299, depth: exact}` MB/s).
- BIDMC WFDB header parsing: `{value: 60524, depth: exact}` bytes in `{value: 0.005801, depth: exact}` seconds (`{value: 10.433, depth: exact}` MB/s). ZIP central-directory listing is timed separately; byte throughput is not applicable to directory metadata.
- Worker count: `{value: 1, depth: exact}`. A sequential-versus-parallel comparison was not performed, so a parallelism effect is not claimed.

Detailed stage/type timing is in `reports/audit/timing_A2a.md`.

## Tests and required behaviors

- `PYTHONPATH=src pytest -q` — PASS: `{value: 25, depth: exact}` tests and `{value: 34, depth: exact}` subtests passed.
- `python -m py_compile src/yagvi/tools/a2a.py src/yagvi/tools/provenance_stamp.py` — PASS.
- Determinism: real BIDMC and MHEALTH JSON/Markdown outputs were hashed, the runner was invoked again, both datasets were skipped using valid done-markers, and all `{value: 4, depth: exact}` output hashes remained byte-identical. Fixture sampled-member output also passed byte-determinism testing.
- Resumability/interruption: a fixture completed one dataset, recorded an interrupted second dataset, then reran; the completed dataset was skipped and the interrupted dataset retried.
- Atomic write: simulated serialization failure left no partial report or temporary file.
- Fault isolation: a fixture interruption was written with a traceback while the successful fixture dataset remained persisted.
- Date/Time: a fixture crossing midnight combined separate fields, recorded `%Y-%m-%d %H:%M:%S`, and verified monotonic timestamps.
- Compressed-member behavior: fixture newline count equaled the exact data row count; sampled fields were tagged; instrumentation observed one member open/decompression pass.
- Provenance CLI: `python -m yagvi.tools.provenance_stamp ...` created a sidecar with input hashes, config hash, commit, seed, timestamp, and tool versions.
- Legacy safety: invoking `python -m yagvi.tools.raw_audit run` now exits with an error instead of launching the failed aggregate scan.

## Raw verification

- Before audit: `PYTHONPATH=src python -m yagvi.tools.raw_manifest verify` — PASS, `ok: true`.
- After audit and tests: same command — PASS, `ok: true`, `added=[]`, `removed=[]`, `changed=[]`.
- No file under `data/raw` was written, moved, renamed, deleted, or modified.

## Deviations and open issues

- BIDMC CSV Signals timestamps sample to `{value: 100, depth: sampled(timestamp rows)}` Hz while associated WFDB waveform headers declare `{value: 125, depth: header-derived}` Hz. They are reported separately; their relationship is unresolved.
- MHEALTH has no timestamps, so empirical verification of its README-declared `{value: 50, depth: header-derived}` Hz rate is impossible in this phase.
- BIDMC subject/person count and sessions per person remain unknown; `{value: 53, depth: exact}` recording IDs are not treated as distinct people.
- BIDMC `.dat` waveform samples and the contents of `*_Fix.txt` documentation were not decoded. Header-comment demographic field names are reported; individual demographic values are not.
- The A2a runner uses one configured worker. Parallelism impact is unmeasured.
- No datasets outside BIDMC and MHEALTH were audited. No A2b or later phase was started.

## Final gate decision

**PASS-WITH-CONDITIONS.** The A2a scope, audit outputs, persistence/resume framework, tests, determinism check, and raw integrity checks pass. The conditions above are unresolved source-data interpretation limits and are explicitly recorded rather than guessed. Stop here; do not start A2b.
