# YAG-VI: Project Phases for Codex

No dates, no effort sizes. Phases run in order, one at a time. Each phase ends with a gate report; the next phase starts only after you have read it.

**How to use this file**
1. Paste the **Standing Rules** (next section) at the top of every Codex prompt.
2. Paste the phase prompt below it.
3. When Codex finishes, read `reports/gates/<phase>.md`.
4. If it says PASS, move to the next phase.

Prompts for Stage A (data preprocessing) are written out in full below. Prompts for B onward are written after Stage A, because they depend on real file paths and numbers from earlier gate reports. **Bring me the A2 audit report before running A3 onward**, because the exact file formats come from that audit and some prompts may need edits.

---

## Standing Rules (paste at the top of every prompt)

```
YAG-VI STANDING RULES
1. data/raw is immutable. Never write, move, rename, delete or reformat anything under it. Open raw files read-only. Run verify_raw at the start and end of any data phase.
2. OhioT1DM and DiaTrend are controlled-access and unavailable. Never use or search for them, and never use unofficial copies. VitalDB is metadata-only: do not process waveforms.
3. Do not add datasets, change the architecture, change the ~150M primary target, or reorder phases.
4. No pretrained Transformer weights. No packaged Transformer or attention modules (nn.Transformer*, nn.MultiheadAttention, Hugging Face models) in model code.
5. Splits are by subject and frozen. Never split windows randomly. Windowing happens after splitting. Normalization statistics come from training subjects only.
6. Never silently drop, interpolate or impute data. Flag it, mask it, record it. A missing modality is a mask, never a zero-valued signal.
7. Every output artifact records input hashes, config hash, code commit, seed and creation time.
8. Everything is config-driven and deterministic given a seed. The machine has 8 GB RAM: stream data, never load a whole dataset.
9. Finish each phase with passing tests and a gate report at reports/gates/<phase>.md (what was built, test results, key numbers, deviations, open issues, PASS/FAIL). Then stop. Do not start the next phase.
10. If the spec is ambiguous or the data contradicts an assumption, stop and report. Do not guess formats, units, licences or labels.
11. In any UI, report or demo: never present surrogate or untrained-model output as a prediction. Always show model_status.
```

---

# STAGE A: DATA PREPROCESSING

## A0. Repository, environment and raw-data protection

```
PHASE: A0 — Repository, environment and raw-data protection
OBJECTIVE: Make every later result reproducible, and make damage to raw data both preventable in code and detectable by checksum.

TASKS:
1. Inspect the repository. Report: where the raw datasets live, the dataset folder names, existing source layout, existing configs and docs. Adapt to what exists. Do not move or rename any dataset. Do not restructure existing code.
2. Without overwriting existing files, create this layout (skip anything that exists):
   configs/  src/yagvi/  src/yagvi/tools/  tests/  data/manifests/  data/interim/  data/canonical/  data/splits/  data/corpus/  reports/gates/  reports/audit/  runs/  checkpoints/  scripts/
3. Config: configs/paths.yaml with raw_root, interim_root, canonical_root, splits_root, corpus_root, manifests_root, reports_root, runs_root, checkpoints_root, and one loader function. No hard-coded paths anywhere else.
4. Pinned environment file (requirements.txt or pyproject.toml) for the data-engineering stack. Record the exact versions you used.
5. Raw manifest tool: `python -m yagvi.tools.raw_manifest build` computes SHA256 of every file under raw_root (chunked reads, constant memory), and writes data/manifests/raw_manifest.json with relative path, size and sha256 per file, plus a per-dataset summary (file count, total bytes).
   `python -m yagvi.tools.raw_manifest verify` re-hashes and reports added, removed and changed files, and exits non-zero on any difference.
   These tools must never write inside raw_root.
6. Raw guard module: open_raw(path) refuses any write mode; assert_not_under_raw(path) must be called by every writer before writing.
7. scripts/lock_raw.sh sets read-only permissions on raw_root. Write it but DO NOT run it. Document in the gate report how I should run it.
8. Provenance helper: stamp_artifact(output_path, inputs, config, seed) writes a sidecar JSON with input hashes, config hash, git commit (or "no-git"), seed, timestamp, tool versions.
9. Seeded random-number utility and logging utility.

TESTS (all must pass):
- manifest build and verify round trip on a temporary directory
- verify detects a modified file, a deleted file and an added file
- open_raw rejects every write mode
- assert_not_under_raw rejects a path inside raw_root
- provenance sidecar contains every required field
- running the tools leaves every file under raw_root unchanged (compare the manifest before and after)

RUN: build the real raw manifest, then run verify and show that it passes.

OUTPUTS: layout, configs/paths.yaml, environment file, raw_manifest tool, raw guard, lock_raw.sh (not executed), provenance helper, tests, data/manifests/raw_manifest.json.

STOP: write reports/gates/A0.md and stop.
```

