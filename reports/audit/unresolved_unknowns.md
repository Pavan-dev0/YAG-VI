# A2 unresolved unknowns

Numbers in this report are dataset-phase identifiers, not measurements; quantitative audit claims remain depth tagged in their source artifacts. Evidence is restricted to existing audit/gate/project records under R4.

| Unknown | What would resolve it | Classification |
|---|---|---|
| Exact mapping of WESAD integer label codes to named conditions | An admissible label mapping already captured in project evidence or documentation handled under the project rules | NEEDED BEFORE A3 label canonicalization |
| PPG-DaLiA ECG and accelerometer physical placement, physiological units, and reference-HR window/shift details | Existing captured documentary evidence or a future R4-compliant approved evidence path | NEEDED BEFORE A3 channel metadata finalization |
| Dataset population descriptions not established in existing project-level/audit evidence (CGMacros, D1NAMO, BIG IDEAs, PhysioCGM; others where marked unknown) | Admissible documentary evidence captured under R4 | INFORMATIONAL unless A3 requires a population field value |
| CGMacros auxiliary-table semantic interpretation beyond the audit-recorded fields | Existing captured documentary evidence | NEEDED BEFORE a later label/feature selection phase |
| BIDMC distinct-person identity and demographic semantics beyond the recorded headers | Existing captured documentation evidence | INFORMATIONAL |
| MHEALTH repeated magnetometer axis label | A corrected authoritative channel definition | NEEDED BEFORE A3 axis naming |
| D1NAMO glucose units, device/placement and timestamp semantics | Existing captured documentary evidence; time zone remains unspecified absent documentation | NEEDED BEFORE glucose-linked alignment in A6 |
| BIG IDEAs interval overlap does not establish actual simultaneous data-bearing time; clock zone unspecified | Within-interval sample localization with admissible audit evidence; absolute alignment requires documented zones | NEEDED BEFORE A6 synchronization |
| PhysioCGM glucose interval-overlap upper bounds are not stored in the A2f audit JSON; only stream data-bearing totals and synchronization start evidence are present | A future rule-compliant consolidation input containing glucose timestamps/intervals; do not rescan for A2g | NEEDED BEFORE A6 synchronization |
| Whether any dataset has usable sleep-stage labels across all files | Existing captured report evidence is incomplete for D1NAMO and PhysioCGM; retain unknown until later admissible evidence | INFORMATIONAL |
| Exhaustive flatline/dropout/anomaly status | A5 audit | NEEDED BEFORE A5 only; explicitly deferred from A2 |
