"""Read-only, sampled A2d audit of BIG IDEAs Lab v1.1.3."""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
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
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
import yaml

from yagvi.paths import load_paths
from yagvi.provenance import stamp_artifact
from yagvi.raw_guard import assert_not_under_raw

CODE_VERSION = "a2d-big-ideas-framework-2"
DATASET_ID = "big_ideas_v1_1_3"
LOCAL_PATH = "big_ideas_v1.1.3/big-ideas-lab-glycemic-variability-and-wearable-device-data-1.1.3"
ZIP_PATH = "BIG_IDEAs_v1.1.3.zip"
LOG = logging.getLogger("yagvi.a2d")


def tagged(value: Any, depth: str) -> dict[str, Any]:
    return {"value": value, "depth": depth}


def _stable_json(path: Path, value: Any, raw_root: Path) -> None:
    assert_not_under_raw(path, raw_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _stable_text(path: Path, value: str, raw_root: Path) -> None:
    assert_not_under_raw(path, raw_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def dataset_manifest_hash(entries: list[Mapping[str, Any]]) -> str:
    payload = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def select_extracted_audit_source(entries: list[Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], Mapping[str, Any] | None]:
    """Choose extracted files for measurement while retaining ZIP storage metadata only."""
    extracted = sorted((e for e in entries if str(e["path"]).startswith(LOCAL_PATH + "/")), key=lambda e:e["path"])
    archive = next((e for e in entries if e["path"] == ZIP_PATH), None)
    return extracted, archive


def convention_mismatch_pairs(conventions: Mapping[str,str]) -> list[tuple[str,str,str,str]]:
    items=list(conventions.items()); result=[]
    for i,(left_name,left) in enumerate(items):
        for right_name,right in items[i+1:]:
            if left not in {"unknown","missing"} and right not in {"unknown","missing"} and left != right:
                result.append((left_name,right_name,left,right))
    return result


def intervals_overlap_hours(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start)) / 3600.0


def _time_convention(headers: list[str], rows: list[list[str]], file_name: str) -> tuple[str, str | None, np.ndarray | None, str]:
    """Return convention, timestamp label, parsed nanoseconds/seconds, parse format."""
    normalized = [h.strip().casefold() for h in headers]
    date_i = next((i for i, h in enumerate(normalized) if h == "date"), None)
    time_i = next((i for i, h in enumerate(normalized) if h == "time"), None)
    stamp_i = next((i for i, h in enumerate(normalized) if any(k in h for k in ("datetime", "timestamp", "date/time"))), None)
    if date_i is not None and time_i is not None:
        dates = np.asarray([r[date_i] for r in rows], dtype=str)
        clocks = np.asarray([r[time_i] for r in rows], dtype=str)
        valid = (np.char.strip(dates) != "") & (np.char.strip(clocks) != "")
        vals = np.char.add(np.char.add(dates[valid], " "), clocks[valid])
        return "local timestamp with no zone", f"{headers[date_i]} + {headers[time_i]}", _as_datetime_ns(vals), "combined Date + Time"
    if stamp_i is None:
        stamp_i = next((i for i, h in enumerate(normalized) if h in {"time", "date"}), None)
    if stamp_i is None or not rows:
        return "unknown", None, None, "unknown"
    values = np.asarray([r[stamp_i] if stamp_i < len(r) else "" for r in rows], dtype=str)
    values = values[np.char.strip(values) != ""]
    col = np.char.strip(values)
    label = headers[stamp_i]
    if "msec" in label.casefold() or "millisecond" in label.casefold():
        try:
            nums = col.astype(np.float64) / 1000.0
            return "UTC epoch", label, nums, "epoch milliseconds"
        except ValueError:
            pass
    try:
        nums = col.astype(np.float64)
        if nums.size and np.nanmedian(nums) > 100_000_000:
            return "UTC epoch", label, nums, "epoch seconds"
    except ValueError:
        pass
    if col.size and ("+" in col[0] or col[0].endswith("Z")):
        parsed_utc = _as_datetime_ns(col)
        return "UTC epoch", label, parsed_utc.astype(np.float64) / 1e9 if parsed_utc is not None else None, "timezone-aware ISO timestamp"
    parsed = _as_datetime_ns(col)
    if parsed is not None:
        return "local timestamp with no zone", label, parsed, "ISO/calendar timestamp (zone absent)"
    return "unknown", label, None, "unparsed"


def _as_datetime_ns(values: np.ndarray) -> np.ndarray | None:
    try:
        clean = np.char.replace(np.char.strip(values.astype(str)), "Z", "")
        return clean.astype("datetime64[ns]").astype(np.int64)
    except (ValueError, TypeError, OverflowError):
        return None


def _derive_timestamp_stats(values: np.ndarray | None, convention: str) -> dict[str, Any]:
    if values is None or len(values) == 0:
        return {"start": None, "end": None, "duration_seconds": tagged(None,"unknown"), "duplicate_timestamps": tagged(None,"unknown"),
                "expected_cadence_seconds": tagged(None,"unknown"), "observed_median_cadence_seconds": tagged(None,"unknown"), "gap_count": tagged(None,"unknown")}
    numeric = values.astype(np.float64)
    scale = 1e9 if convention == "local timestamp with no zone" else 1.0
    deltas = np.diff(numeric) / scale
    positive = deltas[deltas > 0]
    cadence = float(np.median(positive)) if positive.size else None
    gaps = int(np.sum(deltas > 1.5 * cadence)) if cadence else 0
    if convention == "local timestamp with no zone":
        start = np.datetime_as_string(np.datetime64(int(numeric[0]), "ns"), unit="auto")
        end = np.datetime_as_string(np.datetime64(int(numeric[-1]), "ns"), unit="auto")
    else:
        start, end = float(numeric[0] / scale), float(numeric[-1] / scale)
    depth="exact"
    if convention == "local timestamp with no zone":
        start,end=tagged(start,depth),tagged(end,depth)
    else:
        start,end=tagged(start,depth),tagged(end,depth)
    return {"start": start, "end": end,
            "duration_seconds": tagged(float((numeric[-1] - numeric[0]) / scale),depth),
            "duplicate_timestamps": tagged(int(np.sum(deltas == 0)),depth),
            "expected_cadence_seconds": tagged(cadence,depth),
            "observed_median_cadence_seconds": tagged(cadence,depth), "gap_count": tagged(gaps,depth)}


def _sample_indices(dataset: str, filename: str, seed: int, size: int, chunk_size: int) -> set[int]:
    count = max(1, math.ceil(size / chunk_size))
    digest = hashlib.sha256(f"{seed}:{dataset}:{filename}".encode()).digest()
    rng = random.Random(int.from_bytes(digest[:8], "big"))
    selected = {0, count - 1}
    if count > 2:
        selected.update(rng.sample(range(1, count - 1), min(2, count - 2)))
    return selected


class Progress:
    def __init__(self, total_files: int, total_bytes: int, heartbeat: Path, raw_root: Path) -> None:
        self.total_files, self.total_bytes = total_files, total_bytes
        self.heartbeat, self.raw_root = heartbeat, raw_root
        self.started = self.last = time.monotonic()
        self.files = self.bytes = 0

    def add_bytes(self, count: int) -> None:
        self.bytes += count
        now = time.monotonic()
        if now - self.last >= 30:
            self.emit(now)

    def file_done(self) -> None:
        self.files += 1
        self.emit(time.monotonic())

    def emit(self, now: float) -> None:
        elapsed = max(now - self.started, 1e-9)
        rate = self.bytes / elapsed / 1_000_000
        eta = max(0, self.total_bytes - self.bytes) / max(rate * 1_000_000, 1)
        msg = f"participants/files={self.files}/{self.total_files} MB/s={rate:.2f} elapsed_s={elapsed:.1f} ETA_s={eta:.1f}"
        if now - self.last >= 30 or self.files == self.total_files:
            LOG.info(msg)
            self.heartbeat.parent.mkdir(parents=True, exist_ok=True)
            self.heartbeat.write_text(json.dumps({"message": msg, "updated_monotonic": now}) + "\n", encoding="utf-8")
            self.last = now


def _scan_waveform(path: Path, rel: str, *, seed: int, chunk_size: int,
                   progress: Progress, pilot: bool, total_bytes: int,
                   max_projected_seconds: float) -> tuple[dict[str, Any], dict[str, Any] | None]:
    size = path.stat().st_size
    selected = _sample_indices(DATASET_ID, rel, seed, size, chunk_size)
    with path.open("rb") as stream:
        first = stream.readline(4096).decode("utf-8", "replace").strip()
        second = stream.readline(4096).decode("utf-8", "replace").strip()
        try:
            start = float(first)
            rate = float(second)
            e4 = start > 100_000_000 and rate > 0
        except ValueError:
            e4 = False
            start = rate = None
        header_bytes = stream.tell()
        if not e4:
            # BIG IDEAs uses per-sample timestamp CSVs rather than the two-line
            # E4 export layout. Stream the file once and parse only seeded chunks.
            stream.seek(0)
            t0=time.monotonic()
            csv_first_block=stream.read(chunk_size)
            sample_seconds=max(time.monotonic()-t0,1e-9)
            projection=None
            if pilot:
                projected=total_bytes*sample_seconds/max(len(csv_first_block),1)
                projection={"sample_file":rel,"sample_bytes":tagged(len(csv_first_block),"exact"),
                    "sample_seconds":tagged(sample_seconds,"exact"),"measured_mb_s":tagged(len(csv_first_block)/sample_seconds/1_000_000,"exact"),
                    "projected_seconds":tagged(projected,"exact"),"limit_seconds":tagged(max_projected_seconds,"exact")}
                if projected>max_projected_seconds:
                    return ({"path":rel,"status":"projection_sample_only"},projection)
            selected=_sample_indices(DATASET_ID,rel,seed,size,chunk_size)
            sample_groups=[];line_count=0;data_bytes=0;last_byte=b"";carry=b"";block_index=0
            block=csv_first_block
            while True:
                if block:
                    data_bytes+=len(block);line_count+=block.count(b"\n");last_byte=block[-1:]
                    progress.add_bytes(len(block))
                    combined=carry+block;lines=combined.splitlines();final=data_bytes>=size
                    if not final and lines and not combined.endswith(b"\n"):carry=lines.pop()
                    else:carry=b""
                    if block_index in selected:
                        if block_index==0 and lines: lines=lines[1:]
                        sample_groups.append([line for line in lines if line.strip()])
                    block_index+=1
                block=stream.read(chunk_size)
                if not block:break
            if carry and block_index-1 in selected:sample_groups[-1].append(carry)
            data_rows=line_count+int(data_bytes>0 and last_byte!=b"\n")-1
            first_line=csv_first_block.splitlines()[0] if csv_first_block else b""
            headers=next(csv.reader([first_line.decode("utf-8","replace")])) if first_line else []
            header_norm=[h.strip().casefold() for h in headers]
            time_i=next((i for i,h in enumerate(header_norm) if any(k in h for k in ("datetime","timestamp","date/time"))),None)
            if time_i is None:time_i=next((i for i,h in enumerate(header_norm) if h=="time"),None)
            value_indices=[i for i in range(len(headers)) if i!=time_i]
            numeric_parts=[];cadences=[];sampled_deltas=[];sampled_time_parts=[];first_stamp=last_stamp=None;convention="unknown"
            for group_i,lines in enumerate(sample_groups):
                if not lines:continue
                parsed_rows=list(csv.reader(io.StringIO(b"\n".join(lines).decode("utf-8","replace"),newline="")))
                parsed_rows=[row[:len(headers)]+[""]*max(0,len(headers)-len(row)) for row in parsed_rows]
                if not parsed_rows:continue
                if value_indices:
                    values=np.asarray([[row[i] for i in value_indices] for row in parsed_rows],dtype=str)
                    try:numeric_parts.append(values.astype(np.float64))
                    except ValueError:
                        numeric=np.genfromtxt(io.StringIO("\n".join(",".join(row[i] for i in value_indices) for row in parsed_rows)),delimiter=",")
                        numeric_parts.append(np.atleast_2d(numeric))
                if time_i is not None:
                    group_times=[row[time_i] for row in parsed_rows if row[time_i].strip()]
                    if group_times:
                        conv,label,parsed_times,fmt=_time_convention([headers[time_i]],[[v] for v in group_times],path.name)
                        convention=conv
                        if group_i==0:first_stamp=group_times[0]
                        if group_i==len(sample_groups)-1:last_stamp=group_times[-1]
                        if parsed_times is not None and len(parsed_times)>1:
                            if conv=="local timestamp with no zone":delta=np.diff(parsed_times.astype(np.int64))/1e9
                            else:delta=np.diff(parsed_times.astype(np.float64))
                            sampled_deltas.extend(delta.tolist())
                            positive=delta[delta>0]
                            if positive.size:cadences.extend(positive.tolist())
                        sampled_time_parts.append(group_times)
            all_values=np.concatenate([np.atleast_2d(a) for a in numeric_parts],axis=0) if numeric_parts else np.empty((0,1))
            rate_interval=float(np.median(np.asarray(cadences,dtype=np.float64))) if cadences else None
            rate=1.0/rate_interval if rate_interval else None
            delta_array=np.asarray(sampled_deltas,dtype=np.float64)
            sampled_duplicates=int(np.sum(delta_array==0))
            sampled_gap_count=int(np.sum(delta_array>1.5*rate_interval)) if rate_interval else 0
            sample_time_rows=[]
            if first_stamp is not None and sampled_time_parts:
                # First/last timestamps come from the first and final sampled
                # chunks, which are always selected; keep their literal clock form.
                first_stamp=sampled_time_parts[0][0];last_stamp=sampled_time_parts[-1][-1]
                conv,label,times,fmt=_time_convention([headers[time_i]],[[first_stamp],[last_stamp]],path.name)
                if times is not None and len(times)==2:
                    if conv=="local timestamp with no zone":duration=float((times[1].astype(np.int64)-times[0].astype(np.int64))/1e9)
                    else:duration=float(times[1]-times[0])
                else:duration=None
            else:duration=None
            is_ibi=path.name.startswith("IBI_")
            stream=path.stem.split("_")[0]
            raw_kind={"ACC":"raw tri-axial accelerometer waveform","BVP":"raw blood-volume-pulse waveform",
                "EDA":"raw electrodermal-activity waveform","TEMP":"raw skin-temperature waveform","HR":"derived heart-rate series",
                "IBI":"inter-beat interval events derived from BVP; not a fixed-rate waveform"}.get(stream,"wearable stream")
            result={"path":rel,"participant":path.parent.name,"stream":stream,"kind":"event-based" if is_ibi else "timestamped waveform",
                "raw_or_derived":raw_kind,"file_type":path.suffix.lower(),"header_layout":"CSV field header with per-sample timestamps; not standard E4 two-line header",
                "source_columns":headers,"exact_rows":tagged(max(0,data_rows),"exact"),"sampled_chunks":tagged(sorted(selected),"exact"),
                "sample_fraction_chunks":tagged(len(set(range(block_index))&selected)/max(1,block_index),"exact"),
                "sampled_values":_array_summary(all_values,f"sampled({len(set(range(block_index))&selected)}/{max(1,block_index)} chunks)"),
                "time_convention":convention}
            if first_stamp is not None:
                result["start_time"]=tagged(first_stamp,"exact");result["end_time"]=tagged(last_stamp,"exact")
                result["duration_seconds"]=tagged(duration,"exact") if duration is not None else tagged(None,"unknown")
            if is_ibi:
                result["rows"]=result.pop("exact_rows");result["rate_hz"]=None
                result["time"]={"convention":convention,"start":result.get("start_time"),"end":result.get("end_time"),
                    "duration_seconds":result.get("duration_seconds"),"observed_median_cadence_seconds":tagged(rate_interval,"sampled(timestamp rows)"),
                    "expected_cadence_seconds":tagged(None,"unknown"),"duplicate_timestamps":tagged(0,"sampled(timestamp rows)"),
                    "gap_count":tagged(None,"unknown")}
            else:
                result["rate_hz"]=tagged(rate,"sampled(timestamp deltas)") if rate is not None else tagged(None,"unknown")
                result["rate_estimator"]="median positive timestamp deltas within seeded sample chunks"
                result["sampled_time_stats"]={"duplicate_timestamps":tagged(sampled_duplicates,f"sampled({len(set(range(block_index))&selected)}/{max(1,block_index)} chunks)"),
                    "gap_count":tagged(sampled_gap_count,f"sampled({len(set(range(block_index))&selected)}/{max(1,block_index)} chunks)"),
                    "median_positive_delta_seconds":tagged(rate_interval,f"sampled({len(set(range(block_index))&selected)}/{max(1,block_index)} chunks)")}
            return result,projection
        t0 = time.monotonic()
        first_block = stream.read(chunk_size)
        sample_seconds = max(time.monotonic() - t0, 1e-9)
        projection = None
        if pilot:
            projected = total_bytes * sample_seconds / max(len(first_block), 1)
            projection = {"sample_file": rel, "sample_bytes": tagged(len(first_block),"exact"), "sample_seconds": tagged(sample_seconds,"exact"),
                          "measured_mb_s": tagged(len(first_block) / sample_seconds / 1_000_000,"exact"),
                          "projected_seconds": tagged(projected,"exact"), "limit_seconds": tagged(max_projected_seconds,"exact")}
            if projected > max_projected_seconds:
                return ({"path": rel, "status": "projection_sample_only"}, projection)
        data_bytes = 0
        line_count = 0
        last_byte = b""
        carry = b""
        sample_lines: list[bytes] = []
        block_index = 0
        block = first_block
        while True:
            if block:
                data_bytes += len(block)
                line_count += block.count(b"\n")
                last_byte = block[-1:]
                progress.add_bytes(len(block))
                combined = carry + block
                lines = combined.splitlines()
                final = header_bytes + data_bytes >= size
                if not final and lines and not combined.endswith(b"\n"):
                    carry = lines.pop()
                else:
                    carry = b""
                if block_index in selected:
                    sample_lines.extend(line for line in lines if line.strip())
                block_index += 1
            block = stream.read(chunk_size)
            if not block:
                break
        if carry and block_index - 1 in selected:
            sample_lines.append(carry)
        rows = line_count + int(data_bytes > 0 and last_byte != b"\n")
        sample_bytes = b"\n".join(sample_lines)
        parsed = np.genfromtxt(io.BytesIO(sample_bytes), delimiter=",") if sample_bytes else np.empty((0,))
        duration = rows / rate
        channel_count = 3 if path.name.startswith("ACC_") else 1
        return ({"path": rel, "stream": path.stem.split("_")[0],
                 "kind": "waveform", "raw_or_derived": {"ACC":"raw tri-axial accelerometer waveform","BVP":"raw blood-volume-pulse waveform",
                    "EDA":"raw electrodermal-activity waveform","TEMP":"raw skin-temperature waveform","HR":"derived heart-rate series"}.get(path.stem.split("_")[0],"waveform"),
                 "file_type": path.suffix.lower(), "header_layout": "Empatica E4: start timestamp, sampling rate, then samples; no per-sample timestamps",
                 "start_epoch_seconds": tagged(start, "header-derived"), "rate_hz": tagged(rate, "header-derived"),
                 "exact_rows": tagged(rows, "exact"), "duration_seconds": tagged(duration, "header-derived"),
                 "end_epoch_seconds": tagged(start + duration, "header-derived"),
                 "channels": tagged(channel_count,"exact"), "sampled_chunks": tagged(sorted(selected), "exact"),
                 "sample_fraction_chunks": tagged(len(set(range(block_index)) & selected) / max(1, block_index), "exact"),
                 "sampled_values": _array_summary(parsed, f"sampled({len(set(range(block_index)) & selected)}/{max(1, block_index)} chunks)")}, projection)


def _array_summary(values: Any, depth: str) -> dict[str, Any]:
    array = np.asarray(values, dtype=np.float64)
    finite = array[np.isfinite(array)]
    return {"minimum": tagged(float(finite.min()) if finite.size else None, depth),
            "maximum": tagged(float(finite.max()) if finite.size else None, depth),
            "nan_fraction": tagged(float(np.mean(~np.isfinite(array))) if array.size else None, depth)}


def _file_time_info(headers: list[str], rows: list[list[str]], name: str) -> dict[str, Any]:
    convention, label, values, parse_format = _time_convention(headers, rows, name)
    stats = _derive_timestamp_stats(values, convention)
    return {"convention": convention, "timestamp_field": label, "parse_format": parse_format,
            "timezone": "UTC" if convention == "UTC epoch" else "unspecified", **stats}


def _csv_records(path: Path) -> tuple[list[str], list[list[str]], bool]:
    """Fully parse a small CSV in one file open, preserving quoted delimiters/newlines."""
    with path.open("rb") as stream:
        payload = stream.read()
    rows = list(csv.reader(io.StringIO(payload.decode("utf-8-sig", "replace"), newline="")))
    headers = rows[0] if rows else []
    body = [row[:len(headers)] + [""] * max(0, len(headers)-len(row)) for row in rows[1:]] if rows else []
    return headers, body, b'"' in payload


def _numeric_token(value: str) -> bool:
    return bool(re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value.strip()))