## A1. Dataset registry and provenance

```
PHASE: A1 — Dataset registry and provenance
OBJECTIVE: One authoritative, machine-readable record per dataset, with exclusions enforced in code.

TASKS:
1. Create configs/dataset_registry.yaml with one entry per dataset: id, display name, version, local path (relative to raw_root), source and citation, licence or data-use terms, access status, integrity status, population, provisional role, notes.
   - Fill source, citation and licence text ONLY from files shipped inside the dataset folder (README, LICENSE, documentation). If absent, write "not found in dataset folder: verify manually". Never invent licence or citation text.
   - Available: PPG-DaLiA, WESAD, MHEALTH, BIDMC PPG and Respiration, D1NAMO, CGMacros, PhysioCGM (RAW archives only; processed archives intentionally not downloaded), HUPA-UCM, BIG IDEAs Lab Glycemic Variability and Wearable Device Data v1.1.3.
   - metadata_only: VitalDB (metadata CSVs only).
   - excluded (controlled_access, unavailable): OhioT1DM, DiaTrend.
   - population: leave "to be filled by A2".
   - provisional roles (to be confirmed or corrected by A2): PPG-DaLiA, WESAD, MHEALTH = pretraining and physiological supervision; BIDMC = physiological supervision; D1NAMO, CGMacros, PhysioCGM, HUPA-UCM, BIG IDEAs = glucose-linked; VitalDB = registry only.
2. Exclusion guard: assert_dataset_allowed(dataset_id) raises for excluded datasets; for metadata_only datasets it raises when waveform access is requested. Every future loader must call it.
3. Registry loader and schema validator. Human-readable report reports/dataset_registry.md.
4. Check that every available dataset folder exists and is fully covered by raw_manifest.json. List any discrepancy; do not fix by moving files.

TESTS: registry validates; guard raises for OhioT1DM, DiaTrend and for VitalDB waveform requests; guard allows the nine available datasets; no code path in the repository references OhioT1DM or DiaTrend data; verify_raw passes at the end.

OUTPUTS: dataset_registry.yaml, loader/validator, guard, registry report, tests.

STOP: write reports/gates/A1.md and stop.
```

## A2. Raw data audit

```
PHASE: A2 — Raw data audit
OBJECTIVE: Replace every assumption about each dataset with measured facts. This phase only reads; it converts nothing.

For EACH of the nine available datasets, write a streaming, read-only audit that measures and reports:
- file inventory (count, formats, sizes) and folder structure
- subjects (count and identifiers), sessions per subject
- channels with their units, taken from documentation or headers; if units are not documented, say so
- native sampling rate per channel, verified empirically from timestamps, not only from documentation
- duration per recording; total unique recording hours per modality
- timestamp convention (absolute or relative, time zone, how it was determined)
- label availability matrix: HR, SpO2, respiration, activity, affect/stress, sleep stage, glucose
- for glucose: measurement source (CGM or fingerstick or lab), cadence, units, value range, gaps
- missing, empty or corrupt segments; flatlines; obvious anomalies
- population as described by the dataset (healthy, T1D, ICU, etc.) and any demographic fields present

Required specific items:
- Answer explicitly: does ANY local dataset provide usable sleep-stage labels? Cite the files.
- PhysioCGM: a dedicated sub-audit of the 10 RAW archives (archive contents, structure, what each file contains, how modalities are synchronized, undocumented fields).
- BIG IDEAs and HUPA-UCM: document exactly which wearable signals exist and at what rate (raw waveform vs derived summaries).
- Report which datasets contain raw high-rate waveforms (PPG, ECG, IMU) versus derived values only.

OUTPUTS:
- reports/audit/<dataset>.md and reports/audit/<dataset>.json for each dataset
- reports/audit/audit_summary.md: one table across datasets (subjects, unique hours per modality, raw vs derived, rates, labels, glucose availability, population)
- reports/audit/channel_dictionary.json
- reports/audit/anomalies.md
- confirmed role table (pretraining / physiological supervision / glucose-linked / validation), with justification per dataset

TESTS: audit scripts run twice and produce identical output; verify_raw passes before and after; nothing under raw_root changed.

Do not guess. If a file cannot be read or interpreted, record that as an open issue.

STOP: write reports/gates/A2.md and stop.
```

