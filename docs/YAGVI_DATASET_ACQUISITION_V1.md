# YAG-VI Dataset Acquisition — v1

This is the first acquisition registry for the 150M YAG-VI research pipeline.

## Tiers

- T1: physiological self-supervised pretraining
- T2: physiological supervised tasks
- T3: paired physiological + glucose/CGM supervision
- T3b: glucose dynamics/context without high-rate wearable waveforms
- V: validation-only datasets

## First rule

Do not merge everything blindly. Every dataset gets an adapter into the canonical YAG-VI format, with subject/session provenance and explicit modality availability masks.

## Priority

### Download / inspect first
1. MHEALTH
2. BIDMC PPG and Respiration
3. PPG-DaLiA
4. WESAD
5. BIG IDEAs v1.1.3
6. CGMacros
7. D1NAMO
8. HUPA-UCM

### Large datasets to acquire after storage/access checks
9. MIMIC-IV Waveform
10. CAP Sleep

### Access / credentials / terms to handle in parallel
11. MIMIC-IV-ECG
12. DiaTrend
13. T1DiabetesGranada
14. Glucose-ML component datasets

### Important source

VitalDB is a particularly useful T1/T2 source because its official API provides 6,388 cases from 6,090 patients, waveforms up to 500 Hz, and CC BY 4.0 data access. See the official API documentation before bulk acquisition.

## Storage warning

Raw physiological corpora can become very large. Keep raw data immutable, and create processed/sharded formats separately. Do not attempt to load the corpus fully into 8 GB RAM.

## Current verified facts

- PPG-DaLiA: 15 subjects; UCI lists it as CC BY 4.0 and a 2.7 GB download.
- WESAD: 15 subjects with BVP, ECG, EDA, EMG, respiration, temperature and 3-axis acceleration.
- MHEALTH: 10 volunteers, 23 sensor channels including 2-lead ECG and inertial channels; UCI lists a 72.1 MB download.
- BIDMC: 53 recordings with ECG, PPG and respiration plus HR/PR/SpO2 references; 207.7 MB uncompressed.
- MIMIC-IV Waveform v0.1.0: 198 patients/200 records in the current public release; 12.8 GB.
- CAP Sleep: 108 polysomnographic recordings; 40.1 GB.
- BIG IDEAs v1.1.3: 16 participants, 8–10 days each, wearable BVP/ACC/EDA/temp/HR/IBI plus Dexcom CGM; 4.7 GB ZIP / 34.1 GB uncompressed.
- CGMacros: 45 participants, approximately 10 days each, two CGMs plus Fitbit and meal/nutrition data.
- D1NAMO: 29 participants; ECG, breathing, accelerometry, glucose and food annotations.
- DiaTrend: 54 T1D patients; 27,561 days of CGM and 8,220 days of pump data.
- T1DiabetesGranada: 736 T1D patients and 22,671,708 continuous glucose records.
- Glucose-ML is a collection/harmonization layer spanning multiple diabetes datasets; do not double-count component datasets.

## Next step

After acquisition, compute actual:
subjects, continuous hours, modality coverage, sampling-rate coverage, valid windows, and redundancy.

Those measured quantities determine the final token budget and the 10M/40M/150M capacity ladder.
