# BIG IDEAs Lab Glycemic Variability and Wearable Device Data v1.1.3 — A2d

All numerical observations are depth-tagged in JSON. Waveform overlaps are derived and ignore internal gaps.

Status: `complete`. Audited source: `extracted directory only`.

## Storage and structure

Participants: `16` (exact); IDs: `001, 002, 003, 004, 005, 006, 007, 008, 009, 010, 011, 012, 013, 014, 015, 016`.
Extracted tree: `131` files, `36645551880` bytes, `36645814272` allocated bytes (all exact).
ZIP present: `True`; ZIP size `5015250233` bytes, allocated `5015252992` bytes. Only the extracted tree is audited; ZIP duplication occupies its allocated bytes.
Session folders: one directory per participant; sessions are not separately foldered.

### Files by stream

| Stream | Files | Participants | Types |
|---|---:|---:|---|
| ACC | 16 (exact) | 16 (exact) | .csv |
| BVP | 16 (exact) | 16 (exact) | .csv |
| Dexcom | 16 (exact) | 16 (exact) | .csv |
| EDA | 16 (exact) | 16 (exact) | .csv |
| Food_Log | 16 (exact) | 16 (exact) | .csv |
| HR | 16 (exact) | 16 (exact) | .csv |
| IBI | 16 (exact) | 16 (exact) | .csv |
| TEMP | 16 (exact) | 16 (exact) | .csv |

## Wearable streams

File layouts and timestamps are reported as observed. E4 two-line files use header-derived rates and exact rows / header rate for duration; CSV exports with per-sample timestamps use sampled timestamp deltas and exact first/last timestamp spans. IBI is event-based, not fixed-rate.

| Stream | Kind | Rate | Missing participants |
|---|---|---:|---|
| ACC | timestamped waveform | 32.0 Hz (sampled(timestamp deltas)) | none |
| BVP | timestamped waveform | 64.0 Hz (sampled(timestamp deltas)) | none |
| EDA | timestamped waveform | 4.0 Hz (sampled(timestamp deltas)) | none |
| HR | timestamped waveform | 1.0 Hz (sampled(timestamp deltas)) | none |
| IBI | event-based | event-based; no fixed rate | none |
| TEMP | timestamped waveform | 4.0 Hz (sampled(timestamp deltas)) | none |

## Glucose
 
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/001/Dexcom_001.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `46.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `2573` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/002/Dexcom_002.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `2131` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/003/Dexcom_003.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `2314` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/004/Dexcom_004.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `2175` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/005/Dexcom_005.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`181.0` (exact); explicit nonnumeric tokens `{}`; rows `2569` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/006/Dexcom_006.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`222.0` (exact); explicit nonnumeric tokens `{}`; rows `2859` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/007/Dexcom_007.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `46.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `2218` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/008/Dexcom_008.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `40.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `2516` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/009/Dexcom_009.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`237.0` (exact); explicit nonnumeric tokens `{}`; rows `2317` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/010/Dexcom_010.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `49.0`–`261.0` (exact); explicit nonnumeric tokens `{}`; rows `2159` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/011/Dexcom_011.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`209.0` (exact); explicit nonnumeric tokens `{}`; rows `2854` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/012/Dexcom_012.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `2180` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/013/Dexcom_013.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`235.0` (exact); explicit nonnumeric tokens `{}`; rows `1990` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/014/Dexcom_014.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`220.0` (exact); explicit nonnumeric tokens `{}`; rows `2253` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/015/Dexcom_015.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `42.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `1684` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/016/Dexcom_016.csv`: device `Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts`; columns Index, Timestamp (YYYY-MM-DDThh:mm:ss), Event Type, Event Subtype, Patient Info, Device Info, Source Device ID, Glucose Value (mg/dL), Insulin Value (u), Carb Value (grams), Duration (hh:mm:ss), Glucose Rate of Change (mg/dL/min), Transmitter Time (Long Integer); glucose field `Glucose Value (mg/dL)`; units `mg/dL`; numeric range `55.0`–`200.0` (exact); explicit nonnumeric tokens `{}`; rows `2288` exact; duplicate timestamps `0` exact; observed median cadence `300.0` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.

## Food, annotations, demographics, and clocks

- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/001/Food_Log_001.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/002/Food_Log_002.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/003/Food_Log_003.csv`: fields 2020-02-22, 10:30:00, 2020-02-22 10:30:00, Chicken Nuggets, 8.0, piece, Chicken Nuggets, 393.0, 19.0, 0.1, 20.0; free-text fields none identified; full quote-aware parse `True`; clock convention `unknown`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/004/Food_Log_004.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/005/Food_Log_005.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/006/Food_Log_006.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/007/Food_Log_007.csv`: fields date, time_of_day, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `unknown`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/008/Food_Log_008.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/009/Food_Log_009.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/010/Food_Log_010.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/011/Food_Log_011.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/012/Food_Log_012.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/013/Food_Log_013.csv`: fields date, time_of_day, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `unknown`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/014/Food_Log_014.csv`: fields date, time, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `local timestamp with no zone`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/015/Food_Log_015.csv`: fields date, time_of_day, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `unknown`.
- `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/016/Food_Log_016.csv`: fields date, time_of_day, time_begin, time_end, logged_food, amount, unit, searched_food, calorie, total_carb, dietary_fiber, sugar, protein, total_fat; free-text fields logged_food, searched_food; full quote-aware parse `True`; clock convention `unknown`.
- Annotation files: none present.
- Population evidence from `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3/Demographics.csv`: Demographics.csv is the local population evidence and contains fields: ID, Gender, HbA1c. No narrative population definition was found in that file. Demographic values are summarized only in aggregate in JSON.
- Sleep labels: none found in inspected participant CSV names/columns, Demographics.csv, LICENSE.txt, or extracted inventory.
- Time conventions by stream: `{"food_log": ["local timestamp with no zone", "unknown"], "glucose": ["local timestamp with no zone"], "wearable": {"ACC": ["local timestamp with no zone"], "BVP": ["local timestamp with no zone"], "EDA": ["local timestamp with no zone"], "HR": ["local timestamp with no zone", "unknown"], "IBI": ["local timestamp with no zone"], "TEMP": ["local timestamp with no zone"]}}`.
- Differing time conventions: `[]`. No conversion or alignment was performed.