## A3. Canonical representation specification

```
PHASE: A3 — Canonical representation specification
OBJECTIVE: One data format that every dataset converts into.
INPUT: reports/audit/* from A2. Use the real channels, rates, units and label types found there.

TASKS:
1. Write docs/canonical_spec.md and implement the schema:
   - global subject id as "<dataset_id>:<subject_id>", plus session id
   - per channel: signal array at its native rate with timestamps and unit
   - availability mask M_i per modality as a first-class field. A missing modality is a mask, never a zero signal
   - label tracks (HR, SpO2, respiration, activity, affect, sleep if present) with source and cadence
   - glucose tracks with sensor type, units (harmonized to one stated unit, original unit recorded), original timestamps unchanged
   - population tags and provenance
2. Storage layout: chunked, memory-mappable array shards plus a metadata table. Document the choice and why it fits 8 GB RAM.
3. Unit harmonization rules (acceleration, temperature, glucose, etc.), each documented with the source unit it converts from.
4. A schema validator.

TESTS: hand-built example records for each dataset type (signal-only, signal+glucose, glucose-only context) pass validation; invalid examples (mask not 0/1, missing unit, non-monotonic timestamps) fail with clear errors.

STOP: write reports/gates/A3.md and stop. Do not convert any real dataset in this phase.
```

## A4. Streaming adapters (run as separate chunks, one gate each)

Chunks: **A4a** BIDMC + MHEALTH (also builds the adapter framework) → **A4b** PPG-DaLiA + WESAD → **A4c** D1NAMO + CGMacros → **A4d** HUPA-UCM + BIG IDEAs → **A4e** PhysioCGM (RAW archives only).

```
PHASE: A4<x> — Streaming adapters: <DATASETS FOR THIS CHUNK>
OBJECTIVE: Convert these datasets from raw into the canonical store without ever loading a dataset whole.
INPUT: canonical spec (A3), audit reports for these datasets (A2), registry (A1).

TASKS (for each dataset in this chunk):
1. Write an adapter that streams raw files and writes canonical shards into canonical_root. It must call assert_dataset_allowed, be idempotent and resumable, be deterministic, stay within 8 GB RAM, and never write under raw_root.
2. Preserve native sampling rates and timestamps. Do not resample, filter, interpolate or impute here. Mark gaps and missing modalities with masks.
3. Convert units exactly as documented in the canonical spec; record original units.
4. Write a per-dataset conversion report: subjects, sessions, hours per modality, gaps found, anything skipped and why.
(A4a only: also build the shared adapter base class and test utilities used by later chunks.)

TESTS per dataset:
- fidelity: at least 50 randomly chosen windows per modality (seeded) match the raw values exactly after unit conversion
- counts: subjects, sessions and hours equal the A2 audit numbers, or the difference is explained
- re-running the adapter produces byte-identical output
- verify_raw passes after the run

STOP: write reports/gates/A4<x>.md and stop.
```

## A5. Data quality and SQI annotation

```
PHASE: A5 — Data quality and SQI annotation
OBJECTIVE: Annotate quality without destroying any data.
INPUT: canonical store from A4.

TASKS:
1. For each modality write quality tracks stored beside the signals (never replacing them):
   - PPG: flatline, saturation, amplitude range, morphology plausibility, beat-interval plausibility
   - ECG: flatline, amplitude, R-peak plausibility
   - IMU: saturation, spikes
   - temperature: range, rate of change
   - contact-related evidence where it can be derived from the data
   - dropout and missing-block masks; timestamp anomalies
2. Every threshold is a configuration value with a documented rationale. Nothing is hard-coded.
3. Nothing is dropped and nothing is silently interpolated. Filtering is a later, configurable choice.
4. Per-dataset quality report: distribution of each indicator, fraction of flagged data per modality, examples.

TESTS: synthetic signals with known defects (flatline, saturation, spikes, dropout) are flagged at the right places; clean synthetic signals are not flagged; running twice gives identical tracks; raw and canonical signals unchanged.

STOP: write reports/gates/A5.md and stop.
```

