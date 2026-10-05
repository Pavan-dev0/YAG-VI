# BIDMC final shared-core reconciliation

**Status: RECONCILED.** The later shared timestamp-estimator fix does execute for BIDMC. A final-core rerun was therefore required and completed; the preserved historical audit was not changed.

## Code-path trace

The fix introduced `_sampled_interval` and changed `_timestamp_summary` to use it for timestamp cadence and gap estimation. BIDMC's dataset runner processes each archive member through `_archive_reports` and `_chunked_member_scan`; the sampled CSV headers include numeric `Time [s]`. `_timestamp_summary` selects that column and calls `_sampled_interval(..., prefer_regression=True)`. Its estimated interval and rate feed the per-stream timestamp summary, channel empirical-rate lists, and aggregate modal-rate lists. The fix can therefore affect BIDMC's sampled interval, sampled rate, gap count, and derived sampled rate lists. It does not change the exact byte/row counting or WFDB header parsing paths.

## Rule 9 projection and run

- Sample member: `bidmc-ppg-and-respiration-dataset-1.0.0/bidmc_csv/bidmc_08_Signals.csv`.
- Measured sample: {value: 3583173, depth: exact} uncompressed bytes in {value: 0.341, depth: exact} seconds, or {value: 10.521, depth: exact} MB/s.
- Projected full dataset runtime: {value: 14.574, depth: sampled(projection)} seconds, under the locked {value: 1200, depth: exact}-second Rule {value: 9, depth: exact} limit.
- Final-core run completed in {value: 13.307, depth: exact} seconds. It produced {value: 159, depth: exact} streams, {value: 53, depth: exact} recordings, and {value: 3212941, depth: exact} CSV rows.
- Result artifact: [`A2g_current_core/BIDMC.final_core.json`](A2g_current_core/BIDMC.final_core.json). The scan used seed {value: 0, depth: exact}; its code, configuration, registry, manifest and output hashes are recorded in the JSON and provenance sidecar.

## Comparison and disposition

The final-core result agrees with the pre-fix current-core result on completion status, recording count, exact row counts, WFDB row-count reconciliation, unique hours by modality, and timestamp convention. The structural comparison found {value: 404, depth: exact} serialized field differences: {value: 394, depth: exact} sampled numeric rate/interval values and {value: 10, depth: exact} exact-list membership differences. The largest absolute sampled numeric delta was {value: 0.0000002417488361, depth: sampled(timestamp rows)}. The {value: 10, depth: exact} list entries reflect repeated estimates that no longer serialize as distinct floating-point values; no tolerance or rounding was introduced. Gap-count values changed in {value: 0, depth: exact} fields. No exact inventory, row count, WFDB reconciliation, duration, or rate-class difference was found.

The historical [`BIDMC.json`](BIDMC.json) remains byte-for-byte preserved (SHA256 `c4fcd9ca95968f340af2750f193c1ef4392828c537cfa31eabc9458da2e880fa`). Its earlier schema and sampled-parser differences remain classified as a stale historical audit in the existing [diagnosis](A2g_BIDMC_difference_diagnosis.md) and [comparison artifact](A2g_BIDMC_scientific_differences.json). The new final-core result is separately traceable and is the current A2g BIDMC input.

**A2 disposition:** BIDMC is final-core reconciled. No unresolved scientific A2 discrepancy remains from the later timestamp-estimator fix. A3 has not started.
