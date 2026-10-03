# A2a timing report

Configured worker count: {value: 1, depth: exact}

The runtime projection uses the largest eligible member, fully streamed once as part of the audit, with only selected fixed size chunks parsed. Projection is total eligible uncompressed bytes divided by that member's end to end measured audit throughput. Remaining members are not processed when the projection exceeds configured limit {value: 1200, depth: exact} seconds.

The file type rate combines one pass decompression, byte level row counting, and sampled NumPy parsing. Dataset elapsed time is also recorded; projection is an estimate, not a guarantee.

## Throughput by stage and file type

| Dataset | Stage | Type | Bytes | Seconds | MB/s |
|---|---|---|---:|---:|---:|
| bidmc | stream_decompress_count_sample_parse | .csv | {value: 153328190, depth: exact} | {value: 15.789161, depth: exact} | {value: 9.711, depth: exact} |
| bidmc | structural_wfdb_headers | .hea | {value: 60524, depth: exact} | {value: 0.005801, depth: exact} | {value: 10.433, depth: exact} |
| bidmc | structural_zip_index | .zip-index | {value: 0, depth: exact} | {value: 0.002654, depth: exact} | not applicable to ZIP directory metadata |

### bidmc: bidmc-ppg-and-respiration-dataset-1.0.0.zip

Sample member: `bidmc-ppg-and-respiration-dataset-1.0.0/bidmc_csv/bidmc_08_Signals.csv`; measured throughput: `{'value': 9.494792669078212, 'depth': 'exact'}`; projected seconds: `{'value': 16.148661202402604, 'depth': 'exact'}`.

Total dataset audit elapsed: {value: 15.846434, depth: exact} seconds.
| mhealth | stream_decompress_count_sample_parse | .log | {value: 226814430, depth: exact} | {value: 3.527519, depth: exact} | {value: 64.299, depth: exact} |
| mhealth | structural_zip_index | .zip-index | {value: 0, depth: exact} | {value: 0.000152, depth: exact} | not applicable to ZIP directory metadata |

### mhealth: mhealth+dataset.zip

Sample member: `MHEALTHDATASET/mHealth_subject1.log`; measured throughput: `{'value': 70.40647158792777, 'depth': 'exact'}`; projected seconds: `{'value': 3.221499741209737, 'depth': 'exact'}`.

Total dataset audit elapsed: {value: 3.531806, depth: exact} seconds.

Parallelism effect: not measured comparatively; this run used {value: 1, depth: exact} worker(s). No sequential versus parallel wall-time comparison was performed.
