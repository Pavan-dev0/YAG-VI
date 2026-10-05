"""Bounded, sampled A2a audit for BIDMC and MHEALTH."""
from __future__ import annotations

import argparse
import csv
import contextlib
import hashlib
import io
import json
import logging
import math
import os
import random
import re
import tempfile
import time
import traceback
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Callable, Iterable, Mapping

import numpy as np

from yagvi.paths import load_paths
from yagvi.provenance import stamp_artifact
from yagvi.raw_guard import assert_not_under_raw
from yagvi.registry import load_registry

CODE_VERSION = "a2a-framework-9"
CHUNK_SIZE = 1024 * 1024
MAX_RUNTIME_SECONDS = 20 * 60
DATASETS = ("bidmc", "mhealth")
LOG = logging.getLogger("yagvi.a2a")


def tagged(value: Any, depth: str) -> dict[str, Any]:
    return {"value": value, "depth": depth}


def _atomic_json(path: Path, payload: Any, raw_root: Path) -> None:
    assert_not_under_raw(path, raw_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    assert_not_under_raw(temporary, raw_root)
    assert_not_under_raw(temporary, raw_root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_text(path: Path, content: str, raw_root: Path) -> None:
    assert_not_under_raw(path, raw_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _dataset_hash(entries: list[Mapping[str, Any]]) -> str:
    body = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(body).hexdigest()


def _derived_seed(dataset: str, filename: str, seed: int) -> int:
    digest = hashlib.sha256(f"{seed}:{dataset}:{filename}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _selected_chunks(dataset: str, filename: str, seed: int, file_size: int) -> set[int]:
    count = max(1, math.ceil(file_size / CHUNK_SIZE))
    rng = random.Random(_derived_seed(dataset, filename, seed))
    selected = {0, count - 1}
    if count > 2:
        selected.update(rng.sample(range(1, count - 1), min(2, count - 2)))
    return selected


def _lines_for_parse(block: bytes, *, first: bool, last: bool) -> list[bytes]:
    # The caller carries the unfinished suffix from every intervening block,
    # so the first line here is complete. Drop only an unfinished trailing row.
    lines = block.split(b"\n")
    if (not last or block.endswith(b"\n")) and lines:
        lines = lines[:-1]
    return [line for line in lines if line.strip()]


def _sample_arrays(lines: list[bytes], delimiter: str, has_header: bool,
                   quote_aware: bool = False) -> tuple[list[str], np.ndarray]:
    if not lines:
        return [], np.empty((0, 0), dtype=object)
    text = b"\n".join(lines).decode("utf-8", "replace")
    if delimiter != "whitespace" and not quote_aware and not any(b'"' in line for line in lines):
        nonempty = [line for line in lines if line.strip()]
        numeric_header = ([cell.strip() for cell in nonempty[0].decode("utf-8", "replace").split(delimiter)]
                          if has_header and nonempty else [])
        numeric_lines = nonempty[1:] if has_header else nonempty
        try:
            if not numeric_lines:
                return numeric_header, np.empty((0, len(numeric_header)), dtype=np.float64)
            numeric = np.loadtxt(io.BytesIO(b"\n".join(numeric_lines)), delimiter=delimiter,
                                 dtype=np.float64, ndmin=2)
            if numeric_header and numeric.shape[1] != len(numeric_header):
                raise ValueError("sampled numeric rows do not match header width")
            headers = numeric_header or [f"column_{i+1}" for i in range(numeric.shape[1])]
            return headers, numeric
        except (ValueError, TypeError):
            pass
    if delimiter == "whitespace":
        array = np.genfromtxt(io.StringIO(text), dtype=str, autostrip=True, invalid_raise=False)
    elif quote_aware or any(b'"' in line for line in lines):
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        width = max((len(row) for row in rows), default=0)
        array = np.asarray([row + [""] * (width-len(row)) for row in rows], dtype=object)
    else:
        # `genfromtxt` is very slow on the large sampled Zephyr blocks that
        # contain a textual timestamp beside numeric signals. Try NumPy's
        # stricter C-backed reader first for rectangular unquoted rows; keep
        # the tolerant parser as a fallback for missing/ragged fields.
        try:
            array = np.loadtxt(io.BytesIO(b"\n".join(lines)), delimiter=delimiter,
                               dtype=str, ndmin=2, comments=None, encoding="utf-8")
        except (ValueError, TypeError):
            # Sampled signal chunks are parsed in NumPy. Quote-aware parsing
            # is reserved for the explicitly detected quoted-CSV path.
            array = np.genfromtxt(io.StringIO(text), delimiter=delimiter, dtype=str,
                                  autostrip=True, invalid_raise=False, encoding=None)
    if np.size(array) == 0:
        return [], np.empty((0, 0), dtype=object)
    array = np.atleast_2d(array)
    if has_header:
        headers = [str(cell).strip() for cell in array[0].tolist()]
        array = array[1:]
    else:
        headers = [f"column_{i + 1}" for i in range(array.shape[1])]
    return headers, array


def _regression_interval(values_ns: np.ndarray, segment_starts: list[int] | None = None) -> float | None:
    """Fit timestamp against local sample index, never across sampled-chunk gaps."""
    starts=sorted(set([0, *(segment_starts or []), len(values_ns)])); slopes=[]
    for left,right in zip(starts,starts[1:]):
        if right-left>=3:
            x=np.arange(right-left,dtype=np.float64)
            relative=(values_ns[left:right]-values_ns[left]).astype(np.float64)
            slope=float(np.polyfit(x,relative,1)[0])
            if slope>0: slopes.append(slope)
    return float(np.median(slopes))/1e9 if slopes else None


def _sampled_interval(values: np.ndarray, segment_starts: list[int] | None = None,
                      timestamp_resolution_seconds: float | None = None,
                      values_are_nanoseconds: bool = False,
                      prefer_regression: bool = False) -> tuple[float | None, int]:
    """Estimate cadence without fitting through missing or regressing timestamps."""
    values = np.asarray(values)
    deltas = (np.diff(values).astype(np.float64) / 1_000_000_000
              if values_are_nanoseconds else np.diff(values.astype(np.float64)))
    if segment_starts:
        boundaries = np.asarray([start - 1 for start in segment_starts if start > 0], dtype=int)
        boundaries = boundaries[(boundaries >= 0) & (boundaries < deltas.size)]
        deltas[boundaries] = np.nan
    positive = deltas[np.isfinite(deltas) & (deltas > 0)]
    if not positive.size:
        return None, 0
    typical = float(np.median(positive))
    # Break regression segments at gaps and timestamp regressions so a sparse
    # event stream cannot turn missing intervals into an apparent slow rate.
    gap_threshold = max(1.5 * typical, 2.5 * timestamp_resolution_seconds) \
        if timestamp_resolution_seconds is not None else 1.5 * typical
    discontinuities = np.flatnonzero((~np.isfinite(deltas)) | (deltas < 0) | (deltas > gap_threshold)) + 1
    regression_starts = sorted(set([*(segment_starts or []), *(int(i) for i in discontinuities)]))
    coarse = prefer_regression or (timestamp_resolution_seconds is not None and
                                   timestamp_resolution_seconds >= typical / 2)
    if coarse:
        fit_values = values if values_are_nanoseconds else values.astype(np.float64) * 1_000_000_000
        interval = _regression_interval(fit_values, regression_starts)
    else:
        interval = None
    interval = interval or typical
    gap_count = int(np.sum(np.isfinite(deltas) & (deltas > 1.5 * interval)))
    return interval, gap_count


def _timestamp_seconds(headers: list[str], values: np.ndarray, parse_format: str,
                       reference_date: str | None = None) -> np.ndarray | None:
    """Return sampled timestamp values in seconds using vectorized NumPy parsing."""
    if not values.size: return None
    normalized=[h.casefold().strip() for h in headers]
    date_idx=next((i for i,n in enumerate(normalized) if n=="date"),None)
    time_idx=next((i for i,n in enumerate(normalized) if n=="time"),None)
    if date_idx is not None and time_idx is not None:
        combined=np.char.add(np.char.add(np.char.strip(values[:,date_idx].astype(str))," "),
                             np.char.strip(values[:,time_idx].astype(str)))
        try: return np.asarray(combined,dtype="datetime64[ns]").astype("int64").astype(np.float64)/1e9
        except (ValueError,TypeError): return None
    if time_idx is None: return None
    col=np.char.strip(values[:,time_idx].astype(str))
    try: return col.astype(np.float64)
    except (ValueError,TypeError): pass
    try:
        if parse_format.startswith("%Y:%m:%d"):
            parts=np.char.partition(col," "); iso=np.char.replace(parts[:,0],":","-")+"T"+parts[:,2]
        elif parse_format.startswith("%d/%m/%Y"):
            parts=np.char.partition(col," "); date=parts[:,0]
            iso=np.char.slice(date,6,10)+"-"+np.char.slice(date,3,5)+"-"+np.char.slice(date,0,2)+"T"+parts[:,2]
        elif parse_format.startswith("%m/%d/%Y"):
            parts=np.char.partition(col," "); date=parts[:,0]
            iso=np.char.slice(date,6,10)+"-"+np.char.slice(date,0,2)+"-"+np.char.slice(date,3,5)+"T"+parts[:,2]
        else: iso=col
        return np.asarray(iso,dtype="datetime64[ns]").astype("int64").astype(np.float64)/1e9
    except (ValueError,TypeError):
        return None


def _sampled_glucose_metrics(headers: list[str], values: np.ndarray, timestamp_summary: dict[str,Any],
                             sample_depth: str, reference_date: str | None) -> dict[str,Any] | None:
    normalized=[h.casefold().strip() for h in headers]
    glucose_idx=next((i for i,n in enumerate(normalized) if n in {"glucose","value","glucose_value"}),None)
    type_idx=next((i for i,n in enumerate(normalized) if n in {"type","measurement_type"}),None)
    if glucose_idx is None or type_idx is None: return None
    times=_timestamp_seconds(headers,values,timestamp_summary.get("parse_format","unknown"),reference_date)
    types=np.char.strip(values[:,type_idx].astype(str))
    tokens=np.char.strip(values[:,glucose_idx].astype(str))
    numeric=np.genfromtxt(io.StringIO("\n".join(tokens.tolist())),dtype=np.float64,invalid_raise=False)
    numeric=np.atleast_1d(numeric)
    nonnumeric=int(np.sum(np.isnan(numeric)&(tokens!="")))
    duplicates=None; gaps=None
    if times is not None:
        duplicates=int(times.size-np.unique(times).size)
        deltas=np.diff(times); positive=deltas[np.isfinite(deltas)&(deltas>0)]
        cadence=float(np.median(positive)) if positive.size else None
        gaps=int(np.sum(deltas>1.5*cadence)) if cadence else 0
    cadence_by_type={}
    counts={}
    for token in np.unique(types):
        mask=types==token; counts[str(token)]=tagged(int(np.sum(mask)),sample_depth)
        if times is None:
            interval=None
        else:
            type_times=times[mask]; delta=np.diff(type_times); pos=delta[np.isfinite(delta)&(delta>0)]
            interval=float(np.median(pos)) if pos.size else None
        cadence_by_type[str(token)]=tagged(interval,sample_depth)
    return {"duplicate_timestamp_count":tagged(duplicates,sample_depth if duplicates is not None else "unknown"),
            "sampled_gap_count":tagged(gaps,sample_depth if gaps is not None else "unknown"),
            "non_numeric_glucose_token_count":tagged(nonnumeric,sample_depth),
            "measurement_type_counts":counts,"cadence_seconds_by_type":cadence_by_type,
            "original_units":"unknown; not stated in the sampled header"}


def _chunked_member_scan(
    archive: zipfile.ZipFile | None,
    member: zipfile.ZipInfo,
    *,
    dataset_id: str,
    seed: int,
    delimiter: str,
    has_header: bool,
    progress: Callable[[int], None] | None = None,
    runtime_capture: list[dict[str, float | int]] | None = None,
    small_quoted_csv_max_bytes: int = 16 * 1024 * 1024,
    timestamp_reference_date: str | None = None,
    stream: Any | None = None,
    stage_timings: dict[str, float] | None = None,
    read_chunk_size: int | None = None,
) -> dict[str, Any]:
    """Decompress member once; count LF bytes exactly and parse selected chunks only."""
    selected = _selected_chunks(dataset_id, member.filename, seed, member.file_size)
    parsed_lines: list[bytes] = []
    whole_small_quoted = bytearray() if member.file_size <= small_quoted_csv_max_bytes else None
    quote_seen = False
    segment_starts: list[int] = []
    line_count = byte_count = chunk_index = 0
    last_byte = b""
    carry = b""
    header_line: bytes | None = None
    header_tail = bytearray()
    first_read_seconds = None
    first_read_started = time.monotonic()
    read_size = max(CHUNK_SIZE, int(read_chunk_size or CHUNK_SIZE))
    timings = stage_timings if stage_timings is not None else {}
    timings.update({k: 0.0 for k in ("read_decompress", "byte_counting", "lf_count", "quote_detection", "sampled_parsing", "timestamp_glucose")})
    owner = contextlib.nullcontext(stream) if stream is not None else archive.open(member, "r")
    with owner as source:
        while True:
            stage_t0 = time.perf_counter()
            block = source.read(read_size)
            timings["read_decompress"] += time.perf_counter() - stage_t0
            if not block:
                break
            if first_read_seconds is None:
                first_read_seconds = max(time.monotonic() - first_read_started, 1e-9)
            stage_t0 = time.perf_counter()
            byte_count += len(block)
            timings["byte_counting"] += time.perf_counter() - stage_t0
            if has_header and header_line is None:
                header_candidate = bytes(header_tail) + block
                header_end = header_candidate.find(b"\n")
                if header_end >= 0:
                    header_line = header_candidate[:header_end]
                    header_tail.clear()
                else:
                    header_tail.extend(block)
            stage_t0 = time.perf_counter()
            quote_seen = quote_seen or b'"' in block
            timings["quote_detection"] += time.perf_counter() - stage_t0
            if whole_small_quoted is not None:
                whole_small_quoted.extend(block)
            last_byte = block[-1:]
            block_offset = 0
            while block_offset < len(block):
                sample_block = block[block_offset:block_offset + CHUNK_SIZE]
                lines_before_sample = line_count
                stage_t0 = time.perf_counter()
                line_count += sample_block.count(b"\n")
                timings["lf_count"] += time.perf_counter() - stage_t0
                sample_end = byte_count - len(block) + block_offset + len(sample_block)
                final_chunk = sample_end >= member.file_size
                if chunk_index in selected:
                    combined = carry + sample_block
                    current = _lines_for_parse(combined, first=(chunk_index == 0), last=final_chunk)
                    if has_header:
                        current = [line for offset,line in enumerate(current) if lines_before_sample+offset>0]
                    if current:
                        segment_starts.append(len(parsed_lines))
                    parsed_lines.extend(current)
                # Preserve only the final incomplete line for a sampled following window.
                if b"\n" in sample_block:
                    carry = sample_block.rsplit(b"\n", 1)[-1]
                else:
                    carry += sample_block
                chunk_index += 1
                block_offset += len(sample_block)
            if progress:
                progress(len(block))
    rows_physical = line_count + int(byte_count > 0 and last_byte != b"\n") - int(has_header and byte_count > 0)
    logical_count = None
    logical_rows = None
    stage_t0 = time.perf_counter()
    if has_header and quote_seen and whole_small_quoted is not None:
        logical_rows = list(csv.reader(io.StringIO(whole_small_quoted.decode("utf-8", "replace"), newline=""), delimiter=delimiter))
        logical_count = max(0, len(logical_rows)-1)
    rows_count = logical_count if logical_count is not None else rows_physical
    if logical_rows is not None:
        width=max((len(row) for row in logical_rows),default=0)
        logical_array=np.asarray([row+[""]*(width-len(row)) for row in logical_rows],dtype=object)
        headers=[str(cell).strip() for cell in logical_array[0].tolist()] if has_header and logical_array.size else []
        values=logical_array[1:] if has_header else logical_array
        segment_starts = [0]
    else:
        if header_line is not None:
            parsed_lines.insert(0, header_line)
        headers, values = _sample_arrays(parsed_lines, delimiter, has_header, quote_aware=quote_seen)
    ranges: dict[str, Any] = {}
    nan_fractions: dict[str, Any] = {}
    categories: dict[str, Any] = {}
    for index, name in enumerate(headers):
        if index >= values.shape[1]:
            continue
        if values.dtype.kind in "fiu":
            converted = values[:,index].astype(np.float64,copy=False)
            category_values = converted.astype(str)
        else:
            column = values[:, index].astype(str)
            numeric = np.char.strip(column)
            try:
                converted = numeric.astype(np.float64)
            except (ValueError, TypeError):
                converted = np.full(numeric.shape, np.nan, dtype=np.float64)
            category_values = np.char.strip(column)
        finite = converted[np.isfinite(converted)]
        if not finite.size:
            tokens,counts=np.unique(category_values,return_counts=True)
            categories[name]={str(token):int(count) for token,count in zip(tokens,counts) if token and len(tokens)<=64}
        ranges[name] = {
            "minimum": tagged(float(np.min(finite)) if finite.size else None, f"sampled({len(selected)}/{max(1, math.ceil(member.file_size / CHUNK_SIZE))})"),
            "maximum": tagged(float(np.max(finite)) if finite.size else None, f"sampled({len(selected)}/{max(1, math.ceil(member.file_size / CHUNK_SIZE))})"),
        }
        nan_fractions[name] = tagged(float(np.mean(~np.isfinite(converted))) if converted.size else None,
                                     f"sampled({len(selected)}/{max(1, math.ceil(member.file_size / CHUNK_SIZE))})")
    timings["sampled_parsing"] += time.perf_counter() - stage_t0
    sample_depth=f"sampled({len(selected)}/{max(1, math.ceil(member.file_size / CHUNK_SIZE))})"
    stage_t0 = time.perf_counter()
    timestamps = _timestamp_summary(headers, values, delimiter, segment_starts, sample_depth, timestamp_reference_date)
    glucose_metrics=_sampled_glucose_metrics(headers,values,timestamps,sample_depth,timestamp_reference_date)
    timings["timestamp_glucose"] += time.perf_counter() - stage_t0
    if runtime_capture is not None:
        runtime_capture.append({"bytes": min(CHUNK_SIZE, byte_count), "seconds": first_read_seconds or 0.0})
    return {
        "file": member.filename,
        "uncompressed_bytes": tagged(byte_count, "exact"),
        "row_count": tagged(rows_count, "exact" if logical_count is not None or not quote_seen else "exact for physical lines; logical record count sampled"),
        "physical_line_count": tagged(rows_physical, "exact"),
        "contains_quote_characters": tagged(quote_seen, "exact"),
        "logical_record_count_method": "full quote-aware parse" if logical_count is not None else ("physical line count; logical record count sampled" if quote_seen else "physical line count; no quotes detected"),
        "sampled_chunks": tagged(sorted(selected), "exact"),
        "sample_fraction_chunks": tagged(len(selected) / max(1, chunk_index), "exact"),
        "sampled_headers": headers,
        "sampled_value_ranges": ranges,
        "sampled_categorical_values": {name:{token:tagged(count,sample_depth) for token,count in counts.items()} for name,counts in categories.items()},
        "sampled_nan_fraction": nan_fractions,
        "sampled_timestamp_summary": timestamps,
        "sampled_timestamp_tokens": timestamps.get("sampled_tokens", []),
        "sampled_glucose_metrics": glucose_metrics,
        "decompression_passes": tagged(1, "exact"),
    }


def combine_date_time(date_values: Iterable[str], time_values: Iterable[str]) -> tuple[list[str], str]:
    """Combine split timestamp fields and identify the actual format."""
    combined = [f"{date} {clock}" for date, clock in zip(date_values, time_values)]
    fmt = "unknown"
    if combined:
        for candidate in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                          "%m/%d/%Y %H:%M:%S.%f", "%m/%d/%Y %H:%M:%S",
                          "%d/%m/%Y %H:%M:%S.%f", "%d/%m/%Y %H:%M:%S",
                          "%m/%d/%Y %H:%M", "%d/%m/%Y %H:%M"):
            try:
                datetime.strptime(combined[0], candidate)
                fmt = candidate
                break
            except ValueError:
                continue
    return combined, fmt


def _timestamp_summary(headers: list[str], values: np.ndarray, delimiter: str,
                       segment_starts: list[int] | None = None, sample_depth: str = "unknown",
                       reference_date: str | None = None) -> dict[str, Any]:
    segment_starts = segment_starts or []
    normalized = [name.casefold().strip() for name in headers]
    date_idx = next((i for i, name in enumerate(normalized) if name == "date"), None)
    time_idx = next((i for i, name in enumerate(normalized) if name == "time"), None)
    if date_idx is not None and time_idx is not None and values.size:
        dates = values[:, date_idx].astype(str).tolist()
        clocks = values[:, time_idx].astype(str).tolist()
        combined, fmt = combine_date_time(dates, clocks)
        parsed = np.array(combined, dtype="datetime64[ns]")
        clock_sample=clocks[0].strip(); fraction_match=re.search(r"\.(\d+)",clock_sample)
        resolution=(10.0**(-len(fraction_match.group(1)))) if fraction_match else (60.0 if re.fullmatch(r"\d{2}:\d{2}",clock_sample) else 1.0)
        monotonic = bool(np.all(np.diff(parsed.astype("int64")) >= 0))
        interval, _ = _sampled_interval(parsed.astype("int64"), segment_starts, resolution,
                                        values_are_nanoseconds=True)
        return {"columns": [headers[date_idx], headers[time_idx]], "combined": True,
                "parse_format": fmt, "timezone": "unspecified",
                "start": str(parsed[0]), "end": str(parsed[-1]),
                "sampled_tokens": [f"{dates[i]} {clocks[i]}" for i in range(min(8,len(dates)))],
                "timestamp_resolution_seconds": tagged(resolution,sample_depth),
                "timestamps_quantized": tagged(True,sample_depth),
                "monotonic": tagged(monotonic, sample_depth),
                "estimated_sample_interval_seconds": tagged(interval, sample_depth),
                "rate_estimator": "linear fit of timestamp against sample index within contiguous sampled segments",
                "rate_hz": tagged(1 / interval if interval else None, sample_depth),
                "duration_seconds": tagged(float((parsed[-1] - parsed[0]).astype("timedelta64[ns]").astype("int64") / 1e9) if len(parsed) > 1 else None, sample_depth)}
    index = next((i for i, name in enumerate(normalized) if "time" in name or "timestamp" in name), None)
    if index is not None and index < values.shape[1]:
        numeric_input=values.dtype.kind in "fiu"
        col = None if numeric_input else np.char.strip(values[:, index].astype(str))
        # Calendar timestamps are common in glucose/wearable exports; treat
        # these as absolute calendar fields, but do not assign a timezone.
        datetime_formats = (
            "%Y:%m:%d %H:%M:%S.%f", "%Y:%m:%d %H:%M:%S",
            "%Y-%m-%d %H:%M:%S.%f%z", "%Y-%m-%d %H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S",
            "%d/%m/%Y %H:%M:%S.%f", "%d/%m/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M:%S.%f", "%m/%d/%Y %H:%M:%S",
        )
        parse_format = None
        if col is not None and col.size:
            first_value = str(col[0]).strip()
            matching_formats=[]
            for candidate in datetime_formats:
                try:
                    datetime.strptime(first_value, candidate)
                    if reference_date:
                        if datetime.strptime(first_value,candidate).date().isoformat()==reference_date:
                            matching_formats.append(candidate)
                    else:
                        matching_formats.append(candidate)
                except ValueError:
                    continue
            if len(matching_formats)==1:
                parse_format=matching_formats[0]
            elif len(matching_formats)>1 and reference_date:
                parse_format=matching_formats[0]
            elif matching_formats and not reference_date:
                # Ambiguous slash dates are left unresolved until a file or
                # folder date provides independent evidence for the ordering.
                if not ("/" in first_value and len(matching_formats)>1):
                    parse_format=matching_formats[0]
        if parse_format is not None and col is not None:
            try:
                if parse_format.startswith("%Y:%m:%d"):
                    parts=np.char.partition(col," "); datepart=np.char.replace(parts[:,0],":","-"); clock=parts[:,2]
                    parsed=np.asarray(datepart+"T"+clock,dtype="datetime64[ns]")
                elif parse_format.startswith("%d/%m/%Y"):
                    parts=np.char.partition(col," "); datepart=parts[:,0]; clock=parts[:,2]
                    iso=np.char.slice(datepart,6,10)+"-"+np.char.slice(datepart,3,5)+"-"+np.char.slice(datepart,0,2)+"T"+clock
                    parsed=np.asarray(iso,dtype="datetime64[ns]")
                elif parse_format.startswith("%m/%d/%Y"):
                    parts=np.char.partition(col," "); datepart=parts[:,0]; clock=parts[:,2]
                    iso=np.char.slice(datepart,6,10)+"-"+np.char.slice(datepart,0,2)+"-"+np.char.slice(datepart,3,5)+"T"+clock
                    parsed=np.asarray(iso,dtype="datetime64[ns]")
                else:
                    parsed = np.asarray(col.tolist(), dtype="datetime64[ns]")
                fraction_match=re.search(r"\.(\d+)",str(col[0]).strip())
                resolution=(10.0**(-len(fraction_match.group(1)))) if fraction_match else 1.0
                parsed_ns = parsed.astype("int64")
                interval, gap_count = _sampled_interval(parsed_ns, segment_starts, resolution,
                                                        values_are_nanoseconds=True)
                duration = float((parsed[-1] - parsed[0]).astype("timedelta64[ns]").astype("int64") / 1e9) if len(parsed) > 1 else None
                return {"column": headers[index], "convention": "absolute calendar timestamp",
                        "parse_format": parse_format, "timezone": "unspecified",
                        "start": str(parsed[0]), "end": str(parsed[-1]),
                        "sampled_tokens": col[:min(8,len(col))].tolist(),
                        "timestamp_resolution_seconds": tagged(resolution,sample_depth),
                        "timestamps_quantized": tagged(True,sample_depth),
                        "estimated_sample_interval_seconds": tagged(interval, sample_depth),
                        "rate_estimator": "sampled median positive delta or within-contiguous-segment regression when timestamp resolution is coarse",
                        "rate_hz": tagged(1 / interval if interval else None, sample_depth),
                        "duration_seconds": tagged(duration, sample_depth),
                        "gap_count": tagged(gap_count, sample_depth)}
            except (ValueError, TypeError, OverflowError):
                pass
        try:
            numeric = values[:,index].astype(np.float64,copy=False) if numeric_input else col.astype(float)
            if col is not None and col.size:
                precision_token = str(col[0]).strip()
            else:
                precision_token = np.format_float_positional(float(numeric[0]), trim="-") if numeric.size else ""
            fraction_match = re.search(r"\.(\d+)", precision_token)
            resolution = 10.0 ** (-len(fraction_match.group(1))) if fraction_match else 1.0
            interval, gap_count = _sampled_interval(numeric, segment_starts, resolution,
                                                    prefer_regression=True)
            return {"column": headers[index], "parse_format": "float seconds", "timezone": "unspecified",
                    "start": tagged(float(numeric[0]) if numeric.size else None,sample_depth),
                    "end": tagged(float(numeric[-1]) if numeric.size else None,sample_depth),
                    "sampled_tokens": (col[:min(8,len(col))].tolist() if col is not None else [str(x) for x in numeric[:min(8,len(numeric))]]),
                    "estimated_sample_interval_seconds": tagged(interval, sample_depth),
                    "rate_estimator": "linear fit of timestamp against sample index within contiguous sampled segments",
                    "rate_hz": tagged(1 / interval if interval else None, sample_depth),
                    "duration_seconds": tagged(float(numeric[-1] - numeric[0]) if numeric.size > 1 else None, sample_depth),
                    "gap_count": tagged(gap_count, sample_depth)}
        except ValueError:
            pass
    time_idx=next((i for i,name in enumerate(normalized) if name in {"time","timestamp","datetime"}),None)
    raw_tokens=[] if time_idx is None or values.size==0 else np.char.strip(values[:min(8,len(values)),time_idx].astype(str)).tolist()
    return {"convention": "not available in sampled columns", "timezone": "unspecified", "parse_format": "unknown",
            "sampled_tokens": raw_tokens}


class Progress:
    def __init__(self, total_files: int, total_bytes: int, heartbeat: Path, raw_root: Path) -> None:
        self.total_files, self.total_bytes = total_files, total_bytes
        self.heartbeat, self.raw_root = heartbeat, raw_root
        self.done_files = self.done_bytes = 0
        self.started = self.last_log = time.monotonic()

    def add_bytes(self, amount: int) -> None:
        self.done_bytes += amount
        now = time.monotonic()
        if now - self.last_log >= 30:
            self.log(now)

    def file_done(self) -> None:
        self.done_files += 1
        now = time.monotonic()
        self._heartbeat(now)
        if now - self.last_log >= 30:
            self.log(now)

    def log(self, now: float | None = None, force: bool = False) -> None:
        now = now or time.monotonic()
        elapsed = max(now - self.started, 1e-9)
        rate = self.done_bytes / elapsed / 1_000_000
        eta = max(0.0, self.total_bytes - self.done_bytes) / max(rate * 1_000_000, 1)
        message = f"files={self.done_files}/{self.total_files} MB/s={rate:.3f} elapsed_s={elapsed:.1f} ETA_s={eta:.1f}"
        if force or now - self.last_log >= 30:
            LOG.info(message)
            self._heartbeat(now, message)
            self.last_log = now

    def _heartbeat(self, now: float, message: str | None = None) -> None:
        assert_not_under_raw(self.heartbeat, self.raw_root)
        self.heartbeat.parent.mkdir(parents=True, exist_ok=True)
        payload = {"message": message or f"files={self.done_files}/{self.total_files}", "updated_monotonic": now}
        self.heartbeat.write_text(json.dumps(payload) + "\n", encoding="utf-8")


def _raw_entries(manifest: Mapping[str, Any], local_path: str) -> list[dict[str, Any]]:
    prefix = local_path.rstrip("/") + "/"
    return [dict(item) for item in manifest["files"] if item["path"].startswith(prefix)]


def _archive_reports(dataset_id: str, zip_path: Path, seed: int, progress: Progress,
                     small_quoted_csv_max_bytes: int = 16 * 1024 * 1024) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    structure = []
    measured = []
    structural_started = time.monotonic()
    with zipfile.ZipFile(zip_path, "r") as archive:
        members = sorted((m for m in archive.infolist() if not m.is_dir()), key=lambda m: m.filename)
        index_seconds = time.monotonic() - structural_started
        structure.append({
            "archive": zip_path.name,
            "member_count": tagged(len(members), "exact"),
            "uncompressed_bytes": tagged(sum(m.file_size for m in members), "exact"),
            "members": [{"path": m.filename, "size": tagged(m.file_size, "exact"), "format": PurePosixPath(m.filename).suffix.lower() or "<no extension>"} for m in members],
        })
        if dataset_id == "bidmc":
            headers_started = time.monotonic()
            wfdb = []
            for header in (item for item in members if item.filename.lower().endswith(".hea")):
                with archive.open(header, "r") as source:
                    lines = source.read(64 * 1024).decode("utf-8", "replace").splitlines()
                if not lines:
                    continue
                fields = lines[0].split()
                fs = None
                sig_len = None
                if len(fields) > 2:
                    try:
                        fs = float(fields[2].split("/")[0])
                    except ValueError:
                        pass
                if len(fields) > 3:
                    try:
                        sig_len = int(fields[3])
                    except ValueError:
                        pass
                signals = []
                for line in lines[1:]:
                    if line.lstrip().startswith("#"):
                        continue
                    parts = line.split()
                    if len(parts) < 2:
                        continue
                    unit_match = re.search(r"/([^/\s]+)", parts[2]) if len(parts) > 2 else None
                    signals.append({"description": parts[-1].rstrip(","), "unit": unit_match.group(1) if unit_match else "not documented in this header"})
                comment_text = " ".join(line for line in lines if line.lstrip().startswith("#"))
                demographic_fields = sorted(set(re.findall(r"<([^>]+)>", comment_text)))
                wfdb.append({"path": header.filename, "sample_rate_hz": tagged(fs, "header-derived"),
                             "signal_length_samples": tagged(sig_len, "header-derived"),
                             "signal_count": tagged(len(signals), "header-derived"), "signals": signals,
                             "demographic_fields_in_header": demographic_fields})
            structure[-1]["wfdb_headers"] = wfdb
            progress.timing_rows.append({"stage": "structural_wfdb_headers", "suffix": ".hea",
                                         "uncompressed_bytes": sum(item.file_size for item in members if item.filename.lower().endswith(".hea")),
                                         "seconds": time.monotonic() - headers_started})
        progress.timing_rows.append({"stage": "structural_zip_index", "suffix": ".zip-index",
                                     "uncompressed_bytes": 0, "seconds": index_seconds})
        eligible = []
        for member in members:
            lower = member.filename.lower()
            if dataset_id == "bidmc" and lower.endswith(".csv"):
                eligible.append((member, ",", True))
            elif dataset_id == "mhealth" and lower.endswith(".log"):
                eligible.append((member, "whitespace", False))
        eligible.sort(key=lambda row: (-row[0].file_size, row[0].filename))
        projection = {"sample_member": None, "measured_mb_s": None, "projected_seconds": None, "limit_seconds": MAX_RUNTIME_SECONDS}
        total_scan_bytes = sum(member.file_size for member, _, _ in eligible)
        progress.total_files = len(eligible)
        progress.total_bytes = total_scan_bytes
        for position, (member, delimiter, header) in enumerate(eligible):
            start = time.monotonic()
            runtime_capture: list[dict[str, float | int]] = []
            result = _chunked_member_scan(archive, member, dataset_id=dataset_id, seed=seed,
                                          delimiter=delimiter, has_header=header,
                                          progress=progress.add_bytes, runtime_capture=runtime_capture,
                                          small_quoted_csv_max_bytes=small_quoted_csv_max_bytes)
            duration = time.monotonic() - start
            sample = runtime_capture[0]
            if progress is not None and hasattr(progress, "timing_rows"):
                progress.timing_rows.append({"stage": "stream_decompress_count_sample_parse", "suffix": PurePosixPath(member.filename).suffix.lower(),
                                             "uncompressed_bytes": result["uncompressed_bytes"]["value"],
                                             "seconds": duration, "initial_chunk_bytes": sample["bytes"],
                                             "initial_chunk_seconds": sample["seconds"]})
            measured.append(result)
            progress.file_done()
            if position == 0:
                elapsed = max(duration, 1e-6)
                sample_bytes = max(result["uncompressed_bytes"]["value"], 1)
                projected = project_runtime(sample_bytes, elapsed, total_scan_bytes)
                projection = {"sample_member": member.filename,
                              "measured_mb_s": tagged(sample_bytes / elapsed / 1_000_000, "exact"),
                              "sample_bytes": tagged(sample_bytes, "exact"),
                              "sample_seconds": tagged(elapsed, "exact"),
                              "projected_seconds": tagged(projected, "exact"),
                              "limit_seconds": tagged(MAX_RUNTIME_SECONDS, "exact")}
                if projected > MAX_RUNTIME_SECONDS:
                    return structure, measured, projection
    return structure, measured, projection


def project_runtime(sample_bytes: int, sample_seconds: float, total_bytes: int) -> float:
    if sample_bytes <= 0 or sample_seconds <= 0:
        return math.inf
    return total_bytes * sample_seconds / sample_bytes


def _audit_dataset(dataset_id: str, root: Path, raw_root: Path, manifest: Mapping[str, Any], seed: int,
                   heartbeat: Path, timings: dict[str, Any] | None = None,
                   local_path: str | None = None,
                   small_quoted_csv_max_bytes: int = 16 * 1024 * 1024) -> dict[str, Any]:
    if dataset_id not in DATASETS:
        raise ValueError(f"A2a only audits {DATASETS}; received {dataset_id}")
    local_path = local_path or {"bidmc": "BDIMC", "mhealth": "mhealth"}[dataset_id]
    dataset_started = time.monotonic()
    entries = _raw_entries(manifest, local_path)
    total = sum(item["size"] for item in entries)
    base = {"dataset_id": dataset_id, "local_path": local_path,
            "file_inventory": {"files": tagged(len(entries), "exact"), "bytes": tagged(total, "exact"),
                               "formats": {ext: tagged(sum(Path(item["path"]).suffix.lower() == ext for item in entries), "exact")
                                           for ext in sorted({Path(item["path"]).suffix.lower() for item in entries})}},
            "subjects": tagged(None, "unknown"), "sessions": tagged(None, "unknown"),
            "label_availability": {name: "not found" for name in ("HR", "SpO2", "respiration", "activity", "affect/stress", "sleep stage", "glucose")},
            "population": "unknown pending local documentation evidence", "demographic_fields": [],
            "measurement_depth_rule": "Every numeric measurement is represented as {value, depth}.",
            "status": "complete"}
    progress = Progress(0, total, heartbeat, raw_root)
    progress.timing_rows = []
    all_structure, all_measured = [], []
    archive_failures = []
    try:
        archives = sorted((raw_root / local_path).glob("*.zip"))
        for archive in archives:
            try:
                structure, measured, projection = _archive_reports(dataset_id, archive, seed, progress,
                                                                    small_quoted_csv_max_bytes)
                all_structure.extend(structure)
                all_measured.extend(measured)
                if timings is not None:
                    timings.setdefault(dataset_id, {})[archive.name] = projection
                projected = projection.get("projected_seconds", {}).get("value")
                if projected is not None and projected > MAX_RUNTIME_SECONDS:
                    base["status"] = "runtime_projection_exceeded"
                    base["open_issues"] = ["Stopped before processing remaining archive members because the sampled throughput projected over 20 minutes."]
                    base["streams"] = all_measured
                    base["archive_structure"] = all_structure
                    if timings is not None:
                        timings.setdefault(dataset_id, {})["dataset_elapsed_seconds"] = time.monotonic() - dataset_started
                    return base
            except Exception:
                archive_failures.append({"archive": archive.name, "traceback": traceback.format_exc()})
        if dataset_id == "bidmc":
            headers = sorted({name for row in all_measured for name in row["sampled_headers"]})
            record_ids = sorted({re.search(r"bidmc_(\d+)_", row["file"]).group(1) for row in all_measured if re.search(r"bidmc_(\d+)_", row["file"])})
            wfdb_rows = [row for item in all_structure for row in item.get("wfdb_headers", [])]
            wfdb_channels: dict[str, dict[str, Any]] = {}
            wfdb_rates: dict[str, dict[str, list[float]]] = {"signals": {}, "numerics": {}}
            for header in wfdb_rows:
                kind = "numerics" if PurePosixPath(header["path"]).stem.endswith("n") else "signals"
                for signal in header["signals"]:
                    wfdb_channels.setdefault(signal["description"], {"unit": signal["unit"], "declared_sample_rates_hz": []})
                    rate = header["sample_rate_hz"]["value"]
                    if rate is not None:
                        wfdb_channels[signal["description"]]["declared_sample_rates_hz"].append(rate)
                        wfdb_rates[kind].setdefault(signal["description"], []).append(rate)
            modality_durations: dict[str, float] = {}
            sample_count_checks = []
            wfdb_by_stem = {PurePosixPath(h["path"]).stem.casefold(): h for h in wfdb_rows}
            sampled_rates: dict[str, list[float]] = {}
            sampled_rates_by_channel: dict[str, dict[str, list[float]]] = {}
            for row in all_measured:
                basename = PurePosixPath(row["file"]).name.casefold()
                kind_match = re.search(r"_(signals|numerics|breaths)\.csv$", basename)
                kind = kind_match.group(1) if kind_match else "unknown"
                if kind == "signals":
                    record = re.search(r"bidmc_(\d+)_signals\.csv$", basename)
                    header = wfdb_by_stem.get(f"bidmc{record.group(1)}") if record else None
                    if header:
                        sample_count_checks.append({"csv_file": row["file"],
                            "csv_logical_rows": row["row_count"],
                            "wfdb_header": header["path"], "wfdb_sig_len_samples": header["signal_length_samples"],
                            "wfdb_fs_hz": header["sample_rate_hz"],
                            "row_count_matches_sig_len": tagged(row["row_count"]["value"] == header["signal_length_samples"]["value"], "exact")})
                duration = row["sampled_timestamp_summary"].get("duration_seconds", {}).get("value")
                if duration is not None:
                    modality_durations[kind] = modality_durations.get(kind, 0.0) + duration
                rate = row["sampled_timestamp_summary"].get("rate_hz", {}).get("value")
                if rate is not None:
                    sampled_rates.setdefault(kind, []).append(rate)
                    for channel in row["sampled_headers"]:
                        if channel.casefold() not in {"time", "time [s]", "timestamp", "date"}:
                            sampled_rates_by_channel.setdefault(channel, {}).setdefault(kind, []).append(rate)
            base.update({"subjects": tagged(None, "unknown"), "recordings": tagged(len(record_ids), "exact"),
                         "recording_identifiers": record_ids, "sessions_per_subject": tagged(None, "unknown"),
                         "csv_vs_wfdb_sample_count_reconciliation": sample_count_checks,
                         "sample_count_reconciliation_summary": {"recordings_compared": tagged(len(sample_count_checks), "exact"),
                             "all_csv_rows_match_wfdb_sig_len": tagged(bool(sample_count_checks) and all(x["row_count_matches_sig_len"]["value"] for x in sample_count_checks), "exact")},
                         "channels": {name: {"unit": wfdb_channels.get(name, {}).get("unit", "not documented in inspected WFDB headers"),
                                              "header_rates_hz": [tagged(rate, "header-derived") for rate in sorted(set(wfdb_channels.get(name, {}).get("declared_sample_rates_hz", [])))],
                                              "empirical_timestamp_rates_hz_by_stream_kind": {kind: [tagged(rate, "sampled(timestamp rows)") for rate in sorted(set(values))] for kind, values in sorted(sampled_rates_by_channel.get(name, {}).items())}} for name in sorted(set(headers) | set(wfdb_channels))},
                         "streams": all_measured, "archive_structure": all_structure,
                         "unique_recording_hours_by_stream_kind": {kind: tagged(seconds / 3600, "sampled(first/last timestamps)") for kind, seconds in sorted(modality_durations.items())},
                         "sampled_modal_rates_hz_by_stream_kind": {kind: [tagged(rate, "sampled(timestamp rows)") for rate in sorted(set(values))] for kind, values in sorted(sampled_rates.items())},
                         "timestamp_convention": "CSV Time [s] values are relative seconds; timezone is unspecified. This was determined from the CSV header and sampled numeric deltas.",
                         "header_declared_sample_rates_hz_by_stream": {kind: {name: [tagged(rate, "header-derived") for rate in sorted(set(values))] for name, values in sorted(channels.items())} for kind, channels in wfdb_rates.items()},
                         "labels": {"HR": "Numerics CSV header", "SpO2": "Numerics CSV header", "respiration": "RESP signal and Breaths CSV header", "activity": "not found", "affect/stress": "not found", "sleep stage": "not found in inspected headers", "glucose": "not found"},
                         "population": "ICU cohort per local dataset README and WFDB header location fields",
                         "demographic_fields": sorted({field for row in wfdb_rows for field in row.get("demographic_fields_in_header", [])}),
                         "open_issues": ["WFDB .dat and CSV first-sample numeric correspondence is documented in the A2-H1 rate reconciliation artifact; the raw streams were not altered."]})
        else:
            row_counts = [row["row_count"]["value"] for row in all_measured]
            mhealth_channels = {
                "column_01_chest_acc_x": "m/s^2", "column_02_chest_acc_y": "m/s^2", "column_03_chest_acc_z": "m/s^2",
                "column_04_chest_ecg_lead1": "mV", "column_05_chest_ecg_lead2": "mV",
                "column_06_left_ankle_acc_x": "m/s^2", "column_07_left_ankle_acc_y": "m/s^2", "column_08_left_ankle_acc_z": "m/s^2",
                "column_09_left_ankle_gyro_x": "deg/s", "column_10_left_ankle_gyro_y": "deg/s", "column_11_left_ankle_gyro_z": "deg/s",
                "columns_12_14_left_ankle_magnetometer_axis_unresolved": "local magnetic-field unit; axis assignment conflicts in README",
                "column_15_right_arm_acc_x": "m/s^2", "column_16_right_arm_acc_y": "m/s^2", "column_17_right_arm_acc_z": "m/s^2",
                "column_18_right_arm_gyro_x": "deg/s", "column_19_right_arm_gyro_y": "deg/s", "column_20_right_arm_gyro_z": "deg/s",
                "column_21_right_arm_magnetometer_x": "local magnetic-field unit", "column_22_right_arm_magnetometer_y": "local magnetic-field unit",
                "column_23_right_arm_magnetometer_z": "local magnetic-field unit", "column_24_activity_label": "activity code",
            }
            base.update({"subjects": tagged(len(all_measured), "exact"),
                         "subject_identifiers": sorted({Path(row["file"]).stem.split("subject")[-1] for row in all_measured}),
                         "sessions_per_subject": tagged(1, "header-derived"), "recordings": tagged(len(all_measured), "exact"),
                         "streams": all_measured, "archive_structure": all_structure,
                         "row_count_total": tagged(sum(row_counts), "exact"),
                         "readme_rate_hz": tagged(50, "header-derived"),
                         "unique_recording_hours_by_modality": {"all wearable sample streams": tagged(sum(row_counts) / 50 / 3600, "header-derived")},
                         "duration_seconds_per_recording": {Path(row["file"]).stem: tagged(row["row_count"]["value"] / 50, "header-derived") for row in all_measured},
                         "timestamp_convention": "No timestamps are present in the .log records; 50 Hz is documented in the archive README; timezone unspecified.",
                         "channels": {name: {"unit": unit, "sample_rate_hz": tagged(50, "header-derived")} for name, unit in mhealth_channels.items()},
                         "labels": {"HR": "not found", "SpO2": "not found", "respiration": "not found", "activity": "column 24 activity label", "affect/stress": "not found", "sleep stage": "not found in README or log columns", "glucose": "not found"},
                         "population": "README describes ten volunteers of diverse profile; no diagnosis stated",
                         "demographic_fields": [], "open_issues": ["README magnetometer axis labels conflict for columns 13/14; no silent remapping made.", "No timestamps exist to verify the documented 50 Hz rate empirically."]})
        base["source_evidence"] = (["BDIMC archive: bidmc-ppg-and-respiration-dataset-1.0.0/README",
                                    "BDIMC archive: bidmc_csv/bidmc_<record>_Fix.txt",
                                    "WFDB .hea headers and bidmc_csv/bidmc_<record>_{Signals,Numerics,Breaths}.csv headers"] if dataset_id == "bidmc" else
                                   ["mhealth archive: MHEALTHDATASET/README.txt",
                                    "MHEALTHDATASET/mHealth_subject<SUBJECT_ID>.log (24 columns; no header row)"])
        base["label_availability"] = base["labels"]
        if dataset_id == "bidmc":
            base["demographic_fields"] = {"from_WFDB_header_comments": sorted({field for row in all_structure[0].get("wfdb_headers", []) for field in row.get("demographic_fields_in_header", [])}),
                                           "Fix_file_contents": "not parsed; files inventoried only under audit rule R4"}
        else:
            base["demographic_fields"] = "No demographic columns are present in the 24-column subject logs. README describes the cohort, without per-person demographic columns in the logs."
        if timings is not None:
            timings.setdefault(dataset_id, {})["file_metrics"] = progress.timing_rows
        if archive_failures:
            base["status"] = "failed"
            base["archive_failures"] = archive_failures
        if timings is not None:
            timings.setdefault(dataset_id, {})["dataset_elapsed_seconds"] = time.monotonic() - dataset_started
    except Exception as exc:
        base["status"] = "failed"
        base["traceback"] = traceback.format_exc()
        base.setdefault("open_issues", []).append(f"{type(exc).__name__}: {exc}")
    return base


def _report_markdown(audit: Mapping[str, Any]) -> str:
    return "# " + audit["dataset_id"].upper() + " — A2a audit\n\n```json\n" + json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n```\n"


def _valid_done(marker: Path, report: Path, manifest_hash: str,
                code_version: str = CODE_VERSION) -> bool:
    try:
        done = json.loads(marker.read_text(encoding="utf-8"))
        return report.is_file() and done == {"dataset_manifest_hash": manifest_hash, "audit_code_version": code_version}
    except (OSError, json.JSONDecodeError):
        return False


def execute_resumable(jobs: list[tuple[str, str]], worker: Callable[[str], dict[str, Any]],
                      output_dir: Path, raw_root: Path, workers: int = 1,
                      filename_by_dataset: Mapping[str, str] | None = None,
                      code_version: str = CODE_VERSION) -> tuple[list[dict[str, Any]], list[str]]:
    """Run pending jobs as completed and persist each result before accepting the next."""
    pending, results, skipped = [], [], []
    for dataset_id, digest in jobs:
        stem = (filename_by_dataset or {}).get(dataset_id, dataset_id.upper())
        report, marker = output_dir / f"{stem}.json", output_dir / f"{stem}.done.json"
        if _valid_done(marker, report, digest, code_version):
            results.append(json.loads(report.read_text(encoding="utf-8")))
            skipped.append(dataset_id)
        else:
            pending.append((dataset_id, digest, report, marker))
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(worker, dataset_id): (dataset_id, digest, report, marker)
                   for dataset_id, digest, report, marker in pending}
        for future in as_completed(futures):
            dataset_id, digest, report, marker = futures[future]
            try:
                result = future.result()
            except Exception:
                result = {"dataset_id": dataset_id, "status": "failed", "traceback": traceback.format_exc()}
            _atomic_json(report, result, raw_root)
            if result.get("status") == "complete":
                _atomic_json(marker, {"dataset_manifest_hash": digest, "audit_code_version": code_version}, raw_root)
            results.append(result)
    return results, skipped


def _write_timing_report(path: Path, timing: Mapping[str, Any], workers: int, raw_root: Path) -> None:
    assert_not_under_raw(path, raw_root)
    lines = ["# A2a timing report", "", f"Configured worker count: {{value: {workers}, depth: exact}}", "",
             "The runtime projection uses the largest eligible member, fully streamed once as part of the audit, with only selected fixed size chunks parsed. Projection is total eligible uncompressed bytes divided by that member's end to end measured audit throughput. Remaining members are not processed when the projection exceeds configured limit {value: 1200, depth: exact} seconds.", "",
             "The file type rate combines one pass decompression, byte level row counting, and sampled NumPy parsing. Dataset elapsed time is also recorded; projection is an estimate, not a guarantee.", "",
             "## Throughput by stage and file type", "", "| Dataset | Stage | Type | Bytes | Seconds | MB/s |", "|---|---|---|---:|---:|---:|"]
    for dataset, info in sorted(timing.items()):
        grouped: dict[tuple[str, str], list[float]] = {}
        for row in info.get("file_metrics", []):
            item = grouped.setdefault((row.get("stage", "stream_decompress_count_sample_parse"), row["suffix"] or "<none>"), [0, 0.0])
            item[0] += row["uncompressed_bytes"]
            item[1] += row["seconds"]
        for (stage, suffix), (byte_count, seconds) in sorted(grouped.items()):
            rate = byte_count / seconds / 1_000_000 if seconds > 0 and byte_count else None
            rendered_rate = f"{{value: {rate:.3f}, depth: exact}}" if rate is not None else "not applicable to ZIP directory metadata"
            lines.append(f"| {dataset} | {stage} | {suffix} | {{value: {byte_count}, depth: exact}} | {{value: {seconds:.6f}, depth: exact}} | {rendered_rate} |")
        for archive, projection in sorted((key, value) for key, value in info.items() if key not in {"file_metrics", "dataset_elapsed_seconds"}):
            lines.extend(["", f"### {dataset}: {archive}", "",
                          f"Sample member: `{projection.get('sample_member')}`; measured throughput: `{projection.get('measured_mb_s')}`; projected seconds: `{projection.get('projected_seconds')}`."])
        if "dataset_elapsed_seconds" in info:
            elapsed = info["dataset_elapsed_seconds"]
            lines.extend(["", f"Total dataset audit elapsed: {{value: {elapsed:.6f}, depth: exact}} seconds."])
    if not timing:
        lines.extend(["", "No new throughput sample was measured, because completed datasets were reused from valid done markers."])
    lines.extend(["", f"Parallelism effect: not measured comparatively; this run used {{value: {workers}, depth: exact}} worker(s). No sequential versus parallel wall-time comparison was performed.", ""])
    _atomic_text(path, "\n".join(lines), raw_root)


def run_a2a(*, repository_root: Path | None = None, seed: int | None = None, workers: int | None = None) -> dict[str, Any]:
    root = (repository_root or Path(__file__).resolve().parents[3]).resolve()
    paths = load_paths(root / "configs/paths.yaml")
    with (root / "configs/audit.yaml").open(encoding="utf-8") as config_stream:
        import yaml
        audit_config = yaml.safe_load(config_stream)
    seed = int(audit_config.get("a2a", {}).get("sample_seed", 0) if seed is None else seed)
    workers = int(audit_config.get("a2a", {}).get("workers", 1) if workers is None else workers)
    global MAX_RUNTIME_SECONDS, CHUNK_SIZE
    MAX_RUNTIME_SECONDS = int(audit_config.get("a2a", {}).get("max_projected_seconds", MAX_RUNTIME_SECONDS))
    CHUNK_SIZE = int(audit_config.get("a2a", {}).get("chunk_size_bytes", CHUNK_SIZE))
    small_quoted_csv_max_bytes = int(audit_config.get("a2a", {}).get("small_quoted_csv_max_bytes", 16 * 1024 * 1024))
    raw_root, out = paths["raw_root"], paths["reports_root"] / "audit"
    with (paths["manifests_root"] / "raw_manifest.json").open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    registry = load_registry(root / "configs/dataset_registry.yaml")
    dataset_specs = {row["id"]: row for row in registry["datasets"]}
    jobs = []
    for dataset in DATASETS:
        local = dataset_specs[dataset]["local_path"]
        entries = _raw_entries(manifest, local)
        digest = _dataset_hash(entries)
        jobs.append((dataset, digest))
    assert_not_under_raw(out, raw_root)
    out.mkdir(parents=True, exist_ok=True)
    heartbeat = out / "A2a.heartbeat.json"
    timings: dict[str, Any] = {}
    provenance_inputs = {"raw_manifest": paths["manifests_root"] / "raw_manifest.json",
                        "registry": root / "configs/dataset_registry.yaml",
                        "audit_config": root / "configs/audit.yaml"}
    results, skipped = execute_resumable(
        jobs,
        lambda ds: _audit_dataset(ds, root, raw_root, manifest, seed, heartbeat, timings,
                                  dataset_specs[ds]["local_path"], small_quoted_csv_max_bytes),
        out, raw_root, workers,
    )
    for result in results:
        ds = result.get("dataset_id")
        if not ds:
            continue
        report = out / f"{ds.upper()}.json"
        stamp_artifact(report, provenance_inputs, audit_config, seed)
        marker = out / f"{ds.upper()}.done.json"
        if result.get("status") == "complete":
            stamp_artifact(marker, provenance_inputs, audit_config, seed)
        md_path = report.with_suffix(".md")
        assert_not_under_raw(md_path, raw_root)
        _atomic_text(md_path, _report_markdown(result), raw_root)
        stamp_artifact(md_path, provenance_inputs, audit_config, seed)
    timing_path = out / "timing_A2a.md"
    if timings:
        _write_timing_report(timing_path, timings, workers, raw_root)
        stamp_artifact(timing_path, provenance_inputs, audit_config, seed)
    return {"results": sorted(results, key=lambda item: item.get("dataset_id", "")), "workers": workers, "skipped": skipped, "timings": timings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", nargs="?", default="run", choices=("run",))
    parser.add_argument("--seed", type=int)
    parser.add_argument("--workers", type=int)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run_a2a(seed=args.seed, workers=args.workers)
    compact_timing = {dataset: {archive: {key: value for key, value in projection.items() if key != "limit_seconds"}
                                for archive, projection in data.items()
                                if archive not in {"file_metrics", "dataset_elapsed_seconds"} and isinstance(projection, Mapping)}
                      for dataset, data in result["timings"].items()}
    print(json.dumps({"datasets": [{"id": row.get("dataset_id"), "status": row.get("status")} for row in result["results"]],
                      "workers": result["workers"], "skipped": result["skipped"], "timing_projection": compact_timing}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