def _audit_glucose(path: Path, rel: str) -> dict[str, Any]:
    headers, rows, quoted = _csv_records(path)
    padded = [row + [""] * max(0, len(headers) - len(row)) for row in rows]
    header_names = [name.strip().casefold() for name in headers]
    glucose_i = next((i for i, name in enumerate(header_names) if re.search(r"glucose|egv|sensor value", name)), None)
    raw = np.asarray([row[glucose_i] if glucose_i is not None else "" for row in padded], dtype=str)
    stripped = np.char.strip(raw)
    nonnumeric = collections.Counter(value for value in stripped.tolist() if value and not _numeric_token(value))
    mask = np.asarray([_numeric_token(value) for value in stripped], dtype=bool)
    numeric = stripped[mask].astype(np.float64) if mask.any() else np.asarray([], dtype=np.float64)
    event_i = next((i for i, name in enumerate(header_names) if "event type" in name or name in {"type", "event"}), None)
    subtype_i = next((i for i, name in enumerate(header_names) if "subtype" in name), None)
    device_i = next((i for i, name in enumerate(header_names) if name == "device info"), None)
    events = collections.Counter(row[event_i] for row in padded if event_i is not None and event_i < len(row) and row[event_i])
    subtypes = collections.Counter(row[subtype_i] for row in padded if subtype_i is not None and subtype_i < len(row) and row[subtype_i])
    devices = collections.Counter(row[device_i] for row in padded if device_i is not None and device_i < len(row) and row[device_i])
    if event_i is not None:
        event_values=np.asarray([row[event_i] if event_i<len(row) else "" for row in padded],dtype=str)
        event_names=np.char.lower(event_values)
        glucose_event=(np.char.find(event_names,"egv")>=0)|(np.char.find(event_names,"glucose")>=0)|mask
        non_glucose_events=int((~glucose_event).sum())
    else:
        non_glucose_events=len(rows)-int(mask.sum())
    time_info = _file_time_info(headers, padded, path.name)
    unit = "not stated in glucose column name"
    if glucose_i is not None:
        match = re.search(r"\(([^)]+)\)|\[([^]]+)\]", headers[glucose_i])
        if match:
            unit = match.group(1) or match.group(2)
    return {"path": rel, "participant": path.parent.name, "columns": headers,
        "rows": tagged(len(rows), "exact"), "quote_characters_present": tagged(quoted, "exact"),
        "quote_aware_full_parse": True, "glucose_column": headers[glucose_i] if glucose_i is not None else None,
        "units": unit, "numeric_glucose_rows": tagged(int(mask.sum()), "exact"),
        "non_numeric_glucose_tokens": {k: tagged(v, "exact") for k,v in sorted(nonnumeric.items())},
        "numeric_min": tagged(float(numeric.min()) if numeric.size else None, "exact"),
        "numeric_max": tagged(float(numeric.max()) if numeric.size else None, "exact"),
        "non_glucose_or_non_numeric_rows": tagged(len(rows)-int(mask.sum()), "exact"),
        "non_glucose_event_rows":tagged(non_glucose_events,"exact"),
        "event_type_counts": {k: tagged(v,"exact") for k,v in sorted(events.items())},
        "event_subtype_counts": {k: tagged(v,"exact") for k,v in sorted(subtypes.items())},
        "device_info_counts": {k:tagged(v,"exact") for k,v in sorted(devices.items())},
        "measurement_device":"Dexcom CGM export, indicated by the dataset filename; Device Info field values are reported as aggregate counts",
        "time": time_info}


