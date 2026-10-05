R1. Two passes.

STRUCTURAL:
- file inventory
- archive member listing from the ZIP central directory or TAR index without extraction
- header parsing for rates, channel names, units and durations
- WFDB .hea
- EDF headers
- CSV header
- documentation files
- label and column inventory including any sleep-related columns

SAMPLED:
- a seeded sample of chunks per recording to verify:
  - sampling rate from timestamp deltas
  - value ranges
  - NaN fraction
  - gaps

Exhaustive flatline, dropout and anomaly scanning is NOT done here; it belongs to phase A5.

R2. Depth tags.

Every number in every report must be tagged as exactly one of:

- exact
- header-derived
- sampled(<fraction>)
- unknown

Never present a sampled number as exact.

R3. Compressed members cannot be randomly accessed.

For a compressed CSV member (ZIP deflate, gzip):

- perform ONE streaming decompression
- read fixed-size byte chunks
- count newlines at byte level for an exact row count
- detect quote characters during that pass. For quoted CSVs at or below the configured small-file limit, fully parse with the quote-aware CSV parser and report logical data records. For larger quoted CSVs, report the physical-line count with the explicit depth tag `exact for physical lines; logical record count sampled`.
- fully parse only:
  - the first chunk
  - a seeded set of other chunks
  - the last chunk, maintained using a rolling buffer
- skip parsing for all other chunks

The configurable `a2a.small_quoted_csv_max_bytes` value defaults to 16 MiB. A physical-line count is never described as an exact logical CSV record count when quoted fields may contain embedded newlines.

For uncompressed files on disk, seek to the sampled chunk offsets instead.

R4. One open per file.

Feed one stream to every consumer.

For example, one pass may produce both general statistics and glucose-specific statistics.

Never reopen or re-decompress an archive or member per question.

Never extract archives to disk.

Non-signal files such as images and documents are listed and counted only; never decode them.

R5. Vectorized parsing only.

Use chunked pandas, pyarrow, or numpy.

No per-row Python loops over signal data.

Pickle files may be loaded one at a time, only after verify_raw passes.

R6. Persist per dataset atomically.

As each dataset finishes:

- write its report to a temporary file
- atomically rename it into place
- write a done-marker containing:
  - the raw-manifest hash of that dataset's files
  - the audit-code version

On rerun, skip datasets with a valid done-marker.

Use as-completed scheduling.

Never use a collect-all completion barrier.

R7. Fault isolation.

If a dataset or archive fails:

- record status "failed"
- record the traceback in its report
- continue with the other datasets

One failure must never block persistence of the others.

R8. Progress.

Every 30 seconds log:

- files done
- files total
- MB/s
- elapsed time
- ETA

Also update a heartbeat file.

R9. Runtime projection.

Before auditing a dataset:

- measure throughput on a small sample
- project total runtime

If projected runtime exceeds 20 minutes:

STOP and report:
- measured throughput
- projected runtime
- proposed reduction

Do not proceed into a long-running audit without an acceptable projection.

R10. Workers.

Dataset-level parallelism is allowed because results are persisted per dataset.

Within a dataset, process archives sequentially by default. A2f has a narrow exception for the PhysioCGM RAW archive audit: it may process different complete archives concurrently with a configured limit of at most eight workers. Two workers are the preferred starting point; four may be selected only when real calibration shows a material additional gain and the two-worker live projection does not support the hard runtime gate. Five to eight workers may be enabled only after lower worker counts' real live projections still exceed the hard gate and a bounded real-member calibration shows a material gain within the RAM budget. One worker owns an archive handle and processes that archive's members sequentially; no archive handle or member stream is shared between workers. The exception is limited to A2f and does not permit concurrency in other phases.

For this exception, each worker streams members and sends actual lifecycle evidence to one coordinator. The coordinator alone writes the R4 SQLite journal, heartbeat, and final reports. Completion still requires EOF, exact uncompressed byte count, and successful ZIP CRC validation. The central-directory inventory determines archive assignment and member order. Final records are sorted by archive and member before aggregation. Work queues and worker results remain bounded so members and archive contents are not accumulated in memory.

Make worker count a configuration value.

Record timing so the effect of worker count can be judged.

Do not assume maximum CPU-thread utilization is optimal.

R11. Timestamps.

Detect separate Date and Time columns BEFORE choosing a timestamp column.

Combine them into one timestamp.

Record the parse format.

Record the time zone as "unspecified" unless the dataset documents it.

Never assume the local time zone.

Add a test fixture that crosses midnight.

R12. Determinism.

Use:

- sorted file lists
- seeded sampling
- seed derived from dataset id and file name
- stable JSON key order