### Participant stream coverage

| Participant | Present streams | Missing streams |
|---|---|---|
| 001 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 002 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 003 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 004 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 005 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 006 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 007 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 008 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 009 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 010 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 011 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 012 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 013 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 014 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 015 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |
| 016 | ACC, BVP, Dexcom, EDA, Food_Log, HR, IBI, TEMP | none |

### Demographic aggregate summaries

| Field | Count | Minimum | Maximum | Median |
|---|---:|---:|---:|---:|
| ID | 16 (exact) | None (exact) | None (exact) | None (exact) |
| Gender | 16 (exact) | None (exact) | None (exact) | None (exact) |
| HbA1c | 16 (exact) | 5.3 (exact) | 6.4 (exact) | 5.65 (exact) |

## Glucose-paired waveform hours

Overlap is derived from exact first/last per-sample timestamps for these timestamped CSV exports (the files do not have E4 start/rate headers); it ignores internal gaps. Glucose rows `37080`, numeric range `40.0`–`261.0`, non-glucose event rows `118`, duplicate timestamps `0`, and gaps `27` (each exact).

| Participant | Clock convention | Glucose start/end | BVP start/end | Glucose × BVP h | ACC start/end | Glucose × ACC h | Depth |
|---|---|---|---|---:|---|---:|---|
| 001 | local timestamp with no zone | 2020-02-13T17:23:32 / 2020-02-22T17:53:23 | 2020-02-13 15:28:50.000000 / 2020-02-22 17:56:03.781250 | 216.4975 | 2020-02-13 15:28:50.000000 / 2020-02-22 17:56:03.843750 | 216.4975 | derived; ignores internal gaps |
| 002 | local timestamp with no zone | 2020-02-21T11:08:36 / 2020-02-29T09:38:24 | 2020-02-21 09:19:06.000000 / 2020-02-29 12:45:10.640625 | 190.49666666666667 | 2020-02-21 09:19:06.000000 / 2020-02-29 12:45:10.593750 | 190.49666666666667 | derived; ignores internal gaps |
| 003 | local timestamp with no zone | 2020-02-22T10:51:44 / 2020-03-01T11:36:31 | 2020-02-22 18:09:41.000000 / 2020-03-01 11:34:36.484375 | 185.4154123263889 | 2020-02-22 18:09:41.000000 / 2020-03-01 11:34:36.468750 | 185.41540798611112 | derived; ignores internal gaps |
| 004 | local timestamp with no zone | 2020-02-27T10:51:20 / 2020-03-06T06:51:06 | 2020-02-27 08:37:22.000000 / 2020-03-06 11:38:02.171875 | 187.9961111111111 | 2020-02-27 08:37:22.000000 / 2020-03-06 11:38:02.156250 | 187.9961111111111 | derived; ignores internal gaps |
| 005 | local timestamp with no zone | 2020-02-27T13:30:13 / 2020-03-07T11:46:05 | 2020-02-27 13:34:02.000000 / 2020-03-07 14:36:02.718750 | 214.20083333333332 | 2020-02-27 13:34:02.000000 / 2020-03-07 14:36:02.781250 | 214.20083333333332 | derived; ignores internal gaps |
| 006 | local timestamp with no zone | 2020-02-28T12:18:14 / 2020-03-09T09:27:51 | 2020-02-28 10:18:28.000000 / 2020-03-09 10:00:33.953125 | 237.16027777777776 | 2020-02-28 10:18:28.000000 / 2020-03-09 10:00:33.843750 | 237.16027777777776 | derived; ignores internal gaps |
| 007 | local timestamp with no zone | 2020-03-14T12:42:19 / 2020-03-22T11:06:57 | 2020-03-14 10:24:28.000000 / 2020-03-22 11:09:51.109375 | 190.41055555555556 | 2020-03-14 10:24:28.000000 / 2020-03-22 11:09:51.031250 | 190.41055555555556 | derived; ignores internal gaps |
| 008 | local timestamp with no zone | 2020-03-14T14:04:53 / 2020-03-23T11:39:31 | 2020-03-14 12:20:47.000000 / 2020-03-23 11:45:04.500000 | 213.57722222222222 | 2020-03-14 12:20:47.000000 / 2020-03-23 11:45:04.593750 | 213.57722222222222 | derived; ignores internal gaps |
| 009 | local timestamp with no zone | 2020-03-21T10:51:51 / 2020-03-29T11:01:41 | 2020-03-21 08:41:26.000000 / 2020-03-29 10:59:05.421875 | 192.12067274305556 | 2020-03-21 08:41:26.000000 / 2020-03-29 10:59:05.281250 | 192.12063368055556 | derived; ignores internal gaps |
| 010 | local timestamp with no zone | 2020-03-22T11:24:17 / 2020-03-30T09:19:02 | 2020-03-22 10:06:55.000000 / 2020-03-30 09:36:11.406250 | 189.9125 | 2020-03-22 10:06:55.000000 / 2020-03-30 09:36:11.406250 | 189.9125 | derived; ignores internal gaps |
| 011 | local timestamp with no zone | 2020-04-06T09:26:10 / 2020-04-16T07:20:51 | 2020-04-06 08:24:55.000000 / 2020-04-16 10:13:47.609375 | 237.9113888888889 | 2020-04-06 08:24:55.000000 / 2020-04-16 10:13:47.656250 | 237.9113888888889 | derived; ignores internal gaps |
| 012 | local timestamp with no zone | 2020-05-03T17:52:13 / 2020-05-11T09:31:59 | 2020-05-03 16:41:52.000000 / 2020-05-11 10:30:29.250000 | 183.6627777777778 | 2020-05-03 16:41:52.000000 / 2020-05-11 10:30:29.218750 | 183.6627777777778 | derived; ignores internal gaps |
| 013 | local timestamp with no zone | 2020-05-28T15:21:57 / 2020-06-04T12:11:40 | 2020-05-28 13:58:58.000000 / 2020-06-06 00:54:50.343750 | 164.82861111111112 | 2020-05-28 13:58:58.000000 / 2020-06-06 00:54:50.218750 | 164.82861111111112 | derived; ignores internal gaps |
| 014 | local timestamp with no zone | 2020-06-05T16:28:10 / 2020-06-13T11:02:56 | 2020-06-06 22:34:01.000000 / 2020-06-13 12:56:17.750000 | 156.48194444444445 | 2020-06-06 22:34:01.000000 / 2020-06-13 12:56:17.718750 | 156.48194444444445 | derived; ignores internal gaps |
| 015 | local timestamp with no zone | 2020-07-19T17:33:52 / 2020-07-27T10:38:46 | 2020-07-24 07:07:49.000000 / 2020-07-25 11:05:06.953125 | 27.954986979232896 | 2020-07-24 07:07:49.000000 / 2020-07-25 11:05:06.906250 | 27.954973958333333 | derived; ignores internal gaps |
| 016 | local timestamp with no zone | 2020-07-16T10:43:25 / 2020-07-24T10:18:05 | 2020-07-16 09:29:03.000000 / 2020-07-23 22:25:41.296875 | 179.70452690972223 | 2020-07-16 09:29:03.000000 / 2020-07-23 22:25:41.218750 | 179.70450520833333 | derived; ignores internal gaps |
| **Total** | — | — | — | **2968.3319878472876** | — | **2968.331909722222** | derived; ignores internal gaps |

