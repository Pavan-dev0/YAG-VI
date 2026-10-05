# A2g BIDMC difference diagnosis

**Disposition: STALE AUDIT CONFIRMED.** The stored BIDMC report is an earlier scanner result; the comparison does not show a scanner regression. The stored audit and marker remain unchanged. BIDMC is stale-audit confirmed and reconciled for A2g using the preserved current-core comparison result; historical evidence remains unchanged.

## Difference groups

| Category | Count | Interpretation |
|---|---:|---|
| Total exact JSON field differences | `{value: 1711, depth: exact}` | Difference-artifact count; includes repeated fields. |
| Stream fields absent from stored output | `{value: 848, depth: exact}` | Older output lacks these sampled fields. |
| Stream depth-tag differences | `{value: 424, depth: exact}` | Sampling-depth label wording changed. |
| Stream sampled interval/rate values | `{value: 106, depth: exact}` | Floating-point sampled estimates differ at low precision. |
| Channel empirical-rate values | `{value: 276, depth: exact}` | Sampled values differ by at most `{value: 7.16120795e-07, depth: sampled}` Hz. |
| Channel sampled-rate list lengths | `{value: 5, depth: exact}` | Current result contains additional sampled estimates. |
| Aggregate sampled modal-rate fields | `{value: 52, depth: exact}` | Differences in aggregate sampled-rate lists. |

The `{value: 1711, depth: exact}` JSON paths are dependent field differences, not `{value: 1711, depth: exact}` independent scientific findings. Subject, session, and unique-hour totals match. Current signal rates cluster around `{value: 125, depth: header-derived}` Hz. No tolerance was applied to hide field differences.

## Representative examples

- `channels.ABP.empirical_timestamp_rates_hz_by_stream_kind.signals[0].value`: stored `{value: 124.99999891163125, depth: sampled(timestamp rows)}` Hz; recomputed `{value: 124.99999898860949, depth: sampled(timestamp rows)}` Hz.
- `streams[0].sampled_timestamp_summary.rate_hz.value`: stored `{value: 125.00000017794382, depth: sampled(timestamp rows)}` Hz; recomputed `{value: 124.99999956793191, depth: sampled(4/4)}` Hz.
- Current output includes `sampled_timestamp_tokens`, `sampled_categorical_values`, and `sampled_glucose_metrics`; these fields are absent from the stored report.
- The complete old/new field list is in [A2g_BIDMC_scientific_differences.json](A2g_BIDMC_scientific_differences.json).

## Root cause and code path

The stored `BIDMC.json` provenance identifies source commit `f1cda76` and runner label `a2a-framework-9`. The runner label does not identify source content. At the A2f checkpoint, commit `4a0c118`, the scanner output includes sampled tokens, categorical summaries, glucose metrics, and timestamp endpoints absent from the stored report. The stored report predates these scanner changes despite the same coarse version label.

The responsible current paths are `src/yagvi/tools/a2a.py::_chunked_member_scan`, `_lines_for_parse`, `_sample_arrays`, and `_timestamp_summary`. The numeric fast path parses timestamps as float64; the previous string parsing and current numeric parsing produce tiny low-order differences in regression-derived rates. Updated line-window handling also retains complete sampled rows. Evidence shows the stored output is stale in sampled coverage/schema and numeric representation; it does not show a changed BIDMC modality, subject/session/hour total, or signal rate class.

**Classification:** C — stale stored audit relative to the current shared scanner. This is not evidence of a scanner regression. The exact comparison counts missing fields and floating-point details as differences; no comparison tolerance was introduced.

## Correction and verification

No BIDMC-specific scanner or comparison-code correction was justified. A separate gap-estimation defect was later identified in the shared timestamp estimator while reconciling CGMacros; it was corrected and covered by focused regressions. The final shared core version is recorded in `marker_reconciliation.md`. The existing current-core BIDMC scan completed in `{value: 10.786084, depth: exact}` seconds, below the `{value: 1200, depth: exact}` second Rule 9 limit. Its output is preserved at `/tmp/a2g_BIDMC_recomputed.json`; the stored report and marker were not overwritten. `pytest -q tests/test_a2a.py` passed `{value: 16, depth: exact}` tests; one NumPy conversion warning was emitted by the ragged-row fallback fixture. No new BIDMC scan was needed.

## A2g control

BIDMC state: **STALE AUDIT CONFIRMED** and reconciled using the preserved current-core result. The later gap-estimator fix is disclosed in `marker_reconciliation.md`; no BIDMC rerun was performed. A2g continuation used current-core results for MHEALTH, CGMacros, and D1NAMO within Rule 12. Historical audit and marker remain unchanged. No raw data were modified; A3 was not started.
