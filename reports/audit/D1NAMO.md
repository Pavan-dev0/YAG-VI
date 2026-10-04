# D1NAMO A2e audit

Status: **complete**

All report numbers carry one depth tag (`exact`, `header-derived`, `sampled(...)`, or `unknown`). ZIPs were indexed without extraction. JPEGs and non-signal files were listed and counted only.

## Runtime gate

Pilot throughput: {value: 223.190, depth: exact} MB/s; projected: {value: 304.64, depth: exact} seconds; limit: {value: 1200, depth: exact} seconds.

## Archive inventory

| Archive | Role evidence in archive/folder names | Members | Uncompressed bytes | Types |
|---|---|---:|---:|---|
| diabetes_subset_ecg_data.zip | diabetes subset ecg data | {value: 58, depth: exact} | {value: 11758161205, depth: exact} | .csv: {value: 47, depth: exact}, [no extension]: {value: 11, depth: exact} |
| diabetes_subset_pictures-glucose-food-insulin.zip | diabetes subset pictures-glucose-food-insulin | {value: 136, depth: exact} | {value: 251827345, depth: exact} | .csv: {value: 27, depth: exact}, .jpg: {value: 106, depth: exact}, [no extension]: {value: 3, depth: exact} |
| diabetes_subset_sensor_data.zip | diabetes subset sensor data | {value: 246, depth: exact} | {value: 7954601124, depth: exact} | .csv: {value: 235, depth: exact}, [no extension]: {value: 11, depth: exact} |
| healthy_subset_ecg_data.zip | healthy subset ecg data | {value: 86, depth: exact} | {value: 28794027343, depth: exact} | .csv: {value: 84, depth: exact}, [no extension]: {value: 2, depth: exact} |
| healthy_subset_pictures-glucose-food.zip | healthy subset pictures-glucose-food | {value: 306, depth: exact} | {value: 477394481, depth: exact} | .csv: {value: 60, depth: exact}, .jpg: {value: 246, depth: exact} |
| healthy_subset_sensor_data.zip | healthy subset sensor data | {value: 422, depth: exact} | {value: 19485044501, depth: exact} | .csv: {value: 420, depth: exact}, [no extension]: {value: 2, depth: exact} |

Pictures, food, glucose, and insulin roles are indicated by archive/member names. Local documentation member names are inventoried, but document contents were not decoded under R4; statements requiring their contents remain unknown.



Food CSV structure contains a `picture` reference field and a `datetime` field; annotation CSV fields are listed in JSON. Image counts are exact from archive member names. The relationship is structural only: image bytes were not decoded and timestamps were not aligned to image contents. Wearable and glucose timestamps use different lexical formats; both time zones remain unspecified.

## Dataset measurements

Participants: {value: 29, depth: exact} across the two archive-name subsets. Session counts are exact from timestamped folder paths. Detailed identifiers, per-file rows, columns, sampled rates/ranges, glucose types, timestamps, and image counts are in the JSON.

### Sleep labels

{"depth": "unknown", "status": "not established by the sampled CSV headers; documentation contents were not decoded under R4"}

### Open issues

- D1NAMO sensor/sample channel units and placement were not established from sampled headers; local documentation members were inventoried but not decoded per R4.
- Quoted CSVs above the configured small-file limit have physical-line counts; logical record counts are sampled.