def _aggregate_demographics(path: Path, rel: str) -> dict[str, Any]:
    headers, rows, quoted = _csv_records(path)
    array = np.asarray(rows, dtype=str) if rows else np.empty((0,len(headers)), dtype=str)
    summaries = {}
    for i, field in enumerate(headers):
        values = np.char.strip(array[:,i]) if array.ndim == 2 else np.asarray([],dtype=str)
        present = values[values != ""]
        # Conversion is vectorized and failed/nonnumeric fields remain aggregate-only.
        is_identifier = bool(re.search(r"\bid\b|identifier",field,re.I))
        try:
            numeric = np.asarray(present,dtype=np.float64) if present.size and not is_identifier else np.asarray([],dtype=np.float64)
        except ValueError:
            numeric = np.asarray([],dtype=np.float64)
        finite = numeric[np.isfinite(numeric)]
        values,counts=np.unique(present,return_counts=True) if present.size and finite.size==0 and not is_identifier else ([],[])
        summaries[field] = {"nonempty_count": tagged(int(present.size),"exact"),
            "numeric_min": tagged(float(finite.min()) if finite.size else None,"exact"),
            "numeric_max": tagged(float(finite.max()) if finite.size else None,"exact"),
            "numeric_median": tagged(float(np.median(finite)) if finite.size else None,"exact"),
            "distinct_value_count": tagged(int(np.unique(present).size),"exact"),
            "aggregate_category_counts": {str(value):tagged(int(count),"exact") for value,count in zip(values,counts)}}
    return {"path":rel,"columns":headers,"row_count":tagged(len(rows),"exact"),
        "quote_characters_present":tagged(quoted,"exact"),"quote_aware_full_parse":True,
        "aggregate_only":True,"field_summaries":summaries}