## Sampled-pass findings

Waveform value ranges and non-finite fractions use seeded chunks only. No exhaustive flatline, dropout, or anomaly scan was performed.

## Participant failures

[]



## A2e Task 0 addendum: data-bearing waveform hours

Existing interval overlaps are **upper bound; ignores internal gaps; naive local clock**. The new data-bearing column is **data-bearing hours: exact rows / verified rate**. Row counts are exact in the stored A2d JSON; rates are sampled from timestamp deltas, so hours inherit sampled-rate depth. Difference is interval overlap minus whole-stream data-bearing hours; the stored counts do not localize rows within each overlap interval.

| Participant | Stream | Interval overlap hours (upper bound; ignores internal gaps; naive local clock) | Data-bearing hours: exact rows / verified rate | Difference (overlap − data-bearing) | Depth |
|---|---|---:|---:|---:|---|
| 001 | BVP | 216.497500 | 176.184193 | 40.313307 | sampled(4/1306) |
| 001 | ACC | 216.497500 | 176.184271 | 40.313229 | sampled(4/839) |
| 001 | EDA | 216.497500 | 176.183750 | 40.313750 | sampled(4/90) |
| 001 | TEMP | 216.497500 | 176.183333 | 40.314167 | sampled(4/75) |
| 002 | BVP | 190.496667 | 174.932609 | 15.564058 | sampled(4/1311) |
| 002 | ACC | 190.496667 | 174.932552 | 15.564115 | sampled(4/849) |
| 002 | EDA | 190.496667 | 174.932083 | 15.564583 | sampled(4/89) |
| 002 | TEMP | 190.496667 | 174.930000 | 15.566667 | sampled(4/75) |
| 003 | BVP | 185.415412 | 115.934987 | 69.480425 | sampled(4/877) |
| 003 | ACC | 185.415408 | 115.934896 | 69.480512 | sampled(4/561) |
| 003 | EDA | 185.415347 | 115.933750 | 69.481597 | sampled(4/59) |
| 003 | TEMP | 185.415208 | 115.933333 | 69.481875 | sampled(4/50) |
| 004 | BVP | 187.996111 | 124.904761 | 63.091350 | sampled(4/925) |
| 004 | ACC | 187.996111 | 124.904844 | 63.091267 | sampled(4/610) |
| 004 | EDA | 187.996111 | 124.902917 | 63.093194 | sampled(4/64) |
| 004 | TEMP | 187.996111 | 124.902222 | 63.093889 | sampled(4/54) |
| 005 | BVP | 214.200833 | 202.404774 | 11.796059 | sampled(4/1539) |
| 005 | ACC | 214.200833 | 202.404948 | 11.795885 | sampled(4/967) |
| 005 | EDA | 214.200833 | 202.404167 | 11.796667 | sampled(4/102) |
| 005 | TEMP | 214.200833 | 202.402222 | 11.798611 | sampled(4/87) |
| 006 | BVP | 237.160278 | 138.889848 | 98.270430 | sampled(4/1033) |
| 006 | ACC | 237.160278 | 138.889896 | 98.270382 | sampled(4/663) |
| 006 | EDA | 237.160278 | 138.889167 | 98.271111 | sampled(4/70) |
| 006 | TEMP | 237.160278 | 138.888889 | 98.271389 | sampled(4/60) |
| 007 | BVP | 190.410556 | 180.224831 | 10.185725 | sampled(4/1364) |
| 007 | ACC | 190.410556 | 180.224792 | 10.185764 | sampled(4/862) |
| 007 | EDA | 190.410556 | 180.223750 | 10.186806 | sampled(4/91) |
| 007 | TEMP | 190.410556 | 180.221111 | 10.189444 | sampled(4/77) |
| 008 | BVP | 213.577222 | 185.034036 | 28.543186 | sampled(4/1370) |
| 008 | ACC | 213.577222 | 185.034219 | 28.543003 | sampled(4/886) |
| 008 | EDA | 213.577222 | 185.033333 | 28.543889 | sampled(4/94) |
| 008 | TEMP | 213.577222 | 185.032222 | 28.545000 | sampled(4/79) |
| 009 | BVP | 192.120673 | 176.265642 | 15.855030 | sampled(4/1330) |
| 009 | ACC | 192.120634 | 176.265625 | 15.855009 | sampled(4/857) |
| 009 | EDA | 192.120625 | 176.265000 | 15.855625 | sampled(4/89) |
| 009 | TEMP | 192.120208 | 176.264444 | 15.855764 | sampled(4/75) |
| 010 | BVP | 189.912500 | 181.035460 | 8.877040 | sampled(4/1369) |
| 010 | ACC | 189.912500 | 181.035469 | 8.877031 | sampled(4/878) |
| 010 | EDA | 189.912500 | 181.034583 | 8.877917 | sampled(4/92) |
| 010 | TEMP | 189.912500 | 181.033333 | 8.879167 | sampled(4/77) |
| 011 | BVP | 237.911389 | 183.626094 | 54.285295 | sampled(4/1383) |
| 011 | ACC | 237.911389 | 183.626094 | 54.285295 | sampled(4/878) |
| 011 | EDA | 237.911389 | 183.625000 | 54.286389 | sampled(4/94) |
| 011 | TEMP | 237.911389 | 183.623889 | 54.287500 | sampled(4/79) |
| 012 | BVP | 183.662778 | 166.110551 | 17.552227 | sampled(4/1258) |
| 012 | ACC | 183.662778 | 166.110521 | 17.552257 | sampled(4/806) |
| 012 | EDA | 183.662778 | 166.110000 | 17.552778 | sampled(4/83) |
| 012 | TEMP | 183.662778 | 166.109444 | 17.553333 | sampled(4/71) |
| 013 | BVP | 164.828611 | 194.111758 | -29.283147 | sampled(4/1461) |
| 013 | ACC | 164.828611 | 194.111615 | -29.283003 | sampled(4/934) |
| 013 | EDA | 164.828611 | 194.110833 | -29.282222 | sampled(4/101) |
| 013 | TEMP | 164.828611 | 194.110000 | -29.281389 | sampled(4/83) |
| 014 | BVP | 156.481944 | 131.233151 | 25.248793 | sampled(4/994) |
| 014 | ACC | 156.481944 | 131.233333 | 25.248611 | sampled(4/635) |
| 014 | EDA | 156.481944 | 131.232917 | 25.249028 | sampled(4/66) |
| 014 | TEMP | 156.481944 | 131.232222 | 25.249722 | sampled(4/56) |
| 015 | BVP | 27.954987 | 121.265738 | -93.310751 | sampled(4/912) |
| 015 | ACC | 27.954974 | 121.265677 | -93.310703 | sampled(4/580) |
| 015 | EDA | 27.954653 | 121.265000 | -93.310347 | sampled(4/61) |
| 015 | TEMP | 27.954931 | 121.265000 | -93.310069 | sampled(4/52) |
| 016 | BVP | 179.704527 | 155.041658 | 24.662869 | sampled(4/1169) |
| 016 | ACC | 179.704505 | 155.041562 | 24.662943 | sampled(4/738) |
| 016 | EDA | 179.704236 | 155.041250 | 24.662986 | sampled(4/79) |
| 016 | TEMP | 179.704375 | 155.040556 | 24.663819 | sampled(4/66) |

| Total | Stream | Interval overlap hours | Data-bearing hours | Difference | Depth |
|---|---|---:|---:|---:|---|
| Total | BVP | 2968.331988 | 2607.200091 | 361.131897 | sampled rate fraction recorded per participant and stream; exact stored rows |
| Total | ACC | 2968.331910 | 2607.200313 | 361.131597 | sampled rate fraction recorded per participant and stream; exact stored rows |
| Total | EDA | 2968.331250 | 2607.187500 | 361.143750 | sampled rate fraction recorded per participant and stream; exact stored rows |
| Total | TEMP | 2968.331111 | 2607.172222 | 361.158889 | sampled rate fraction recorded per participant and stream; exact stored rows |
