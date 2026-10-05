# A2 audit anomalies and caveats

Source inputs: per-dataset audits and existing A2 gate reports. No raw payload or in-raw documentation was opened for consolidation.

- BIDMC: CSV sampled timestamp rates and WFDB header rates have a historical rate-resolution discrepancy; stored report provenance is older than the current shared scanner. The current-core result is preserved separately; see the exact comparison artifact and reconciliation JSON.
- MHEALTH: subject logs lack timestamps. README channel indexing repeats the left-ankle magnetometer axis label; the axis assignment remains unresolved. The dataset audit records header-derived rates.
- Header-derived versus sampled rates remain distinct throughout; sampled parser precision changes are retained, not tolerance-adjusted.
- CGMacros: current scanner correction now reports the stored modal cadence and gap result for `CGMacros-007`. Its low-rate timestamp span is not raw-waveform duration.
- BIG IDEAs: glucose/wearable timestamps use naive local-clock arithmetic; interval overlap is an upper bound and ignores internal gaps.
- D1NAMO: timestamps are millisecond-quantized and timezone unspecified; glucose and waveform time conventions are not automatically aligned. Data-bearing and interval-overlap hours are separate. Updated current-core numerical estimates remain separately recorded from the old report.
- PhysioCGM: A2f completed using two workers with archive-level work ownership and one coordinator-owned R4 journal. Zephyr timestamp-regression/date classification was corrected before the final A2f run; no A2g rerun was performed.
- A2f R10 amendment uses one coordinator-owned R4 journal, not one journal per archive.
- Exhaustive flatline, dropout, and anomaly scanning is deferred to A5.
