# Glucose-paired hours

Interval overlap is an explicit upper bound and is never treated as observed simultaneous data-bearing time. Each modality is reported separately; like-for-like sums only.

| Dataset | Modality | Interval overlap upper bound (h) | Data-bearing hours (h) | Evidence / caveat |
|---|---|---:|---:|---|
| BIG IDEAs | BVP | {value: 2968.3319878472876, depth: exact} (upper bound; naive clock) | {value: 2607.200091, depth: sampled(64/19601)} | Interval from stored audit; data-bearing recalculation recorded in `reports/gates/A2e.md`. |
| BIG IDEAs | ACC | {value: 2968.331909722222, depth: exact} (upper bound; naive clock) | {value: 2607.200313, depth: sampled(64/12543)} | Interval from stored audit; data-bearing recalculation recorded in `reports/gates/A2e.md`. |
| D1NAMO | ECG waveform | {value: 2281.0212030555554, depth: sampled(518/38741)} (upper bound; naive local clock) | {value: 1554.296111111111, depth: sampled(518/38741)} | Current-core report; whole-stream hours do not localize samples within glucose interval. |
| D1NAMO | accelerometer waveform | {value: 2281.021184722222, depth: sampled(518/20879)} (upper bound; naive local clock) | {value: 1554.296111111111, depth: sampled(518/20879)} | Current-core report; whole-stream hours do not localize samples within glucose interval. |
| D1NAMO | respiration waveform | {value: 2281.0210930555554, depth: sampled(511/4346)} (upper bound; naive local clock) | {value: 1554.296111111111, depth: sampled(511/4346)} | Current-core report; whole-stream hours do not localize samples within glucose interval. |
| PhysioCGM | ACC | unknown | {value: 3171.0572395833333, depth: header-derived} | Interval overlap is not stored in the A2f audit JSON; no raw rescan performed. |
| PhysioCGM | Accel | unknown | {value: 0, depth: unknown} | Interval overlap is not stored in the A2f audit JSON; no raw rescan performed. |
| PhysioCGM | BB | unknown | {value: 0, depth: unknown} | Interval overlap is not stored in the A2f audit JSON; no raw rescan performed. |
| PhysioCGM | BVP | unknown | {value: 3170.901440972222, depth: header-derived} | Interval overlap is not stored in the A2f audit JSON; no raw rescan performed. |
| PhysioCGM | Breathing | unknown | {value: 0, depth: unknown} | Interval overlap is not stored in the A2f audit JSON; no raw rescan performed. |
| PhysioCGM | ECG | unknown | {value: 0, depth: unknown} | Interval overlap is not stored in the A2f audit JSON; no raw rescan performed. |
| PhysioCGM | EDA | unknown | {value: 3171.420833333333, depth: header-derived} | Interval overlap is not stored in the A2f audit JSON; no raw rescan performed. |
| PhysioCGM | TEMP | unknown | {value: 3167.8516666666665, depth: header-derived} | Interval overlap is not stored in the A2f audit JSON; no raw rescan performed. |

## Like-for-like known total

| Combined modalities | Interval overlap upper bound (h) | Data-bearing hours (h) | Scope |
|---|---:|---:|---|
| ACC / accelerometer, BIG IDEAs + D1NAMO | {value: 5249.353094444445, depth: sampled(518/20879)} | {value: 4161.496424484183, depth: sampled(518/20879)} | Sum of the two datasets with available quantities; PhysioCGM excluded because overlap is not stored. No other modalities are combined. |
