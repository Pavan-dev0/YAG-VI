# A2a timing report

Configured worker count: {value: 1, depth: exact}

The runtime projection uses the largest eligible member, fully streamed once as part of the audit, with only selected fixed size chunks parsed. Projection is total eligible uncompressed bytes divided by that member's end to end measured audit throughput. Remaining members are not processed when the projection exceeds configured limit {value: 1200, depth: exact} seconds.

The file type rate combines one pass decompression, byte level row counting, and sampled NumPy parsing. Dataset elapsed time is also recorded; projection is an estimate, not a guarantee.

## Throughput by stage and file type

| Dataset | Stage | Type | Bytes | Seconds | MB/s |
|---|---|---|---:|---:|---:|
| bidmc | stream_decompress_count_sample_parse | .csv | {value: 153328190, depth: exact} | {value: 13.016732, depth: exact} | {value: 11.779, depth: exact} |
| bidmc | structural_wfdb_headers | .hea | {value: 60524, depth: exact} | {value: 0.022731, depth: exact} | {value: 2.663, depth: exact} |
| bidmc | structural_zip_index | .zip-index | {value: 0, depth: exact} | {value: 0.002702, depth: exact} | not applicable to ZIP directory metadata |

### bidmc: bidmc-ppg-and-respiration-dataset-1.0.0.zip

Sample member: `bidmc-ppg-and-respiration-dataset-1.0.0/bidmc_csv/bidmc_08_Signals.csv`; measured throughput: `{'value': 12.438930550934412, 'depth': 'exact'}`; projected seconds: `{'value': 12.326476892218198, 'depth': 'exact'}`.

Total dataset audit elapsed: {value: 13.087769, depth: exact} seconds.
| mhealth | stream_decompress_count_sample_parse | .log | {value: 226814430, depth: exact} | {value: 3.813753, depth: exact} | {value: 59.473, depth: exact} |
| mhealth | structural_zip_index | .zip-index | {value: 0, depth: exact} | {value: 0.000150, depth: exact} | not applicable to ZIP directory metadata |

### mhealth: mhealth+dataset.zip

Sample member: `MHEALTHDATASET/mHealth_subject1.log`; measured throughput: `{'value': 68.18052375594871, 'depth': 'exact'}`; projected seconds: `{'value': 3.326674796630769, 'depth': 'exact'}`.

Total dataset audit elapsed: {value: 3.817983, depth: exact} seconds.

Parallelism effect: not measured comparatively; this run used {value: 1, depth: exact} worker(s). No sequential versus parallel wall-time comparison was performed.