## A6. Synchronization

```
PHASE: A6 — Synchronization
OBJECTIVE: Put all modalities of each recording on one verified timebase.
INPUT: canonical store with quality tracks.

TASKS:
1. Define a common timebase per recording. Handle time zones and daylight-saving transitions for wearable and glucose timestamps.
2. Where overlapping sensors allow it, estimate offsets (for example PPG-derived HR vs ECG-derived HR, or accelerometer alignment between devices). Record the estimated offset and a confidence value per recording.
3. Glucose timestamps stay exactly as recorded. Do not shift them. CGM lag is handled later (phase E1), not here.
4. Recordings whose alignment cannot be verified are flagged "unverified", not corrected.
5. Sync report: offset distributions per dataset, unverified recordings, residual error where measurable.

TESTS: synthetic signals with a known injected offset are recovered within a stated tolerance; recordings with no overlapping sensors are flagged, not guessed; originals unchanged.

STOP: write reports/gates/A6.md and stop.
```

## A7. Frozen subject-level split manifest

```
PHASE: A7 — Frozen subject-level split manifest
OBJECTIVE: Make leakage structurally impossible.
INPUT: audit and canonical store (all subjects, datasets, populations).

TASKS:
1. Assign each subject to train, validation or test with a fixed seed. Splits are by subject, never by window.
2. Reserve whole datasets for cross-dataset validation. Choose them from the A2 results, justify the choice in the gate report, then freeze it.
3. A glucose subject keeps all days in one split.
4. Reserve a separate within-subject temporal split (earlier days vs later days) for personalization experiments.
5. Check for the same person appearing in more than one dataset; report findings.
6. Stratify by population where possible; report resulting counts per split, per dataset and per population.
7. Write data/splits/split_manifest_v1.json with a version and a content hash. Any later change creates a new version.
8. Leakage checker: no subject in two splits; no session in two splits; no overlapping windows across splits; no temporal adjacency leakage in the personalization split.

TESTS: the checker passes on the manifest and fails on deliberately corrupted manifests (a subject moved, a session duplicated).

STOP: write reports/gates/A7.md and stop.
```

## A8. Windowing and tokenization specification + token calculator

```
PHASE: A8 — Windowing and tokenization specification
OBJECTIVE: Define the interface between data and model.
INPUT: canonical store, quality tracks, split manifest.

TASKS:
1. Write docs/tokenization_spec.md. Windowing happens after splitting. For each modality define: target rate with an anti-aliasing method, window lengths for beat, window and session scales, overlap policy (separate for pretraining and supervised use), patch/token definition, and normalization (statistics from training subjects only).
2. Define token-level availability-mask semantics: unavailable is not low quality.
3. Choose sequence lengths and show that the planned ~150M configuration fits in memory on a 16 GB GPU at those lengths (attention memory estimate).
4. Implement a token-budget calculator that reports, per dataset and per tier: tokens per hour per modality, total tokens, and an estimate of effective independent tokens after accounting for overlap.
5. Define the WINDOW message layout the backend will later assemble to match this spec.

TESTS: the calculator reproduces hand-computed examples; a leakage test confirms that windows from different splits never overlap in time.

STOP: write reports/gates/A8.md and stop.
```

## A9. Training corpus builder

```
PHASE: A9 — Training corpus builder
OBJECTIVE: Produce the shards the training code reads.
INPUT: tokenization spec (A8), split manifest (A7), canonical store.

TASKS:
1. Build deterministic sharded corpora: (a) pretraining, (b) physiological supervision with aligned labels, (c) glucose-linked with aligned glucose targets (no lag correction yet), (d) held-out validation.
2. Dataset mixing weights and per-subject caps so large datasets cannot dominate. Config-driven.
3. Every sample carries dataset id, subject id, split, modality availability, quality summary.
4. A streaming data loader with seeded, reproducible shuffling.
5. Corpus manifest with hashes of every shard.
6. Throughput benchmark.

TESTS: same seed gives identical batches; the leakage checker passes on the built corpora; no sample appears in two splits; availability masks in samples match the canonical store.

STOP: write reports/gates/A9.md and stop.
```

