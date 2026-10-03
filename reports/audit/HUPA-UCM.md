# HUPA-UCM — A2b audit

```json
{
  "channels": {},
  "dataset_id": "hupa_ucm",
  "demographic_fields": "unknown; not locally auditable without dataset payload",
  "display_name": "HUPA-UCM",
  "duration_seconds": {
    "depth": "unknown",
    "value": null
  },
  "file_inventory": {
    "bytes": {
      "depth": "exact",
      "value": 341
    },
    "files": {
      "depth": "exact",
      "value": 1
    },
    "files_by_path": [
      {
        "path": "hupa_ucm/README_DOWNLOAD.txt",
        "sha256": "21731c302b9a34a02217a8a0a8d4160427b02ae1cfaa66c4ede96b3c2d2fb21e",
        "size_bytes": {
          "depth": "exact",
          "value": 341
        }
      }
    ],
    "formats": {
      ".txt": {
        "depth": "exact",
        "value": 1
      }
    }
  },
  "glucose": {
    "cadence": {
      "depth": "unknown",
      "value": null
    },
    "gaps": "unknown; not locally auditable",
    "range": {
      "depth": "unknown",
      "value": null
    },
    "source": "unknown; not locally auditable",
    "units": "unknown"
  },
  "labels": {
    "HR": "unknown; not locally auditable without dataset payload",
    "SpO2": "unknown; not locally auditable without dataset payload",
    "activity": "unknown; not locally auditable without dataset payload",
    "affect/stress": "unknown; not locally auditable without dataset payload",
    "glucose": "unknown; not locally auditable without dataset payload",
    "respiration": "unknown; not locally auditable without dataset payload",
    "sleep stage": "unknown; not locally auditable without dataset payload"
  },
  "local_evidence": {
    "payload_absent": true,
    "payload_files_present": {
      "depth": "exact",
      "value": 0
    },
    "readme_path": "hupa_ucm/README_DOWNLOAD.txt",
    "readme_text": "HUPA-UCM Diabetes Dataset\nOfficial DOI: 10.17632/3hbcscwz44.1\nOfficial Mendeley dataset page:\nhttps://data.mendeley.com/datasets/3hbcscwz44/1\n\nThe automated public API did not return direct file URLs.\nUse the official Mendeley \"Download All\" control, then place the\ndownloaded archive/files in this directory. Do not use unofficial mirrors.\n"
  },
  "local_path": "hupa_ucm",
  "missing_or_corrupt_sections": "Dataset payload is absent locally; content condition cannot be assessed.",
  "native_sampling_rates_hz": {
    "depth": "unknown",
    "value": null
  },
  "open_issues": [
    "No dataset payload/archive is present under the local HUPA-UCM folder. The README instructs obtaining it through the official Mendeley Download All control; no unofficial source was used."
  ],
  "population": "unknown; not locally auditable without dataset payload",
  "sampled_anomalies": "unknown; no local dataset payload to sample",
  "sessions_per_subject": {
    "depth": "unknown",
    "value": null
  },
  "status": "incomplete_data",
  "subject_identifiers": [],
  "subjects": {
    "depth": "unknown",
    "value": null
  },
  "timestamp_convention": "unknown; no local dataset payload to inspect",
  "unique_recording_hours_by_modality": {}
}
```
