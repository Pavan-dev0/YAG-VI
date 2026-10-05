# A2g — Audit consolidation / final A2 gate

**Status: PASS.** Consolidation and reconciliation artifacts are complete. Historical audits and markers remain intact; current-core results are separately traceable. BIDMC was verified against the final shared core in [the final-core reconciliation](../audit/A2g_BIDMC_final_core_reconciliation.md). Documented unknowns remain carry-forward items for later phases. A3 has not started and is not started by this gate.

## A2f checkpoint

- A2f run `37659a4f5670f34e7176a92e`, committed checkpoint `4a0c118`: {value: 2, depth: exact} workers, {value: 903.566, depth: exact} seconds, {value: 10, depth: exact} archives, {value: 3327, depth: exact} / {value: 3327, depth: exact} CSV members and {value: 139654253020, depth: exact} uncompressed CSV bytes. Scientific and independent R4 gates passed (`reports/gates/A2f.md`).
- R10 ownership: archive-level work ownership with {value: 1, depth: exact} coordinator-owned R4 journal. PhysioCGM was not rerun for A2g.

## Evidence and reconciliation

- Shared core version: `sha256:4c3a340088f51f1ed846a30eeb50e918b80b5dc94993aa4b046c0a1afd746df4` (`src/yagvi/tools/a2a.py` SHA256). Raw-manifest SHA256: `b4234db46d6f84d31ff03aa70291df4c153c44f6652d8cb43300a5215010f010`.
- All {value: 8, depth: exact} original marker manifest hashes match current dataset-scoped manifests. BIG IDEAs hash scope includes the audited extracted tree and the duplicate ZIP storage entry, as defined by A2d.
- Current-core audit results exist for BIDMC, MHEALTH, CGMacros, and D1NAMO in `reports/audit/A2g_current_core/`; original report/marker provenance is preserved. PhysioCGM was not rerun. A2c and BIG IDEAs use separate scanner paths and were not rerun.
- The CGMacros cadence/gap regression was fixed in `src/yagvi/tools/a2a.py::_timestamp_summary` via the gap-aware `_sampled_interval` estimator; calendar-gap and quantized high-rate fixtures cover it. BIDMC itself had no scanner regression established; its old report is stale relative to the current schema/sampled parser.
- MHEALTH current scan: {value: 10, depth: exact} subjects and {value: 1215745, depth: exact} rows. CGMacros: {value: 48, depth: exact} CSV members and {value: 687717, depth: exact} rows. D1NAMO: {value: 873, depth: exact} / {value: 873, depth: exact} CSV members completed with zero member failures.
- Runtime projections were within Rule {value: 9, depth: exact} for all reruns: MHEALTH {value: 3.578, depth: sampled(projection)} s; CGMacros {value: 8.482, depth: sampled(projection)} s; D1NAMO {value: 296.819, depth: sampled(projection)} s. Observed D1NAMO duration {value: 331.193, depth: exact} s. The final-core BIDMC scan projected {value: 14.574, depth: sampled(projection)} s after a measured {value: 3,583,173, depth: exact}-byte sample at {value: 10.521, depth: exact} MB/s; observed duration was {value: 13.307, depth: exact} s, below the {value: 1,200, depth: exact}-second Rule {value: 9, depth: exact} limit.
- Audit summary, channel dictionary, anomalies, unresolved unknowns, marker reconciliation, documentation resolution, glucose-paired-hours report and `A2g_validation.json` are emitted under `reports/audit/`.

## A2 results and limits

- Expected audited datasets: {value: 8, depth: exact}; audited current status set includes BIDMC, MHEALTH, CGMacros, PPG-DaLiA, WESAD, BIG IDEAs, D1NAMO, and PhysioCGM. HUPA-UCM remains payload_missing; VitalDB metadata_only; OhioT1DM and DiaTrend excluded.
- Current-core comparisons report representation/schema and sampled-value changes; exact old/new field paths and values are preserved in reconciliation JSON. BIDMC's post-fix result matches the prior scan on recordings, exact row totals, WFDB row-count reconciliation, modality-specific hours, and timestamp convention. Remaining comparison differences are sampled-rate/interval numeric values and exact-list membership changes; no tolerance was used. Historical versions were not overwritten.
- Documentation resolution relies only on prior audit/gate evidence; unsupported claims remain unknown. Raw documentation was not opened.
- Glucose interval overlap is labelled upper bound and separated from data-bearing hours. PhysioCGM interval overlap is unknown because it is not present in the saved A2f audit evidence; no raw rescan was performed.
- Exhaustive flatline/dropout/anomaly scanning is deferred to A5; split assignment remains A7. No A3 work started.

## Validation

- Focused A2a suite after scanner correction: PASS, {value: 18, depth: exact} tests; one expected NumPy ragged-row conversion warning.
- Full suite: PASS, {value: 97, depth: exact} passed plus {value: 40, depth: exact} subtests; one expected NumPy conversion warning.
- `python -m compileall -q src tests`: PASS. `git diff --check`: PASS.
- Deterministic second generation: PASS for deterministic artifact content; volatile run/provenance metadata was excluded from byte-identity comparison.
- Summary values, modality-specific hours, depth-tag lint and no sampled-as-exact lint: PASS.
- Marker/manifest check: PASS, {value: 8, depth: exact} of {value: 8, depth: exact}; documentation matrix: PASS, {value: 17, depth: exact} evidence-or-unknown rows; role table: PASS, {value: 12, depth: exact} audited/registry states.
- End raw verification: PASS (`ok=true`, no added/removed/changed files). Raw data remained unchanged.


## Carry-forward items

- Retain unresolved documentation and sleep-stage questions as recorded in `reports/audit/unresolved_unknowns.md`; resolve them only through R4-compliant evidence at their named later phases. These documented unknowns do not block the A2 audit gate.
- A3 has not started. The roadmap requires the project owner to read the A2 reports before starting A3; this PASS gate does not start that phase.