## A10. Corpus audit (Gate G1)

```
PHASE: A10 — Corpus audit (Gate G1)
OBJECTIVE: Know exactly what has been built before spending compute.

TASKS: produce reports/corpus_audit.md with:
- unique subjects and unique hours per modality and per tier
- tokens and effective independent tokens per tier
- modality co-availability matrix
- label coverage per task (which tasks have labels in how many subjects and hours)
- glucose-paired subjects and hours
- population composition
- quality-flag distributions
- per-dataset contribution shares
- a statement of which tasks are supportable (sleep only if A2 confirmed labels)
- the pretraining token budget implied by these numbers

STOP: write reports/gates/A10.md and stop. This report is Gate G1.
```

---

# STAGE B: MODEL FOUNDATION (prompts written after Stage A)

| Phase | Objective | Gate |
|---|---|---|
| B1 | From-scratch primitives: RMSNorm, rotary positional embedding, multi-head attention with explicit Q/K/V and masks, SwiGLU, Transformer block | Matches an independent naive reference; masked positions get exactly zero attention; gradients reach every parameter |
| B2 | Config system and exact parameter calculator; ~10M / ~40M / ~150M presets of the same architecture; FFN convention explicit in config | Analytic count equals the count measured on the instantiated model; measured ~150M figure recorded (G2) |
| B3 | PPG, ECG, IMU, temperature and contact encoders with availability masks | A recording with ECG absent behaves identically to one with ECG removed |
| B4 | Reliability-conditioned fusion: scores biased by β·log(Q+ε), availability mask applied as −∞ before softmax | Unavailable modality has zero attention weight; raising Q raises weight in a controlled test |
| B5 | Reconstruction decoders, corruption-injection library with known severity, Q_i heads, Q_global | Q decreases monotonically with injected severity; M=0 and low Q behave differently |
| B6 | Hierarchical temporal model (beat → window → session → trajectory), Q-aware | Forward/backward on real sequences; state carry matches recomputation |
| B7 | Task heads: HR/HRV, SpO2, respiration/activity, sleep (only if supported), glucose μ and σ, personalization hooks | Heteroscedastic loss correct on synthetic data with known noise |
| B8 | Integration gate: end-to-end forward/backward on real corpus batches at each preset | All presets train without NaN; memory matches B2's estimate |

# STAGE C: PRETRAINING

| Phase | Objective | Gate |
|---|---|---|
| C1 | Self-supervised objective suite (masked and corrupted-input reconstruction, modality dropout) and training harness with mixed precision, gradient checkpointing, checkpoint/resume, seeded logging, data-seen ledger | A killed and resumed run reproduces the uninterrupted loss trajectory; overfits a tiny subset; no NaN |
| C2 | ~10M proving run, trivial-baseline comparison, from-scratch supervised baseline of the same size | Reconstruction beats trivial baselines on held-out subjects; pretraining vs from-scratch comparison recorded |
| C3 | Capacity ladder 10M / 40M / 150M on the same corpus and token budget, multiple seeds | Results recorded as measured (G3). 150M remains the primary checkpoint; best smaller model kept as control |
| C4 | Full ~150M pretraining with checkpoint/resume | Held-out-subject loss and corruption robustness reported; checkpoint registered with hash |

# STAGE D: PHYSIOLOGICAL SUPERVISION AND RELIABILITY

| Phase | Objective | Gate |
|---|---|---|
| D1 | Supervised heads (HR/HRV, SpO2, respiration, activity, sleep only if supported) with multitask balancing | Subject-independent metrics vs baselines |
| D2 | Learn Q_i and Q_global; calibration; unavailable vs low-quality handled differently; does Q drop on a held-out dataset | Monotonic response to injected corruption; documented Q-vs-error relationship |
| D3 | Q-conditioned temporal inference | Window-level vs session-level table for uniform, handcrafted-SQI, learned-Q and Q-conditioned variants |