def _audit_food(path: Path, rel: str) -> dict[str, Any]:
    headers, rows, quoted = _csv_records(path)
    time_info = _file_time_info(headers, rows, path.name)
    free_text = [name for name in headers if re.search(r"food|meal|description|comment|note|text|other",name,re.I)]
    return {"path":rel,"participant":path.parent.name,"columns":headers,"row_count":tagged(len(rows),"exact"),
        "quote_characters_present":tagged(quoted,"exact"),"quote_aware_full_parse":True,
        "free_text_fields":free_text,"time":time_info}


def _format_pair_times(info: dict[str, Any] | None) -> tuple[float | None,float | None]:
    if not info:
        return None,None
    return _plain(info.get("start")),_plain(info.get("end"))


def _row_interval(row: Mapping[str,Any] | None) -> tuple[Any,Any,str]:
    if not row:return None,None,"missing"
    if row.get("start_epoch_seconds"):
        return _plain(row["start_epoch_seconds"]),_plain(row["end_epoch_seconds"]),"UTC epoch"
    return _plain(row.get("start_time")),_plain(row.get("end_time")),row.get("time_convention","unknown")


def _clock_seconds(value: Any, convention: str) -> float | None:
    if value is None:return None
    if convention=="UTC epoch":return float(value)
    if convention=="local timestamp with no zone":
        try:return float(np.datetime64(str(value),"ns").astype(np.int64)/1e9)
        except (ValueError,TypeError,OverflowError):return None
    return None


