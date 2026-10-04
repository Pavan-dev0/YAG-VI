# A2d gate — BIG IDEAs Lab v1.1.3

**Result: PASS-WITH-CONDITIONS**

## Source, structure, and storage

- The ZIP and extracted tree both exist. Only `data/raw/big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/` was audited. The ZIP was counted as duplicate storage only, so participants, files, and hours were counted once.
- The ZIP occupies 5,015,252,992 allocated bytes (4.67 GiB). The extracted tree has 131 files and 36,645,551,880 logical bytes (34.13 GiB).
- There are 16 participant directories (`001`–`016`), one directory per participant, with one recording bundle per stream. ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, and TEMP each have one CSV for every participant. No participant is missing any of these streams; no separate annotation files or sleep-stage labels were found.
- Waveform exports are timestamped CSVs, not standard two-line Empatica E4 files. Sampled rates are ACC 32 Hz, BVP 64 Hz, EDA 4 Hz, HR 1 Hz, and TEMP 4 Hz. ACC/BVP/EDA/TEMP are raw waveforms; HR is a derived heart-rate series. IBI is event-based and derived from BVP; it has no fixed sampling rate. Per-participant sampled rates and exact recording endpoints are in `BIG_IDEAs.json`.

## Glucose and food

- Glucose is exported by Dexcom CGM; observed Device Info count is Dexcom G6 Mobile App (16 participant files). The glucose field is `Glucose Value (mg/dL)`; files also include Index, Timestamp, Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), and Transmitter Time (Long Integer).
- Across 37,080 CSV data rows, numeric glucose ranges from 40 to 261 mg/dL. There are 118 non-glucose event/metadata rows, 27 observed gaps, and zero duplicate timestamps. The observed median cadence is 300 seconds (5 minutes), matching the inferred nominal expected cadence. `Low`/`High` and other nonnumeric glucose tokens were counted explicitly; none occur in these files.
- Food logs were fully parsed using the quote-aware CSV parser. Fields include date/time fields, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, and total_fat; logged_food and searched_food are free text. The parser fixture covers quoted commas and quoted newlines.
- `Demographics.csv` contains `ID`, `Gender`, and `HbA1c`; no narrative population definition was found in that file or the inspected local documentation. Aggregate-only values: Gender has 9 FEMALE and 7 MALE entries; HbA1c count 16, min 5.3, median 5.65, max 6.4. No individual demographic rows are included in the report.

## Time and waveform overlap

- Wearable waveform timestamps, Dexcom timestamps, and food-log dates/times are local calendar timestamps with no zone where parseable. No pair of known conventions differs; HR and some food-log timestamp fields are unknown. No time conversion, shift, or alignment was performed.
- Per-participant starts/ends for glucose and all wearable recordings are recorded in `BIG_IDEAs.json`. The overlap CSV and markdown table give glucose × BVP and glucose × ACC per participant and in total. The summed overlaps are 2,968.3319878472876 hours for BVP and 2,968.331909722222 hours for ACC. They are derived from exact first/last timestamps and ignore internal gaps.
- **Condition:** timestamps have no time zone. Overlap hours therefore describe naïve local-clock arithmetic and do not establish absolute cross-device UTC alignment.

## Sampled pass and execution

- Seeded chunk sampling recorded waveform value ranges, non-finite fractions, sampled timestamp-delta rates, and gap/duplicate observations. No exhaustive anomaly, dropout, or flatline scan was run; that work remains A5.
- ZIP members were inventoried without extraction. Each extracted file was opened once by the audit path. Progress was logged per participant and every 30 seconds; no participant failed.
- Throughput pilot projected 91.8 seconds against the configured 1,200-second limit. Full audit elapsed 105.5 seconds, processing 131 files on one worker.
- Marker version: `a2d-big-ideas-framework-2`; marker regenerated through the audit framework. Re-running with the valid marker returns a skip. JSON output is stable under the seeded fixture rerun.

## Outputs and validation

- Outputs: `reports/audit/BIG_IDEAs.md`, `BIG_IDEAs.json`, `BIG_IDEAs.done.json`, `BIG_IDEAs_glucose_waveform_overlap.csv`, provenance sidecars, and `reports/timing_A2d.md`.
- A2d tests: 9 passed. Full repository suite: 47 passed, 37 subtests passed.
- Raw manifest verification passed before and after the work; no path under `data/raw` changed. `git diff --check` passed.
- No commit or push was made. A2e was not started.
