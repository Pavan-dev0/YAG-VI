# A2b timing report

Configured worker count: `{"value": 1, "depth": "exact"}`.

Projection is based on one representative eligible CSV member streamed end-to-end (decompression, exact LF count, and sampled vectorized parse). Its result is reused as audit output; it is not reopened. Projected eligible work is total CSV uncompressed bytes multiplied by sample elapsed time divided by sample member bytes. JPGs are listed only and excluded from payload parsing.

Parallelism was not comparatively measured in A2b; do not infer benefit from configured workers.

## cgmacros

- Throughput sample and projection: `{"eligible_csv_uncompressed_bytes": {"depth": "exact", "value": 46981020}, "limit_seconds": {"depth": "exact", "value": 1200}, "measured_mb_s": {"depth": "exact", "value": 8.19957110922251}, "method": "total eligible CSV uncompressed bytes * first-member end-to-end seconds / first-member uncompressed bytes; the first member is reused, never reread", "projected_seconds": {"depth": "exact", "value": 5.729692367343196}, "sample_elapsed_seconds": {"depth": "exact", "value": 0.15460113500012085}, "sample_member": "CGMacros/CGMacros-036/CGMacros-036.csv", "sample_uncompressed_bytes": {"depth": "exact", "value": 1267663}}`
- Actual CSV scan: bytes `{"value": 46981020, "depth": "exact"}`; elapsed seconds `{"value": 5.563397410973266, "depth": "exact"}`; members `{"value": 48, "depth": "exact"}`; aggregate MB/s `{"value": 8.444663670320308, "depth": "exact"}`.
- ZIP central-directory indexing elapsed: `{"value": null, "depth": "unknown"}` seconds.
- Dataset elapsed: `{"value": 12.033895683001901, "depth": "exact"}` seconds.

## hupa_ucm

No throughput test: no dataset payload eligible for scanning.