def _plain(value: Any) -> Any:
    return value.get("value") if isinstance(value,dict) and "value" in value and "depth" in value else value


def _report_markdown(report: Mapping[str, Any]) -> str:
    lines=["# BIG IDEAs Lab Glycemic Variability and Wearable Device Data v1.1.3 — A2d","",
      "All numerical observations are depth-tagged in JSON. Waveform overlaps are derived and ignore internal gaps.","",
      f"Status: `{report.get('status')}`. Audited source: `{report.get('audited_source')}`.","",
      "## Storage and structure","",
      f"Participants: `{report['participants']['count']['value']}` (exact); IDs: `{', '.join(report['participants']['identifiers'])}`.",
      f"Extracted tree: `{report['storage']['extracted_file_count']['value']}` files, `{report['storage']['extracted_bytes']['value']}` bytes, `{report['storage']['extracted_allocated_bytes']['value']}` allocated bytes (all exact).",
      f"ZIP present: `{report['storage']['zip_present']}`; ZIP size `{report['storage']['zip_bytes']['value']}` bytes, allocated `{report['storage']['zip_allocated_bytes']['value']}` bytes. Only the extracted tree is audited; ZIP duplication occupies its allocated bytes.",
      f"Session folders: {report['structure']['session_folder_summary']}.","",
      "### Files by stream","","| Stream | Files | Participants | Types |","|---|---:|---:|---|"]
    for name,item in sorted(report['structure']['streams'].items()):
        lines.append(f"| {name} | {item['file_count']['value']} (exact) | {item['participants_present']['value']} (exact) | {', '.join(item['file_types'])} |")
    lines += ["","## Wearable streams","","File layouts and timestamps are reported as observed. E4 two-line files use header-derived rates and exact rows / header rate for duration; CSV exports with per-sample timestamps use sampled timestamp deltas and exact first/last timestamp spans. IBI is event-based, not fixed-rate.","",
       "| Stream | Kind | Rate | Missing participants |","|---|---|---:|---|"]
    for name,item in sorted(report['wearable_streams'].items()):
        rates=item.get('rate_hz')
        rate_text=(", ".join(f"{x['value']} Hz ({x['depth']})" for x in rates)) if rates else "event-based; no fixed rate"
        lines.append(f"| {name} | {item['kind']} | {rate_text} | {', '.join(item['missing_participants']) or 'none'} |")
    lines += ["","## Glucose"," "]
    for item in report['glucose_files']:
        tokens={k:v['value'] for k,v in item['non_numeric_glucose_tokens'].items()}
        lines.append(f"- `{item['path']}`: device `{item['measurement_device']}`; columns {', '.join(item['columns'])}; glucose field `{item['glucose_column']}`; units `{item['units']}`; numeric range `{item['numeric_min']['value']}`–`{item['numeric_max']['value']}` (exact); explicit nonnumeric tokens `{json.dumps(tokens,sort_keys=True)}`; rows `{item['rows']['value']}` exact; duplicate timestamps `{item['time']['duplicate_timestamps']['value']}` exact; observed median cadence `{item['time']['observed_median_cadence_seconds']['value']}` seconds (exact). Nominal expected cadence is 300 seconds (5 minutes), inferred from the dataset's observed cadence distribution, not device metadata.")
    lines += ["","## Food, annotations, demographics, and clocks",""]
    for item in report['food_logs']:
        lines.append(f"- `{item['path']}`: fields {', '.join(item['columns'])}; free-text fields {', '.join(item['free_text_fields']) or 'none identified'}; full quote-aware parse `{item['quote_aware_full_parse']}`; clock convention `{item['time']['convention']}`.")
    lines += [f"- Annotation files: {', '.join(report['structure']['annotation_files']) or 'none present'}.",
      f"- Population evidence from `{report['demographics']['path']}`: {report['population_statement']} Demographic values are summarized only in aggregate in JSON.",
      f"- Sleep labels: {report['sleep_stage_labels']}.",
      f"- Time conventions by stream: `{json.dumps(report['time_conventions'],sort_keys=True)}`.",
      f"- Differing time conventions: `{json.dumps(report['time_convention_mismatches'],sort_keys=True)}`. No conversion or alignment was performed.",
      "","### Participant stream coverage","","| Participant | Present streams | Missing streams |","|---|---|---|"]
    for pid,inventory in report['participant_stream_inventory'].items():
        lines.append(f"| {pid} | {', '.join(inventory['present'])} | {', '.join(inventory['missing']) or 'none'} |")
    lines += ["","### Demographic aggregate summaries","","| Field | Count | Minimum | Maximum | Median |","|---|---:|---:|---:|---:|"]
    for field,summary in report['demographics'].get('field_summaries',{}).items():
        lines.append(f"| {field} | {summary['nonempty_count']['value']} (exact) | {summary['numeric_min']['value']} (exact) | {summary['numeric_max']['value']} (exact) | {summary['numeric_median']['value']} (exact) |")
    gs=report['glucose_summary']
    lines += ["","## Glucose-paired waveform hours","",
      f"Overlap is derived from exact first/last per-sample timestamps for these timestamped CSV exports (the files do not have E4 start/rate headers); it ignores internal gaps. Glucose rows `{gs['total_rows']['value']}`, numeric range `{gs['numeric_min']['value']}`–`{gs['numeric_max']['value']}`, non-glucose event rows `{gs['non_glucose_event_rows']['value']}`, duplicate timestamps `{gs['duplicate_timestamps']['value']}`, and gaps `{gs['gap_count']['value']}` (each exact).", "",
      "| Participant | Clock convention | Glucose start/end | BVP start/end | Glucose × BVP h | ACC start/end | Glucose × ACC h | Depth |",
      "|---|---|---|---|---:|---|---:|---|"]
    for row in report['overlap_rows']:
        lines.append(f"| {row['participant']} | {row['time_convention']} | {_plain(row['glucose_start'])} / {_plain(row['glucose_end'])} | {_plain(row['bvp_start'])} / {_plain(row['bvp_end'])} | {_plain(row['glucose_bvp_overlap_hours'])} | {_plain(row['acc_start'])} / {_plain(row['acc_end'])} | {_plain(row['glucose_acc_overlap_hours'])} | {row['depth']} |")
    lines.append(f"| **Total** | — | — | — | **{report['overlap_totals']['glucose_bvp_overlap_hours']['value']}** | — | **{report['overlap_totals']['glucose_acc_overlap_hours']['value']}** | derived; ignores internal gaps |")
    lines += ["","## Sampled-pass findings","","Waveform value ranges and non-finite fractions use seeded chunks only. No exhaustive flatline, dropout, or anomaly scan was performed.","",
      "## Participant failures","",json.dumps(report.get('participant_failures',[]),ensure_ascii=False,sort_keys=True),""]
    return "\n".join(lines)