# STAGE E: GLUCOSE AND PERSONALIZATION

| Phase | Objective | Gate |
|---|---|---|
| E1 | Glucose protocol: target alignment, explicit CGM lag policy with sensitivity analysis, units, subject-independent splits, leakage tests, baselines: population mean and per-subject mean | Protocol approved; baselines computed on frozen splits |
| E2 | Adaptation: frozen backbone + head, partial fine-tune, full fine-tune, on primary and control checkpoints | Selection uses validation subjects only |
| E3 | μ_G and σ_G; MAE, RMSE, MARD, Clarke Error Grid; interval coverage; selective prediction by Q and σ; against baselines | Every metric reported against both baselines, including negative results |
| E4 | Personalization: baseline μ_u, σ_u, deviation D_t, Q-weighted adaptation of small adapter; user feedback and dataset context are context only, never ground truth | Personalized vs population-only with confidence intervals |

# STAGE F: EVALUATION

| Phase | Objective |
|---|---|
| F1 | Ablation matrix A–H (no Q; + handcrafted SQI; + learned Q_i; + Q_global; + Q-conditioned aggregation; + Q-conditioned fusion; + personalization; + advanced temporal variant), pretraining on/off, modality ablations, multiple seeds |
| F2 | Cross-dataset and cross-device evaluation on reserved whole datasets; whether Q flags unfamiliar inputs |
| F3 | Confidence intervals, seed variance, significance tests, limitations, reproducibility package |

# STAGE G: INTEGRATION AND DEPLOYMENT

| Phase | Objective | Gate |
|---|---|---|
| G1 | Replace the stub inference function with the real checkpoint wrapper; availability masks and frame schema preserved; model-version metadata | Dashboard shows real output; glucose panel active only with a glucose-trained checkpoint |
| G2 | Distillation and quantization of a student from the ~150M teacher; FP16/INT8; accuracy and Q-calibration degradation | Degradation table complete |
| G3 | Final integrated checkpoint, model card, data card, evaluation report, reproducibility archive | A fresh environment reproduces headline numbers |

---

# INTEGRATION TRACK: WOKWI → BACKEND → MODEL → FRONTEND

Runs alongside Stages A–G by separate directories (`backend/`, `frontend/`, `sim/`, `bridge/`).

| Phase | Objective | Gate |
|---|---|---|
| I1 | FastAPI skeleton and health endpoint | `/health` returns 200 |
| I2 | Telemetry contract: `FRAME` (derived, 1 Hz) and `WINDOW` (raw samples with rates and availability flags), validation, `source_type` | Valid messages accepted, malformed rejected |
| I3 | Sessions and SQLite storage including raw windows for replay | A session survives restart and replays identically |
| I4 | WebSocket live broadcast | Client receives each stored frame live |
| I5 | Dashboard: current state, per-modality state (unavailable / low reliability / reliable), trends, **SIMULATED DATA badge, model_status banner, glucose panel "unavailable" until a glucose-trained checkpoint exists** | All three modality states demonstrable |
| I6 | Simulated-person scenario engine: rest → walking → running → recovery → motion artifact → contact loss → touch ECG; deterministic; also parameterizes the Wokwi firmware's synthetic PPG/ECG | One scripted run exercises every state; same seed, same telemetry |
| I7 | Wokwi bridge: parse `FRAME,` and raw-batch lines (stdin or serial), forward to the backend | Wokwi drives the dashboard live |
| I8 | Model interface `yagvi_infer(window)` with interchangeable backends `surrogate`, `preview` (untrained architecture), `checkpoint` (trained, hash-registered); always returns `model_status` | UI cannot show a prediction under `surrogate` or `preview` |
| I9 | Session report export (Markdown, CSV, JSON) | A session produces all three |
| I10 | Replay source: held-out real recordings (for example running or cycling segments) through the same contract, reference label beside the output | Replay matches stored data sample for sample |
| I11 | Demo runbook, recorded fallback session, rehearsal | One full run without improvisation |

---

## Start here

Run **A0** now. Then A1, then A2. After A2 finishes, bring me `reports/audit/audit_summary.md` and `reports/gates/A2.md` before running A3 onward.
