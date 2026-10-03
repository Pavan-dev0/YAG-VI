# YAG-VI dataset registry

This report is rendered from `configs/dataset_registry.yaml`. Roles are provisional; population is intentionally deferred to A2.

| Dataset | Version | Raw path (relative to `raw_root`) | Access | Payload | Payload files / bytes | Integrity | Provisional role | Manifest files |
|---|---|---|---|---|---:|---|---|---:|
| PPG-DaLiA | not found in dataset folder: verify manually | `ppg-dalia` | available | available | 8 / 385238245 | verified_by_raw_manifest | pretraining and physiological supervision | 8 |
| WESAD | not found in dataset folder: verify manually | `WSEAD` | available | available | 1 / 2612988288 | verified_by_raw_manifest | pretraining and physiological supervision | 1 |
| MHEALTH | not found in dataset folder: verify manually | `mhealth` | available | available | 1 / 75567983 | verified_by_raw_manifest | pretraining and physiological supervision | 1 |
| BIDMC PPG and Respiration | 1.0.0 | `BDIMC` | available | available | 1 / 217902224 | verified_by_raw_manifest | physiological supervision | 1 |
| D1NAMO | not found in dataset folder: verify manually | `d1namo` | available | available | 7 / 10176271852 | verified_by_raw_manifest | glucose-linked | 7 |
| CGMacros | not found in dataset folder: verify manually | `cgmacros` | available | available | 2 / 657187972 | verified_by_raw_manifest | glucose-linked | 2 |
| PhysioCGM | not found in dataset folder: verify manually | `physiocgm_remaining` | available | available | 12 / 9166404953 | verified_by_raw_manifest | glucose-linked | 12 |
| HUPA-UCM | 1 | `hupa_ucm` | available | payload_missing | 0 / 0 | verified_by_raw_manifest | glucose-linked | 1 |
| BIG IDEAs Lab Glycemic Variability and Wearable Device Data v1.1.3 | 1.1.3 | `big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3` | available | available | 131 / 36645551880 | verified_by_raw_manifest | glucose-linked | 131 |
| VitalDB | not found in dataset folder: verify manually | `VitalDB` | metadata_only | not assessed | not applicable | verified_by_raw_manifest_metadata_files_only | registry only | 5 |
| OhioT1DM | not found in dataset folder: verify manually | `ohiot1dm` | excluded_controlled_access_unavailable | not assessed | not applicable | not_assessed_excluded_by_access_policy | excluded | not checked (excluded) |
| DiaTrend | not found in dataset folder: verify manually | `diatrend` | excluded_controlled_access_unavailable | not assessed | not applicable | not_assessed_excluded_by_access_policy | excluded | not checked (excluded) |

## Provenance fields

### PPG-DaLiA

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Registry role is provisional and requires A2 confirmation.

### WESAD

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Registry role is provisional and requires A2 confirmation.

### MHEALTH

- Source: Dataset README identifies the authors and the University of Granada, Department of Computer Architecture and Computer Technology; one author name is not cleanly encoded in the local README output.
- Citation: Banos, O., Garcia, R., Holgado-Terriza, J.A., Damas, M., Pomares, H., Rojas, I., Saez, A., Villalonga, C.: mHealthDroid: a novel framework for agile development of mobile health applications. Proceedings of the 6th International Work-conference on Ambient Assisted Living an Active Ageing (IWAAL 2014), Belfast, United Kingdom, December 2-5 (2014).
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Registry role is provisional and requires A2 confirmation.

### BIDMC PPG and Respiration

- Source: Dataset README: extracted from the MIMIC II matched waveform Database; the README identifies Beth Israel Deaconess Medical Centre as the hospital source.
- Citation: Pimentel, M.A.F. et al. Towards a Robust Estimation of Respiratory Rate from Pulse Oximeters, IEEE Transactions on Biomedical Engineering, 64(8), pp.1914-1923, 2016. DOI: 10.1109/TBME.2016.2613124
- Licence or data-use terms: Dataset README states that modified files are distributed under the PhysioNet terms for distribution of modified data files (https://www.physionet.org/copying.shtml#data); the archive contains a LICENSE file.
- Population: to be filled by A2
- Notes: Registry role is provisional and requires A2 confirmation.

### D1NAMO

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Registry role is provisional and requires A2 confirmation.

### CGMacros

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Registry role is provisional and requires A2 confirmation.

### PhysioCGM

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: RAW archives only; processed archives intentionally not downloaded. Registry role is provisional and requires A2 confirmation.

### HUPA-UCM

- Source: Dataset-local README_DOWNLOAD.txt identifies the official Mendeley dataset page: https://data.mendeley.com/datasets/3hbcscwz44/1
- Citation: Official DOI recorded in dataset-local README_DOWNLOAD.txt: 10.17632/3hbcscwz44.1
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Registry role is provisional and requires A2 confirmation.
- Official source instructions (quoted): > The automated public API did not return direct file URLs. Use the official Mendeley "Download All" control, then place the downloaded archive/files in this directory. Do not use unofficial mirrors.

### BIG IDEAs Lab Glycemic Variability and Wearable Device Data v1.1.3

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: Bundled LICENSE.txt identifies the ODC Attribution License (ODC-By). The license states that database use is subject to its attribution requirements; see the bundled LICENSE.txt for its complete terms.
- Population: to be filled by A2
- Notes: Registry role is provisional and requires A2 confirmation.

### VitalDB

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Metadata CSVs only. Waveform data must not be processed.

### OhioT1DM

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Controlled-access and unavailable. Do not process or use unofficial copies.

### DiaTrend

- Source: not found in dataset folder: verify manually
- Citation: not found in dataset folder: verify manually
- Licence or data-use terms: not found in dataset folder: verify manually
- Population: to be filled by A2
- Notes: Controlled-access and unavailable. Do not process or use unofficial copies.

## Coverage

Coverage checks the configured local directory and verifies that at least one file beneath its exact local path appears in `data/manifests/raw_manifest.json`. Excluded datasets are not checked.

Result: PASS; every available and metadata-only directory is present and covered.