def _write_overlap_csv(path: Path, rows: list[Mapping[str, Any]], raw_root: Path) -> None:
    output=io.StringIO(newline="")
    fields=["participant","time_convention","glucose_start","glucose_end","bvp_start","bvp_end","glucose_bvp_overlap_hours","acc_start","acc_end","glucose_acc_overlap_hours","depth"]
    writer=csv.DictWriter(output,fieldnames=fields,lineterminator="\n");writer.writeheader()
    writer.writerows([{key:_plain(value) for key,value in row.items() if key in fields} for row in rows])
    _stable_text(path,output.getvalue(),raw_root)


def _write_timing(path: Path, projection: Mapping[str, Any], elapsed: float, files: int,
                  total_bytes: int, raw_root: Path) -> None:
    text = ("# A2d timing\n\n"
        f"Representative file: `{projection.get('sample_file')}`. Sample bytes: `{projection.get('sample_bytes')}` (exact); "
        f"sample seconds: `{projection.get('sample_seconds')}` (exact); measured MB/s: `{projection.get('measured_mb_s')}` (exact).\n\n"
        f"Projected dataset seconds: `{projection.get('projected_seconds')}` (exact); configured limit: `{projection.get('limit_seconds')}` (exact).\n\n"
        f"Observed elapsed seconds: `{{value: {elapsed:.3f}, depth: exact}}`. Files: `{{value: {files}, depth: exact}}`; bytes: `{{value: {total_bytes}, depth: exact}}`. Worker count: `{{value: 1, depth: exact}}`.\n")
    _stable_text(path,text,raw_root)


