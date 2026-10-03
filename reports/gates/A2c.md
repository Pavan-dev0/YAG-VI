# A2c gate — PPG-DaLiA and WESAD

**Status: PASS-WITH-CONDITIONS**

## Work completed

Implemented the A2c-only pickle/MAT audit in `src/yagvi/tools/a2c.py`, reusing the A2a/A2b atomic persistence, provenance, manifest hashing, deterministic sampling, done-marker, heartbeat, and progress patterns. MAT structure is inspected before loading; each WESAD pickle member is loaded, sampled, summarized, and released before the next member. No raw file was modified, extracted, normalized, interpolated, or imputed.

Raw-manifest coverage at the registry paths:

- PPG-DaLiA: **8 files (exact)**, **385,238,245 bytes (exact)** at `ppg-dalia/`.
- WESAD: **1 ZIP file (exact)**, **2,612,988,288 bytes (exact)** at `WSEAD/`.

## PPG-DaLiA findings

- **15 subjects (exact)**; **5–8 task recordings per subject (exact)** across the eight local MAT files.
- MAT fields and embedded channel rates (**header-derived**): PPG **64 Hz**, ECG **700 Hz**, `acc_ppg_site` **32 Hz**, wrist EDA **4 Hz**, wrist temperature **4 Hz**, and reference HR **0.5 Hz**.
- Wrist placement is explicit for PPG/EDA/temperature fields; `acc_ppg_site` is tied to the PPG site but its physical site is not explicitly documented. ECG placement is not explicitly stated in the inspected fields.
- The `fix.activity` field contains activity names; `ref.param.hr` contains HR values with units bpm. No SpO2, respiration, affect/stress, sleep-stage, or glucose field was observed.
- Demographic fields are present per subject, with units stored in `fix.units`; no cohort population description or units for physiological channels was found locally.
- Waveform channels imply approximately **26.22 hours per modality (header-derived)** in aggregate. Reference HR sample counts and stored rate imply **283.17 hours (header-derived)**; for the first inspected recording the HR duration is **9,206 seconds** versus ECG **889.00 seconds (header-derived)**. No timestamps resolve this mismatch, so reference HR is not treated as aligned supervision.

## WESAD findings

- **15 subjects (exact)** with **one session per subject (exact)**, each represented by a subject pickle in the ZIP.
- Chest streams and rates (**header-derived**): ACC, ECG, EDA, EMG, respiration, and temperature, each **700 Hz** from that subject's RespiBAN header.
- Wrist pickle streams and rates (**header-derived**): ACC **32 Hz**, BVP **64 Hz**, EDA **4 Hz**, and TEMP **4 Hz**, read from the subject-specific E4 CSV headers. E4 `HR.csv` is also present, BVP-derived, **1 Hz**, and in bpm; `IBI.csv` is event-based, measured in seconds, and has no fixed sampling rate.
- E4 documentation gives temperature in °C, EDA in µS, accelerometry in 1/64 g, HR in bpm, and IBI in seconds. Physical units for chest channels and BVP are not stated in the inspected local metadata.
- The pickle contains integer labels **0–7 (exact code inventory)**. Local questionnaires describe Base/Fun/Medi/TSST periods and PANAS/STAI questionnaires, but no inspected local file maps each integer code to a named condition. No SpO2, glucose, or sleep-stage data was observed.
- The pickle arrays contain sample indices without timestamps. E4 files document Unix UTC session starts; RespiBAN has date/time metadata without a documented timezone. No explicit cohort diagnosis/population description was found; participant readmes contain demographics and study prerequisites.
- Pickle signal durations total **24.13 hours per stream (header-derived)** across the subjects.

## Runtime, tests, and raw integrity

- PPG-DaLiA throughput projection: **2.98 seconds (exact)**; actual audit **3.05 seconds (exact)**.
- WESAD first-pickle projection: **67.81 seconds (exact)**; full sequential pass **82.53 seconds (exact)**, below the **1,200-second limit (exact)**. Peak memory measured during the initial single-pickle probe was **830,032 KiB (exact)**; no multiple-pickle corpus was resident together. No parallelism benefit was measured or claimed.
- A2c tests and the full repository suite: **35 tests passed, 36 subtests passed**. The seeded contiguous-sample check, resumability/version check, corruption isolation, and atomic-write failure test passed.
- Depth-tag traversal and done-marker/audit-code-version consistency passed for both completed dataset reports. `git diff --check` passed.
- Raw-manifest verification: **PASS before and after A2c**; no added, removed, or changed raw files.

## Conditions and remaining uncertainties

- PPG-DaLiA lacks locally inspected population/source documentation, physiological channel units, timestamps, and documented placement for ECG and `acc_ppg_site`. Reference-HR duration/timebase is inconsistent with waveform duration.
- Rates in both datasets are header-derived; per-sample timestamps are absent from the inspected signal arrays, so empirical timestamp-delta verification was not possible. WESAD integer label-to-condition mapping and chest/BVP units remain undocumented in the inspected archive; pickle timestamps cannot be mapped to the E4 UTC start or RespiBAN clock from local evidence. IBI has no fixed rate.
- Sampled missingness/range/repeated-adjacent-value summaries are reported with sampled depth. Timestamp gaps cannot be assessed where timestamps are absent. Exhaustive flatline, dropout, and anomaly scans remain deferred to A5.

All quantitative values in the dataset JSON/Markdown and timing artifacts carry `exact`, `header-derived`, `sampled(...)`, or `unknown` depth. No later phase was started.