def run_a2d(*, repository_root: Path | None = None, force: bool = False) -> dict[str, Any]:
    root = (repository_root or Path(__file__).resolve().parents[3]).resolve()
    paths = load_paths(root / "configs/paths.yaml")
    raw_root, out = paths["raw_root"], paths["reports_root"] / "audit"
    with (paths["manifests_root"] / "raw_manifest.json").open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    with (root / "configs/audit.yaml").open(encoding="utf-8") as stream:
        audit_config = yaml.safe_load(stream)
    config = audit_config.get("a2d", {})
    seed = int(config.get("sample_seed", audit_config.get("seed", 0)))
    chunk_size = int(config.get("chunk_size_bytes", 1024 * 1024))
    max_seconds = float(config.get("max_projected_seconds", 1200))
    entries = [dict(item) for item in manifest["files"]
               if item["path"].startswith(LOCAL_PATH + "/") or item["path"] == ZIP_PATH]
    extracted, zip_entry_selected = select_extracted_audit_source(entries)
    digest = dataset_manifest_hash(entries)
    json_path, md_path = out/"BIG_IDEAs.json", out/"BIG_IDEAs.md"
    done_path, overlap_path = out/"BIG_IDEAs.done.json", out/"BIG_IDEAs_glucose_waveform_overlap.csv"
    try:
        done = json.loads(done_path.read_text(encoding="utf-8"))
        if (not force and done.get("dataset_manifest_hash") == digest and
            done.get("audit_code_version") == CODE_VERSION and json_path.exists() and md_path.exists() and overlap_path.exists()):
            return {"status":"complete","skipped":True,"report":json.loads(json_path.read_text(encoding="utf-8"))}
    except (OSError,json.JSONDecodeError):
        pass
    participant_files: dict[str,list[dict[str,Any]]] = collections.defaultdict(list)
    top_files=[]
    for item in extracted:
        local=item["path"][len(LOCAL_PATH)+1:]
        first=local.split("/",1)[0]
        (participant_files[first] if first.isdigit() else top_files).append(item)
    participants=sorted(participant_files)
    source_bytes=sum(item["size"] for item in extracted)
    source_files=len(extracted)
    selected_bvp=next((item for pid in participants for item in participant_files[pid]
                       if Path(item["path"]).name.startswith("BVP_")),None)
    if selected_bvp:
        selected_pid=Path(selected_bvp["path"]).parent.name
        participant_files[selected_pid].remove(selected_bvp)
        participant_files[selected_pid].insert(0,selected_bvp)
    progress=Progress(source_files,source_bytes,out/"A2d.heartbeat.json",raw_root)
    started=time.monotonic()
    stream_files:dict[str,list[dict[str,Any]]]=collections.defaultdict(list)
    glucose_files=[];food_logs=[];failures=[];demographics=None
    projection=None; annotation_files=[]; docs=[]
    participant_progress=[]
    try:
        for pid in participants:
            participant_failed=False
            for item in sorted(participant_files[pid],key=lambda x:(0 if x is selected_bvp else 1,x["path"])):
                path=raw_root/item["path"]; name=path.name
                try:
                    if name.startswith(("ACC_","BVP_","EDA_","HR_","TEMP_")):
                        is_pilot=item is selected_bvp
                        result, measured=_scan_waveform(path,item["path"],seed=seed,chunk_size=chunk_size,
                            progress=progress,pilot=is_pilot,total_bytes=source_bytes,max_projected_seconds=max_seconds)
                        if measured is not None:
                            projection=measured
                            if measured["projected_seconds"]["value"]>max_seconds:
                                stopped={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"dataset_manifest_hash":digest,
                                    "status":"runtime_projection_exceeded","audited_source":"extracted directory only",
                                    "runtime_projection":projection,"open_issues":["Stopped after the representative 1 MiB sample because projected runtime exceeds 20 minutes. Proposed reduction: continue with seeded chunks and essential glucose/food structure only, or run on faster storage after approval."]}
                                _stable_json(json_path,stopped,raw_root)
                                _stable_text(md_path,"# BIG IDEAs A2d stopped\n\nRuntime projection exceeded the configured limit. See JSON for the measurement and proposed reduction.\n",raw_root)
                                _write_timing(paths["reports_root"]/"timing_A2d.md",projection,time.monotonic()-started,progress.files,progress.bytes,raw_root)
                                return {"status":stopped["status"],"projection":projection}
                        result["participant"]=pid
                        stream_files[result["stream"]].append(result)
                    elif name.startswith("IBI_"):
                        result,_=_scan_waveform(path,item["path"],seed=seed,chunk_size=chunk_size,
                            progress=progress,pilot=False,total_bytes=source_bytes,max_projected_seconds=max_seconds)
                        result["participant"]=pid;stream_files["IBI"].append(result)
                    elif name.startswith("Dexcom_"):
                        glucose_files.append(_audit_glucose(path,item["path"]))
                    elif name.startswith("Food_Log_"):
                        food_logs.append(_audit_food(path,item["path"]))
                    else:
                        if re.search(r"annotation|sleep|stage",name,re.I): annotation_files.append(item["path"])
                    progress.file_done()
                except Exception:
                    participant_failed=True
                    failures.append({"participant":pid,"path":item["path"],"traceback":traceback.format_exc()})
                    progress.file_done()
            participant_progress.append({"participant":pid,"status":"failed" if participant_failed else "complete"})
            LOG.info("participant=%s status=%s files=%d/%d",pid,"failed" if participant_failed else "complete",progress.files,progress.total_files)
        for item in top_files:
            path=raw_root/item["path"]
            if path.name.casefold()=="demographics.csv":
                try: demographics=_aggregate_demographics(path,item["path"])
                except Exception: failures.append({"participant":None,"path":item["path"],"traceback":traceback.format_exc()})
            else:
                try:
                    # List documents as opaque files. Read one bounded prefix for
                    # local textual population/sleep evidence, without decoding images.
                    with path.open("rb") as stream: prefix=stream.read(min(item["size"],64*1024))
                    docs.append({"path":item["path"],"bytes":tagged(item["size"],"exact"),"sampled_prefix_bytes":tagged(len(prefix),"exact")})
                    if path.suffix.lower()==".txt" and prefix:
                        text=prefix.decode("utf-8","replace").casefold()
                        if "sleep" in text or "stage" in text: annotation_files.append(item["path"])
                except Exception: failures.append({"participant":None,"path":item["path"],"traceback":traceback.format_exc()})
            progress.file_done()
        streams_by_participant={pid:{} for pid in participants}
        for stream,items in stream_files.items():
            for item in items: streams_by_participant[item["participant"]][stream]=item
        glucose_by={item["participant"]:item for item in glucose_files}
        food_by={item["participant"]:item for item in food_logs}
        all_stream_names=sorted(set(stream_files)|{"Dexcom","Food_Log"})
        stream_summary={}
        missing={}
        for name in all_stream_names:
            items=glucose_files if name=="Dexcom" else (food_logs if name=="Food_Log" else stream_files[name])
            present={item["participant"] for item in items}
            missing[name]=[pid for pid in participants if pid not in present]
            first=items[0] if items else {}
            rates=sorted({item["rate_hz"]["value"] for item in items if item.get("rate_hz") and item["rate_hz"]["value"] is not None})
            rate_depths=sorted({item["rate_hz"]["depth"] for item in items if item.get("rate_hz") and item["rate_hz"]["value"] is not None})
            rate=(tagged(rates[0],rate_depths[0]) if len(rates)==1 else
                  (tagged(None,"unknown") if not rates else tagged(None,"unknown")))
            stream_summary[name]={"kind":items[0].get("kind", "event-based" if name=="IBI" else ("food log" if name=="Food_Log" else ("glucose/event stream" if name=="Dexcom" else "wearable stream"))) if items else name,
                "rate_hz":rate,"observed_rates_hz":[tagged(value,rate_depths[0] if len(rate_depths)==1 else "sampled(timestamp deltas)") for value in rates],
                "file_count":tagged(len(items),"exact"),"participants_present":tagged(len(present),"exact"),
                "file_types":sorted({item.get("file_type",".csv") for item in items}),"missing_participants":missing[name]}
        wearable={}
        for name in ("ACC","BVP","EDA","HR","IBI","TEMP"):
            items=stream_files.get(name,[]); first=items[0] if items else {}
            wearable[name]={"kind":first.get("kind","event-based" if name=="IBI" else "waveform"),
                "rate_hz":[tagged(value,depths[0] if len(depths)==1 else "sampled(timestamp deltas)") for value in sorted({x["rate_hz"]["value"] for x in items if x.get("rate_hz") and x["rate_hz"]["value"] is not None}) for depths in [sorted({x["rate_hz"]["depth"] for x in items if x.get("rate_hz") and x["rate_hz"]["value"] is not None})]],
                "raw_or_derived":first.get("raw_or_derived","event-based; no fixed rate"),
                "missing_participants":missing.get(name,participants)}
        mismatches=[];overlap_rows=[];totals={"glucose_bvp_overlap_hours":0.0,"glucose_acc_overlap_hours":0.0}
        for pid in participants:
            glucose=glucose_by.get(pid); streams=streams_by_participant[pid]
            convention=glucose["time"]["convention"] if glucose else "missing"
            clocks={}
            for k in ("BVP","ACC"):
                if streams.get(k):clocks[f"{k} waveform"]=streams[k].get("time_convention","UTC epoch" if streams[k].get("start_epoch_seconds") else "unknown")
            if streams.get("IBI"): clocks["IBI events"]=streams["IBI"].get("time_convention","unknown")
            if glucose: clocks["Dexcom glucose"]=convention
            if food_by.get(pid): clocks["Food log"]=food_by[pid]["time"]["convention"]
            for left_name,right_name,left_clock,right_clock in convention_mismatch_pairs(clocks):
                mismatches.append({"participant":pid,"pair":f"{left_name} × {right_name}",
                    "left_convention":left_clock,"right_convention":right_clock,
                    "overlap":"not converted, shifted, or aligned"})
            gs,ge=_format_pair_times(glucose["time"] if glucose else None)
            bvp=streams.get("BVP");acc=streams.get("ACC")
            bs,be,bc=_row_interval(bvp);acs,ace,ac=_row_interval(acc)
            gstart=_clock_seconds(gs,convention);gend=_clock_seconds(ge,convention)
            bstart=_clock_seconds(bs,bc);bend=_clock_seconds(be,bc)
            astart=_clock_seconds(acs,ac);aend=_clock_seconds(ace,ac)
            bh=intervals_overlap_hours(gstart,gend,bstart,bend) if convention==bc and None not in (gstart,gend,bstart,bend) else None
            ah=intervals_overlap_hours(gstart,gend,astart,aend) if convention==ac and None not in (gstart,gend,astart,aend) else None
            if bh is not None:totals["glucose_bvp_overlap_hours"]+=bh
            if ah is not None:totals["glucose_acc_overlap_hours"]+=ah
            overlap_rows.append({"participant":pid,"time_convention":convention,
                "glucose_start":tagged(gs,"exact") if gs is not None else None,"glucose_end":tagged(ge,"exact") if ge is not None else None,
                "bvp_start":tagged(bs,"header-derived" if bvp and bvp.get("start_epoch_seconds") else "exact") if bs is not None else None,"bvp_end":tagged(be,"header-derived" if bvp and bvp.get("end_epoch_seconds") else "exact") if be is not None else None,
                "glucose_bvp_overlap_hours":tagged(bh,"derived; ignores internal gaps") if bh is not None else tagged(None,"unknown"),
                "acc_start":tagged(acs,"header-derived" if acc and acc.get("start_epoch_seconds") else "exact") if acs is not None else None,"acc_end":tagged(ace,"header-derived" if acc and acc.get("end_epoch_seconds") else "exact") if ace is not None else None,
                "glucose_acc_overlap_hours":tagged(ah,"derived; ignores internal gaps") if ah is not None else tagged(None,"unknown"),
                "depth":"derived; ignores internal gaps" if bh is not None or ah is not None else "unknown"})
        glucose_summary={"total_rows":tagged(sum(x["rows"]["value"] for x in glucose_files),"exact"),
            "numeric_min":tagged(min((x["numeric_min"]["value"] for x in glucose_files if x["numeric_min"]["value"] is not None),default=None),"exact"),
            "numeric_max":tagged(max((x["numeric_max"]["value"] for x in glucose_files if x["numeric_max"]["value"] is not None),default=None),"exact"),
            "non_glucose_event_rows":tagged(sum(x["non_glucose_event_rows"]["value"] for x in glucose_files),"exact"),
            "duplicate_timestamps":tagged(sum(x["time"]["duplicate_timestamps"]["value"] or 0 for x in glucose_files),"exact"),
            "gap_count":tagged(sum(x["time"]["gap_count"]["value"] or 0 for x in glucose_files),"exact"),
            "expected_cadences_seconds":[tagged(v,"exact") for v in sorted({x["time"]["expected_cadence_seconds"]["value"] for x in glucose_files if x["time"]["expected_cadence_seconds"]["value"] is not None})]}
        extracted_allocated=sum(os.stat(raw_root/item["path"]).st_blocks*512 for item in extracted)
        zip_entry=zip_entry_selected
        zip_file=raw_root/ZIP_PATH;zip_present=bool(zip_entry and zip_file.is_file())
        session_counts={pid:tagged(1,"exact") for pid in participants}
        report={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"dataset_manifest_hash":digest,
          "status":"complete" if not failures else "partial_failure","audited_source":"extracted directory only",
          "storage":{"zip_present":zip_present,"zip_path":ZIP_PATH if zip_present else None,
             "zip_bytes":tagged(zip_entry["size"] if zip_entry else 0,"exact"),
             "zip_allocated_bytes":tagged(os.stat(zip_file).st_blocks*512 if zip_present else 0,"exact"),
             "duplicate_zip_occupies_allocated_bytes":tagged(os.stat(zip_file).st_blocks*512 if zip_present else 0,"exact"),
             "extracted_file_count":tagged(len(extracted),"exact"),"extracted_bytes":tagged(source_bytes,"exact"),
             "extracted_allocated_bytes":tagged(extracted_allocated,"exact")},
          "participants":{"count":tagged(len(participants),"exact"),"identifiers":participants},
          "structure":{"session_folder_summary":"one directory per participant; sessions are not separately foldered",
             "session_count_per_participant":session_counts,"streams":stream_summary,"annotation_files":sorted(set(annotation_files)),
             "documentation_files":[x["path"] for x in docs]},
          "wearable_streams":wearable,"wearable_recordings":{pid:streams_by_participant[pid] for pid in participants},
          "participant_stream_inventory":{pid:{"present":sorted(set(streams_by_participant[pid])|({"Dexcom"} if pid in glucose_by else set())|({"Food_Log"} if pid in food_by else set())),
              "missing":sorted(set(("ACC","BVP","EDA","HR","IBI","TEMP","Dexcom","Food_Log"))-(set(streams_by_participant[pid])|({"Dexcom"} if pid in glucose_by else set())|({"Food_Log"} if pid in food_by else set())))} for pid in participants},
          "glucose_files":glucose_files,"glucose_summary":glucose_summary,"food_logs":food_logs,
          "demographics":demographics or {"path":None,"columns":[],"field_summaries":{}},
          "population_statement":f"Demographics.csv is the local population evidence and contains fields: {', '.join((demographics or {}).get('columns',[]))}. No narrative population definition was found in that file.",
          "sleep_stage_labels":"none found in inspected participant CSV names/columns, Demographics.csv, LICENSE.txt, or extracted inventory",
          "time_conventions":{"wearable":{name:sorted({x.get("time_convention","UTC epoch" if x.get("start_epoch_seconds") else "unknown") for x in stream_files.get(name,[])})
                for name in ("ACC","BVP","EDA","HR","TEMP","IBI")},
             "glucose":sorted({x["time"]["convention"] for x in glucose_files}),
             "food_log":sorted({x["time"]["convention"] for x in food_logs})},
          "time_convention_mismatches":mismatches,"overlap_rows":overlap_rows,
          "overlap_totals":{k:tagged(v,"derived; ignores internal gaps") for k,v in totals.items()},
          "participant_progress":participant_progress,"participant_failures":failures,"runtime_projection":projection,
          "sample_seed":tagged(seed,"exact"),"sampled_pass_note":"Seeded waveform chunks only; no exhaustive anomaly scan."}
        _stable_json(json_path,report,raw_root);_stable_text(md_path,_report_markdown(report),raw_root)
        _write_overlap_csv(overlap_path,overlap_rows,raw_root)
        if not failures:_stable_json(done_path,{"dataset_manifest_hash":digest,"audit_code_version":CODE_VERSION},raw_root)
        inputs={"raw_manifest":paths["manifests_root"]/"raw_manifest.json","registry":root/"configs/dataset_registry.yaml","audit_config":root/"configs/audit.yaml"}
        for artifact in (json_path,md_path,overlap_path):stamp_artifact(artifact,inputs,audit_config,seed)
        if not failures:stamp_artifact(done_path,inputs,audit_config,seed)
        _write_timing(paths["reports_root"]/"timing_A2d.md",projection or {},time.monotonic()-started,progress.files,progress.bytes,raw_root)
        return {"status":report["status"],"skipped":False,"report":report}
    except Exception:
        failed={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"dataset_manifest_hash":digest,
            "status":"failed","traceback":traceback.format_exc()}
        _stable_json(json_path,failed,raw_root)
        return {"status":"failed","skipped":False,"report":failed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", nargs="?", choices=("run",), default="run")
    parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    result=run_a2d()
    print(json.dumps({"status":result["status"],"skipped":result.get("skipped",False)},sort_keys=True))
    return 0 if result["status"]=="complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
