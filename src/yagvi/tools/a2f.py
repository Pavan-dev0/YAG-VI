"""A2f sparse, read-only PhysioCGM RAW archive audit."""
from __future__ import annotations

import argparse
import collections
import csv
import contextlib
import hashlib
import io
import json
import logging
import math
import os
import re
import random
import sqlite3
import tempfile
import time
import traceback
import zipfile
import queue
import threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np
import yaml

from yagvi.paths import load_paths
from yagvi.provenance import stamp_artifact
from yagvi.raw_guard import assert_not_under_raw
from yagvi.tools import a2a

DATASET_ID = "physiocgm"
LOCAL_PATH = "physiocgm_remaining"
CODE_VERSION = "a2f-physiocgm-archive-workers-2-timestamp-path-date-1"
MAX_RUNTIME_SECONDS = 1200
PILOT_TARGET_BYTES = 5_000_000_000
PILOT_MAX_SECONDS = 120
PILOT_SELECTOR_VERSION = "a2f-stratified-pilot-2"
EXPECTED_PILOT_CSV_MEMBERS = 3327
EXPECTED_PILOT_CSV_BYTES = 139_654_253_020
LOG = logging.getLogger("yagvi.a2f")


class RuntimeProjectionExceeded(RuntimeError):
    """Coordinator-requested safe stop after the locked runtime estimate is exceeded."""


def _tag(value: Any, depth: str) -> dict[str, Any]:
    return {"value": value, "depth": depth}


def _tag_numeric_tree(value: Any, depth: str = "exact") -> Any:
    if isinstance(value,dict) and set(("value","depth")).issubset(value): return value
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float, np.integer, np.floating)):
        return _tag(value.item() if hasattr(value,"item") else value, depth)
    if isinstance(value, dict): return {k:_tag_numeric_tree(v,depth) for k,v in value.items()}
    if isinstance(value, list): return [_tag_numeric_tree(v,depth) for v in value]
    return value


def _tag_projection(value: Any, key: str = "") -> Any:
    """Attach measured/projected depth to runtime model values, preserving exact counts."""
    if isinstance(value,dict) and set(("value","depth")).issubset(value): return value
    if isinstance(value,dict): return {k:_tag_projection(v,k) for k,v in value.items()}
    if isinstance(value,list): return [_tag_projection(v,key) for v in value]
    if isinstance(value,(int,float,np.integer,np.floating)) and not isinstance(value,bool):
        if any(token in key for token in ("projected","bootstrap","rate_bytes","overhead")):
            depth="projected(current-run pilot)"
        elif key.endswith("bytes") or key.endswith("members") or key in {"limit_seconds","worker_count"}:
            depth="exact"
        else:
            depth="measured(current-run pilot)"
        return _tag(value.item() if hasattr(value,"item") else value,depth)
    return value


def _live_total_projection(done_bytes: int, total_bytes: int, elapsed_seconds: float,
                          fixed_overhead_seconds: float) -> float:
    """Project using stream time only; keep measured inventory/setup time as fixed overhead."""
    stream_seconds=max(float(elapsed_seconds)-max(0.0,float(fixed_overhead_seconds)),1e-9)
    rate=max(float(done_bytes)/stream_seconds,1e-9)
    return float(elapsed_seconds)+max(0,int(total_bytes)-int(done_bytes))/rate


def _atomic(path: Path, content: str, raw_root: Path) -> None:
    assert_not_under_raw(path, raw_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _atomic_json(path: Path, data: Any, raw_root: Path) -> None:
    _atomic(path, json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", raw_root)


def _manifest_hash(entries: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _new_run_id() -> str:
    return hashlib.sha256(f"{time.time_ns()}:{os.getpid()}".encode()).hexdigest()[:24]


class R4Journal:
    """One durable SQLite row per run/archive/member, updated through stream lifecycle."""
    def __init__(self, path: Path, run_id: str, audit_id: str = "physiocgm-a2f"):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.run_id = run_id
        self.audit_id = audit_id
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS member_pass (
            audit_id TEXT NOT NULL, run_id TEXT NOT NULL, archive TEXT NOT NULL, member TEXT NOT NULL,
            phase TEXT NOT NULL DEFAULT 'audit', open_attempt INTEGER NOT NULL, open_result TEXT NOT NULL DEFAULT 'pending',
            decompression_started INTEGER NOT NULL,
            decompression_completed INTEGER NOT NULL, eof_reached INTEGER NOT NULL,
            bytes_consumed INTEGER NOT NULL, central_directory_size INTEGER NOT NULL DEFAULT 0,
            crc_ok INTEGER NOT NULL DEFAULT 0, result_status TEXT NOT NULL,
            result_reference TEXT, population_hash TEXT NOT NULL DEFAULT '',
            result_payload TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(audit_id, run_id, archive, member))""")
        self.db.commit()

    def mark(self, archive: str, member: str, *, commit: bool = True, **fields: Any) -> None:
        defaults = {"phase": "pilot", "open_attempt": 0, "open_result": "pending", "decompression_started": 0,
                    "decompression_completed": 0, "eof_reached": 0,
                    "bytes_consumed": 0, "central_directory_size": 0, "crc_ok": 0,
                    "result_status": "opening", "result_reference": None, "population_hash": "", "result_payload": ""}
        cols=tuple(defaults)
        existing = self.db.execute("SELECT "+",".join(cols)+" FROM member_pass WHERE audit_id=? AND run_id=? AND archive=? AND member=?", (self.audit_id,self.run_id, archive, member)).fetchone()
        if existing:
            defaults.update(dict(zip(cols, existing)))
        defaults.update(fields)
        self.db.execute("""INSERT INTO member_pass VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(audit_id,run_id,archive,member) DO UPDATE SET
            phase=excluded.phase,open_attempt=excluded.open_attempt,open_result=excluded.open_result,
            open_attempt=excluded.open_attempt,decompression_started=excluded.decompression_started,
            decompression_completed=excluded.decompression_completed,eof_reached=excluded.eof_reached,
            bytes_consumed=excluded.bytes_consumed,central_directory_size=excluded.central_directory_size,
            crc_ok=excluded.crc_ok,result_status=excluded.result_status,
            result_reference=excluded.result_reference,population_hash=excluded.population_hash,
            result_payload=excluded.result_payload""",
            (self.audit_id,self.run_id, archive, member, defaults["phase"], defaults["open_attempt"],defaults["open_result"],defaults["decompression_started"],
             defaults["decompression_completed"], defaults["eof_reached"], defaults["bytes_consumed"],
             defaults["central_directory_size"],defaults["crc_ok"],defaults["result_status"], defaults["result_reference"],defaults["population_hash"],defaults["result_payload"]))
        if commit: self.db.commit()

    def records(self) -> list[dict[str, Any]]:
        fields = ("audit_id","run_id","archive","member","phase","open_attempt","open_result","decompression_started","decompression_completed","eof_reached","bytes_consumed","central_directory_size","crc_ok","result_status","result_reference","population_hash","result_payload")
        return [dict(zip(fields, row)) for row in self.db.execute("SELECT "+",".join(fields)+" FROM member_pass WHERE audit_id=? AND run_id=? ORDER BY archive,member", (self.audit_id,self.run_id))]

    def has_record(self, archive: str, member: str) -> bool:
        return self.db.execute("SELECT 1 FROM member_pass WHERE audit_id=? AND run_id=? AND archive=? AND member=?", (self.audit_id,self.run_id,archive,member)).fetchone() is not None

    def close_durable(self) -> None:
        self.db.commit()
        self.db.execute("PRAGMA wal_checkpoint(FULL)")
        self.db.close()


def verify_r4_records(expected_sizes: dict[tuple[str,str],int], rows: list[dict[str,Any]]) -> bool:
    expected=set(expected_sizes)
    actual={(r["archive"],r["member"]) for r in rows}
    return expected==actual and len(rows)==len(expected) and all(
        r["open_attempt"]==1 and r.get("open_result","success")=="success" and r["decompression_started"]==1 and
        r["decompression_completed"]==1 and r["eof_reached"]==1 and
        r.get("crc_ok",1)==1 and r.get("central_directory_size",r["bytes_consumed"])==expected_sizes[(r["archive"],r["member"])] and
        r["result_status"]=="complete" and
        r["bytes_consumed"]==expected_sizes[(r["archive"],r["member"])] for r in rows)


class CountedStream:
    def __init__(self, stream: Any):
        self.stream = stream
        self.bytes_consumed = 0
        self.eof_reached = False

    def read(self, size: int = -1) -> bytes:
        block = self.stream.read(size)
        self.bytes_consumed += len(block)
        if not block:
            self.eof_reached = True
        return block

    def close(self) -> None:
        self.stream.close()

    def __enter__(self) -> "CountedStream":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _member_scan(archive_path: Path, archive: zipfile.ZipFile, member: zipfile.ZipInfo,
                 *, journal: R4Journal | None, run_id: str, chunk_size: int, seed: int,
                 read_chunk_size: int | None = None,
                 small_limit: int, progress: Any = None,
                 result_reference: str | None = None, phase: str = "audit",
                 population_hash: str = "",
                 event_sink: Any = None) -> tuple[dict[str, Any], float, dict[str,float]]:
    key = f"{run_id}:{archive_path.name}:{member.filename}"
    timings: dict[str, float] = {}
    if journal is not None and journal.has_record(archive_path.name, member.filename):
        raise RuntimeError(f"duplicate R4 member attempt in run {run_id}: {archive_path.name}:{member.filename}")
    def persist(**fields: Any) -> float:
        t0=time.perf_counter()
        if event_sink is not None:
            event_sink(archive_path.name,member.filename,fields)
        elif journal is not None:
            journal.mark(archive_path.name,member.filename,**fields)
        return time.perf_counter()-t0
    persist(commit=True,open_attempt=1,open_result="pending",phase=phase,
            central_directory_size=member.file_size,population_hash=population_hash,result_status="opening")
    started = time.perf_counter()
    cpu_started = time.process_time()
    try:
        raw = archive.open(member, "r")
        persist(commit=True,open_result="success",decompression_started=1,result_status="streaming")
        stream = CountedStream(raw)
        with stream:
            if member.filename.startswith("e4/") and PurePosixPath(member.filename).stem.upper() in {"BVP","ACC","EDA","TEMP","HR","IBI"}:
                result = _scan_e4(None, member, chunk_size, seed, progress, stream=stream, stage_timings=timings,
                                  small_limit=small_limit, read_chunk_size=read_chunk_size)
            else:
                result = _scan_csv(None, member, chunk_size=chunk_size, seed=seed, small_limit=small_limit,
                                   progress=progress, stream=stream, stage_timings=timings,
                                   read_chunk_size=read_chunk_size)
        result_reference=result_reference or f"PhysioCGM.json#member={archive_path.name}:{member.filename}"
        if not stream.eof_reached or stream.bytes_consumed!=member.file_size:
            raise IOError(f"stream byte/EOF validation failed for {archive_path.name}:{member.filename}")
        elapsed = time.perf_counter() - started
        member_cpu=time.process_time()-cpu_started
        timings["member_total"] = elapsed
        result_payload=json.dumps({"result":result,"elapsed_seconds":elapsed,
            "stage_timings":timings,"cpu_seconds":member_cpu},ensure_ascii=False,separators=(",",":"))
        timings["journal_persist"] = persist(decompression_completed=1,eof_reached=1,
            bytes_consumed=stream.bytes_consumed,central_directory_size=member.file_size,crc_ok=1,
            result_status="complete",result_reference=result_reference,result_payload=result_payload,
            commit=True)
        elapsed += timings["journal_persist"]
        return result, elapsed, timings
    except Exception as exc:
        if isinstance(exc,RuntimeProjectionExceeded):
            counted=getattr(locals().get("stream"),"bytes_consumed",0)
            persist(commit=True,result_status="incomplete",eof_reached=0,bytes_consumed=counted,
                decompression_completed=0,crc_ok=0,result_reference=str(exc))
        else:
            persist(commit=True,result_status="failed",result_reference=traceback.format_exc())
        raise


def _modality(member: zipfile.ZipInfo) -> str:
    """Stable workload family from path only, matching the scanner route."""
    path = PurePosixPath(member.filename)
    if path.parts and path.parts[0].casefold() == "e4":
        stem = path.stem.upper()
        return f"e4/{stem}" if stem in {"ACC", "BVP", "EDA", "HR", "IBI", "TEMP", "TAGS"} else "e4/unclassified"
    if path.parts and path.parts[0].casefold() == "zephyr":
        match = re.search(r"_(Accel|BB|Breathing|ECG|GPS|RR|SummaryEnhanced)$", path.stem, re.I)
        return f"zephyr/{match.group(1).casefold()}" if match else "zephyr/unclassified"
    if len(path.parts) == 1 and path.name.casefold() == "cgm.csv":
        return "root/cgm"
    return "unclassified"


def _annotate_population(candidates: list[tuple[Path, zipfile.ZipFile, zipfile.ZipInfo]]) -> list[dict[str, Any]]:
    rows=[]
    by_family: dict[str,list[tuple[Path,zipfile.ZipFile,zipfile.ZipInfo]]] = collections.defaultdict(list)
    for item in candidates: by_family[_modality(item[2])].append(item)
    bounds={}
    for family,items in sorted(by_family.items()):
        ordered=sorted(items,key=lambda x:(x[2].file_size,x[0].name,x[2].filename))
        n=len(ordered)
        # Rank terciles are deterministic even when sizes tie.
        small_end=max(1,math.ceil(n/3)); medium_end=max(small_end,math.ceil(2*n/3))
        bounds[family]=(small_end,medium_end,n)
        for i,(archive,_,member) in enumerate(ordered):
            stratum="small" if i<small_end else "medium" if i<medium_end else "large"
            rows.append({"archive":archive.name,"member":member.filename,"family":family,
                "size_stratum":stratum,"uncompressed_bytes":member.file_size,
                "compressed_bytes":member.compress_size,"compression_method":member.compress_type,
                "compression_ratio":member.compress_size/max(1,member.file_size)})
    return sorted(rows,key=lambda r:(r["archive"],r["member"]))


def _select_pilot_with_reasons(candidates: list[tuple[Path, zipfile.ZipFile, zipfile.ZipInfo]], seed: int,
                               target_bytes: int = PILOT_TARGET_BYTES) -> tuple[list[tuple[Path, zipfile.ZipFile, zipfile.ZipInfo]], dict[tuple[str,str],str]]:
    """Select archive, family, size and outlier coverage, then seeded PPS by bytes."""
    if not candidates: return [],{}
    population=_annotate_population(candidates)
    row_by_key={(r["archive"],r["member"]):r for r in population}
    by_key={(p.name,m.filename):(p,a,m) for p,a,m in candidates}
    total_bytes=sum(r["uncompressed_bytes"] for r in population); total_n=len(population)
    fam: dict[str,list[dict[str,Any]]] = collections.defaultdict(list)
    for r in population: fam[r["family"]].append(r)
    mandatory: dict[tuple[str,str],str]={}
    def add(row:dict[str,Any],reason:str)->None:
        mandatory.setdefault((row["archive"],row["member"]),reason)
    # At least one member per archive: choose largest ordinary member under 500 MB.
    for archive in sorted({r["archive"] for r in population}):
        choices=[r for r in population if r["archive"]==archive and 0<r["uncompressed_bytes"]<=500_000_000]
        ordered=sorted(choices or [r for r in population if r["archive"]==archive],key=lambda r:(r["uncompressed_bytes"],r["member"]))
        add(ordered[len(ordered)//2],"archive coverage, median-sized member")
    selected_families={f for f,rows in fam.items() if sum(r["uncompressed_bytes"] for r in rows)>=total_bytes*.01 or len(rows)>=total_n*.01}
    for family in sorted(selected_families):
        rows=fam[family]
        add(max(rows,key=lambda r:(r["uncompressed_bytes"],r["archive"],r["member"])),"family coverage")
    for family,rows in sorted(fam.items()):
        family_bytes=sum(r["uncompressed_bytes"] for r in rows)
        if family_bytes<total_bytes*.05: continue
        for stratum in ("small","medium","large"):
            pool=[r for r in rows if r["size_stratum"]==stratum]
            if pool:
                # Prefer an archive not yet represented for this family, then median compression ratio.
                existing={a for (a,m) in mandatory if row_by_key[(a,m)]["family"]==family}
                pool.sort(key=lambda r:(r["archive"] in existing,abs(r["compression_ratio"]-float(np.median([x["compression_ratio"] for x in rows]))),r["archive"],r["member"]))
                add(pool[0],f"heavy family {stratum} size stratum")
    largest=max(population,key=lambda r:(r["uncompressed_bytes"],r["archive"],r["member"]))
    mandatory[(largest["archive"],largest["member"])]="largest member outlier check"
    # Seeded size-biased race is deterministic and without replacement.
    rng=random.Random(int(seed)); weighted=[]
    for key,row in sorted(row_by_key.items()):
        if key in mandatory or row["uncompressed_bytes"]<=0: continue
        u=max(rng.random(),1e-15); weighted.append((-math.log(u)/max(1,row["uncompressed_bytes"]),key))
    weighted.sort(key=lambda x:(x[0],x[1]))
    selected=dict(mandatory); used=sum(row_by_key[k]["uncompressed_bytes"] for k in selected)
    fill_target=max(0,int(target_bytes*0.98))
    count_target=max(len(selected),round(target_bytes/(total_bytes/max(1,total_n))))
    huge=sum(row_by_key[k]["uncompressed_bytes"]>500_000_000 for k in selected)
    for _,key in weighted:
        if used>=fill_target or len(selected)>=count_target: break
        row=row_by_key[key]; is_huge=row["uncompressed_bytes"]>500_000_000
        if is_huge and huge>=2: continue
        if used+row["uncompressed_bytes"]>fill_target: continue
        selected[key]="seeded PPS by uncompressed bytes"
        used+=row["uncompressed_bytes"]; huge+=int(is_huge)
    # Compression ratio balance is evaluated per family, with deterministic end-member additions.
    for family,rows in sorted(fam.items()):
        family_bytes=sum(r["uncompressed_bytes"] for r in rows)
        chosen=[row_by_key[k] for k in selected if row_by_key[k]["family"]==family]
        if not chosen: continue
        population_ratio=sum(r["compressed_bytes"] for r in rows)/max(1,family_bytes)
        def ratio(items):
            return sum(r["compressed_bytes"] for r in items)/max(1,sum(r["uncompressed_bytes"] for r in items))
        while abs(ratio(chosen)-population_ratio)>0.15*max(population_ratio,1e-12):
            direction="low" if ratio(chosen)>population_ratio else "high"
            available=[r for r in rows if r["uncompressed_bytes"]>0 and (r["archive"],r["member"]) not in selected and ((r["compression_ratio"]<population_ratio) if direction=="low" else (r["compression_ratio"]>population_ratio))]
            if not available: break
            candidate=min(available,key=lambda r:(abs(r["compression_ratio"]-population_ratio),r["archive"],r["member"]))
            if used+candidate["uncompressed_bytes"]>target_bytes: break
            selected[(candidate["archive"],candidate["member"])]=f"compression balance {direction} end"
            used+=candidate["uncompressed_bytes"]; chosen.append(candidate)
    # If the byte target is full, repair compression bias with same-family swaps that preserve mandatory coverage.
    for family,rows in sorted(fam.items()):
        for _ in range(200):
            chosen=[row_by_key[k] for k in selected if row_by_key[k]["family"]==family]
            if not chosen: break
            target_ratio=sum(r["compressed_bytes"] for r in rows)/max(1,sum(r["uncompressed_bytes"] for r in rows))
            current_ratio=sum(r["compressed_bytes"] for r in chosen)/max(1,sum(r["uncompressed_bytes"] for r in chosen))
            current_error=abs(current_ratio-target_ratio)/max(target_ratio,1e-12)
            if current_error<=.15: break
            direction="high" if current_ratio>target_ratio else "low"
            candidates_to_add=[r for r in rows if r["uncompressed_bytes"]>0 and (r["archive"],r["member"]) not in selected and
                ((r["compression_ratio"]>target_ratio) if direction=="low" else (r["compression_ratio"]<target_ratio))]
            removable=[r for r in chosen if selected[(r["archive"],r["member"])]=="seeded PPS by uncompressed bytes"]
            best=None
            for candidate in candidates_to_add:
                for victim in removable:
                    new_bytes=used-victim["uncompressed_bytes"]+candidate["uncompressed_bytes"]
                    if new_bytes>target_bytes: continue
                    trial=[r for r in chosen if r is not victim]+[candidate]
                    trial_ratio=sum(r["compressed_bytes"] for r in trial)/max(1,sum(r["uncompressed_bytes"] for r in trial))
                    error=abs(trial_ratio-target_ratio)/max(target_ratio,1e-12)
                    if error<current_error and (best is None or (error,candidate["archive"],candidate["member"],victim["archive"],victim["member"])<best[0]):
                        best=((error,candidate["archive"],candidate["member"],victim["archive"],victim["member"]),candidate,victim,new_bytes)
            if best is None: break
            _,candidate,victim,used=best
            del selected[(victim["archive"],victim["member"])]
            selected[(candidate["archive"],candidate["member"]) ]="compression balance swap"
    return [by_key[k] for k in sorted(selected)],selected


def _representative_pilot(candidates: list[tuple[Path, zipfile.ZipFile, zipfile.ZipInfo]], seed: int,
                          target_bytes: int = PILOT_TARGET_BYTES) -> list[tuple[Path, zipfile.ZipFile, zipfile.ZipInfo]]:
    return _select_pilot_with_reasons(candidates,seed,target_bytes)[0]


def _pilot_projection(candidates: list[tuple[Path, zipfile.ZipFile, zipfile.ZipInfo]],
                      scanned: list[tuple], pilot_seconds: float,
                      workers: int = 1, bootstrap_iterations: int = 300) -> dict[str, Any]:
    """Family-rate projection scheduled over deterministic whole-archive worker bins."""
    family_members: dict[str,list[zipfile.ZipInfo]]=collections.defaultdict(list)
    for _,_,m in candidates: family_members[_modality(m)].append(m)
    family_samples: dict[str,list[tuple[zipfile.ZipInfo,float]]]=collections.defaultdict(list)
    archive_for_id={id(member):path.name for path,_,member in candidates}; scanned_keys=set(); normalized=[]
    for item in scanned:
        if len(item)==3: archive_name,member,elapsed=item
        else:
            member,elapsed=item; archive_name=archive_for_id.get(id(member))
        normalized.append((member,float(elapsed)))
        family_samples[_modality(member)].append((member,max(float(elapsed),1e-9)))
        if archive_name is not None: scanned_keys.add((archive_name,member.filename))
    fallback_rates=[m.file_size/t for m,t in normalized if m.file_size and t>0]
    global_rate=float(np.median(fallback_rates)) if fallback_rates else 1.0
    families={}; rate_by_family={}
    for family,members in sorted(family_members.items()):
        samples=family_samples.get(family,[]); pilot_bytes=sum(m.file_size for m,_ in samples)
        remaining_bytes=sum(m.file_size for m in members)-pilot_bytes
        remaining_members=len(members)-len(samples)
        if samples:
            rate,overhead=_fit_family_rate(samples)
            source="pilot family fit"
        else:
            overhead=0.0; rate=global_rate; source="fallback global pilot rate, family not sampled"
        rate_by_family[family]=rate
        families[family]={"population_members":len(members),"pilot_members":len(samples),
            "pilot_bytes":pilot_bytes,"remaining_bytes":remaining_bytes,"remaining_members":remaining_members,
            "rate_bytes_per_second":rate,"fixed_member_overhead_seconds":overhead,
            "projected_remaining_seconds":remaining_bytes/max(rate,1e-12)+remaining_members*overhead,"rate_source":source,
            "population_weighted_compression_ratio":sum(m.compress_size for m in members)/max(1,sum(m.file_size for m in members)),
            "pilot_weighted_compression_ratio":sum(m.compress_size for m,_ in samples)/max(1,pilot_bytes) if samples else None}
    total_bytes=sum(m.file_size for _,_,m in candidates); pilot_bytes=sum(m.file_size for m,_ in normalized)
    remaining=[(path,archive,member) for path,archive,member in candidates
        if (path.name,member.filename) not in scanned_keys]
    batches=_partition_archive_members(remaining,workers)
    def schedule(rates: dict[str,float], overheads: dict[str,float]) -> tuple[float,list[float]]:
        loads=[]
        for batch in batches:
            total=0.0
            for path,members in batch:
                total+=sum(m.file_size/max(rates.get(_modality(m),global_rate),1e-9)+
                           overheads.get(_modality(m),0.0) for m in members)
            loads.append(total)
        return (max(loads,default=0.0),loads)
    projected,worker_loads=schedule(rate_by_family,{k:v["fixed_member_overhead_seconds"] for k,v in families.items()})
    # Deterministic member bootstrap: resample observed duration/byte pairs within each family.
    rng=random.Random(0); bootstrap=[]
    for _ in range(max(0,int(bootstrap_iterations))):
        sampled_rates={}; sampled_overheads={}
        for family,members in sorted(family_members.items()):
            samples=family_samples.get(family,[]); detail=families[family]
            if samples:
                draw=[samples[rng.randrange(len(samples))] for _ in samples]
                rate,overhead=_fit_family_rate(draw)
            else: rate=global_rate; overhead=0.0
            sampled_rates[family]=rate; sampled_overheads[family]=overhead
        estimate,_=schedule(sampled_rates,sampled_overheads)
        bootstrap.append(pilot_seconds+estimate)
    return {"pilot_elapsed_seconds":pilot_seconds,"pilot_bytes":pilot_bytes,
        "remaining_uncompressed_bytes":total_bytes-pilot_bytes,"remaining_members":len(candidates)-len(scanned),
        "projected_remaining_seconds":projected,"projected_total_seconds":pilot_seconds+projected,
        "workers":workers,"projected_worker_loads_seconds":worker_loads,
        "measured_mb_per_second":pilot_bytes/max(pilot_seconds,1e-9)/1e6,
        "bootstrap_95_percent_seconds":[float(np.percentile(bootstrap,2.5)),float(np.percentile(bootstrap,97.5))] if bootstrap else [],
        "families":families}


def _fit_family_rate(samples: list[tuple[zipfile.ZipInfo,float]]) -> tuple[float,float]:
    """Robust nonnegative time=c+bytes/r fit; reject a negative/noisy slope."""
    x=np.asarray([m.file_size for m,_ in samples],dtype=np.float64)
    y=np.asarray([max(float(seconds),1e-9) for _,seconds in samples],dtype=np.float64)
    total_rate=float(x.sum())/max(float(y.sum()),1e-9)
    if len(samples)<3 or float(np.ptp(x))<=0 or total_rate<=0:
        return max(total_rate,1e-9),0.0
    order=np.argsort(x,kind="stable")
    anchor=order[:max(3,math.ceil(len(order)/3))]
    slopes=[]
    for pos,i in enumerate(anchor):
        for j in anchor[pos+1:]:
            dx=float(x[j]-x[i]); dy=float(y[j]-y[i])
            if dx>0 and dy>0: slopes.append(dy/dx)
    # If small-member anchors do not establish a positive byte slope, use the
    # directly measured family rate and do not manufacture an intercept.
    if not slopes: return max(total_rate,1e-9),0.0
    slope=float(np.median(slopes)); intercepts=y-slope*x
    overhead=max(0.0,float(np.median(intercepts)))
    if overhead*len(samples)>=.5*float(y.sum()): overhead=0.0
    stream_time=float(y.sum())-overhead*len(samples)
    if stream_time<=0: return max(total_rate,1e-9),0.0
    return max(float(x.sum())/stream_time,1e-9),overhead


def _pilot_decision(projected_seconds: float, pilot_seconds: float, pilot_cap: float = PILOT_MAX_SECONDS,
                    failed: bool = False) -> str:
    if pilot_seconds>pilot_cap: return "hard_stop_pilot_time"
    if failed: return "hard_stop_pilot_error"
    if projected_seconds>1200: return "hard_stop_runtime"
    if projected_seconds>1080: return "human_review"
    return "recommend_continue"


class ProgressWriter:
    def __init__(self, path: Path, raw_root: Path, total_files: int, total_bytes: int, interval: float = 30.0):
        self.path, self.raw_root = path, raw_root
        self.total_files, self.total_bytes = total_files, total_bytes
        self.interval = interval
        self.started = time.monotonic()
        self.last_write = self.started
        self.write_seconds = 0.0
        self.files_done = self.bytes_done = self.partial = 0
        self.worker_partial: dict[int,int] = collections.defaultdict(int)

    def add_bytes(self, amount: int) -> None:
        self.partial += amount
        self.maybe_write()

    def file_done(self, byte_count: int) -> None:
        self.files_done += 1; self.bytes_done += byte_count; self.partial = 0
        self.maybe_write(force=self.files_done == self.total_files)

    def worker_bytes(self, worker_id: int, amount: int) -> None:
        self.worker_partial[worker_id] += amount
        self.partial += amount
        self.maybe_write()

    def worker_file_done(self, worker_id: int, byte_count: int) -> None:
        self.partial -= self.worker_partial.pop(worker_id,0)
        self.files_done += 1; self.bytes_done += byte_count
        self.maybe_write(force=self.files_done == self.total_files)

    def worker_file_stopped(self, worker_id: int) -> None:
        consumed=self.worker_partial.pop(worker_id,0)
        self.partial -= consumed; self.bytes_done += consumed
        self.maybe_write(force=True)

    def maybe_write(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self.last_write < self.interval: return
        elapsed = max(now - self.started, 1e-9)
        rate = (self.bytes_done + self.partial) / elapsed
        body = {"files_done":self.files_done,"files_total":self.total_files,"mb_per_second":rate/1e6,
                "elapsed_seconds":elapsed,"eta_seconds":max(0,(self.total_bytes-self.bytes_done-self.partial)/max(rate,1e-9))}
        t0=time.perf_counter(); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.path.write_text(json.dumps(body,sort_keys=True)+"\n",encoding="utf-8")
        self.write_seconds += time.perf_counter()-t0; self.last_write=now
        LOG.info("A2f progress files=%d/%d MB/s=%.3f elapsed=%.1f ETA=%.1f",self.files_done,self.total_files,body["mb_per_second"],elapsed,body["eta_seconds"])


def _partition_archive_members(candidates: list[tuple[Path,zipfile.ZipFile,zipfile.ZipInfo]],
                               workers: int) -> list[list[tuple[Path,list[zipfile.ZipInfo]]]]:
    """Deterministically balance complete archive jobs by indexed CSV bytes."""
    groups: dict[Path,list[zipfile.ZipInfo]]=collections.defaultdict(list)
    for path,_,member in candidates: groups[path].append(member)
    count=max(1,min(int(workers),len(groups)))
    bins: list[list[tuple[Path,list[zipfile.ZipInfo]]]]=[[] for _ in range(count)]
    loads=[0]*count
    ordered=sorted(groups.items(),key=lambda item:(-sum(m.file_size for m in item[1]),item[0].name))
    for path,members in ordered:
        index=min(range(count),key=lambda i:(loads[i],i))
        members.sort(key=lambda m:m.filename)
        bins[index].append((path,members)); loads[index]+=sum(m.file_size for m in members)
    for batch in bins: batch.sort(key=lambda item:item[0].name)
    return bins


def _archive_batch_worker(worker_id: int, batch: list[tuple[Path,list[zipfile.ZipInfo]]], *,
        messages: queue.Queue, stop_event: threading.Event, run_id: str, audit_id: str,
        chunk_size: int, read_chunk_size: int, seed: int, small_limit: int,
        phase: str, population_hash: str, result_prefix: str) -> dict[str,Any]:
    """Scan assigned complete archives serially, with private ZipFile handles."""
    failures=[]; completed=0; attempted=0
    def emit(archive_name: str, member_name: str, fields: dict[str,Any]) -> None:
        ack=threading.Event(); outcome={}
        messages.put({"kind":"journal","archive":archive_name,"member":member_name,
                      "fields":fields,"ack":ack,"outcome":outcome})
        while not ack.wait(.1):
            if stop_event.is_set() and fields.get("result_status")=="opening":
                # Preserve the queued opening event; the coordinator still owns
                # its transaction and will acknowledge it before this worker exits.
                continue
        if outcome.get("error") is not None: raise outcome["error"]

    def mark_archive_failure(path: Path, members: list[zipfile.ZipInfo], error: str) -> None:
        for member in members:
            emit(path.name,member.filename,{"commit":True,"phase":phase,"open_attempt":0,
                "open_result":"failed","decompression_started":0,"decompression_completed":0,
                "eof_reached":0,"bytes_consumed":0,"central_directory_size":member.file_size,
                "crc_ok":0,"result_status":"failed","result_reference":error,
                "population_hash":population_hash})
            failures.append({"archive":path.name,"member":member.filename,"error":error})

    try:
        for path,members in batch:
            if stop_event.is_set(): break
            try: archive=zipfile.ZipFile(path,"r")
            except Exception:
                mark_archive_failure(path,members,traceback.format_exc()); continue
            with archive:
                for expected in members:
                    if stop_event.is_set(): break
                    try: member=archive.getinfo(expected.filename)
                    except Exception:
                        mark_archive_failure(path,[expected],traceback.format_exc()); continue
                    if member.file_size!=expected.file_size:
                        mark_archive_failure(path,[expected],f"central-directory size changed: expected {expected.file_size}, got {member.file_size}")
                        continue
                    pending=0; last_sent=time.monotonic()
                    def progress(amount: int) -> None:
                        nonlocal pending,last_sent
                        if stop_event.is_set(): raise RuntimeProjectionExceeded("coordinator requested a safe runtime stop")
                        pending+=amount; now=time.monotonic()
                        if pending>=16*1024*1024 or now-last_sent>=.5:
                            messages.put({"kind":"progress","worker":worker_id,"bytes":pending})
                            pending=0; last_sent=now
                    key=f"{path.name}:{member.filename}"
                    try:
                        attempted+=1
                        _,elapsed,profile=_member_scan(path,archive,member,journal=None,event_sink=emit,
                            run_id=run_id,chunk_size=chunk_size,read_chunk_size=read_chunk_size,
                            seed=seed,small_limit=small_limit,progress=progress,
                            result_reference=f"{result_prefix}#results/{key}",phase=phase,
                            population_hash=population_hash)
                        if pending:
                            messages.put({"kind":"progress","worker":worker_id,"bytes":pending}); pending=0
                        messages.put({"kind":"member_done","worker":worker_id,"archive":path.name,"member":member,
                                      "success":True,"elapsed":elapsed,"profile":profile})
                        completed+=1
                    except Exception:
                        failures.append({"archive":path.name,"member":member.filename,"error":traceback.format_exc()})
                        if pending: messages.put({"kind":"progress","worker":worker_id,"bytes":pending}); pending=0
                        messages.put({"kind":"member_done","worker":worker_id,"archive":path.name,"member":member,"success":False})
                        if stop_event.is_set(): break
    except BaseException:
        failures.append({"worker":worker_id,"error":traceback.format_exc()})
        messages.put({"kind":"worker_error","worker":worker_id,"error":failures[-1]["error"]})
    return {"worker_id":worker_id,"completed":completed,"attempted":attempted,"failures":failures}


def _run_archive_workers(candidates: list[tuple[Path,zipfile.ZipFile,zipfile.ZipInfo]], *,
        workers: int, journal: R4Journal, heartbeat: ProgressWriter,
        run_id: str, audit_id: str, chunk_size: int, read_chunk_size: int,
        seed: int, small_limit: int, phase: str, population_hash: str,
        result_prefix: str, progress_gate: Any = None,
        stop_after_seconds: float | None = None) -> dict[str,Any]:
    """Run bounded archive jobs while keeping all SQLite writes on this coordinator."""
    batches=_partition_archive_members(candidates,workers)
    messages: queue.Queue=queue.Queue(maxsize=max(8,int(workers)*8)); stop_event=threading.Event()
    started=time.monotonic(); journal_seconds=0.0; member_profiles=[]; member_elapsed=[]
    completed=attempted=0; failures=[]; worker_results=[]; stop_reason=None
    futures={}
    with ThreadPoolExecutor(max_workers=max(1,len(batches)),thread_name_prefix="a2f-archive") as pool:
        for worker_id,batch in enumerate(batches):
            if batch:
                future=pool.submit(_archive_batch_worker,worker_id,batch,messages=messages,
                    stop_event=stop_event,run_id=run_id,audit_id=audit_id,chunk_size=chunk_size,
                    read_chunk_size=read_chunk_size,seed=seed,small_limit=small_limit,phase=phase,
                    population_hash=population_hash,result_prefix=result_prefix)
                futures[future]=worker_id
        while futures:
            if stop_after_seconds is not None and time.monotonic()-started>stop_after_seconds:
                stop_reason=f"wall-time cap {stop_after_seconds:g}s exceeded"; stop_event.set()
            try: message=messages.get(timeout=.05)
            except queue.Empty: message=None
            if message is not None:
                kind=message["kind"]
                if kind=="journal":
                    t0=time.perf_counter()
                    try:
                        journal.mark(message["archive"],message["member"],**message["fields"])
                    except Exception as exc: message["outcome"]["error"]=exc
                    finally:
                        journal_seconds+=time.perf_counter()-t0; message["ack"].set()
                elif kind=="progress":
                    heartbeat.worker_bytes(message["worker"],message["bytes"])
                    if progress_gate is not None and not stop_event.is_set():
                        gate_reason=progress_gate(heartbeat.bytes_done+heartbeat.partial,time.monotonic()-started,member_elapsed)
                        if gate_reason:
                            stop_reason=gate_reason; stop_event.set()
                elif kind=="member_done":
                    if message["success"]:
                        heartbeat.worker_file_done(message["worker"],message["member"].file_size)
                        completed+=1; member_elapsed.append((message["archive"],message["member"],message["elapsed"]))
                        member_profiles.append(message["profile"])
                        if progress_gate is not None and not stop_event.is_set():
                            gate_reason=progress_gate(heartbeat.bytes_done+heartbeat.partial,time.monotonic()-started,member_elapsed)
                            if gate_reason:
                                stop_reason=gate_reason; stop_event.set()
                    else: heartbeat.worker_file_stopped(message["worker"])
                elif kind=="worker_error": failures.append(message)
            done,_=wait(tuple(futures),timeout=0,return_when=FIRST_COMPLETED)
            for future in done:
                worker_id=futures.pop(future)
                try:
                    result=future.result(); worker_results.append(result)
                    attempted+=int(result["attempted"]); failures.extend(result["failures"])
                except Exception:
                    failures.append({"worker":worker_id,"error":traceback.format_exc()})
        while True:
            try: message=messages.get_nowait()
            except queue.Empty: break
            if message["kind"]=="progress": heartbeat.worker_bytes(message["worker"],message["bytes"])
            elif message["kind"]=="member_done" and message["success"]:
                heartbeat.worker_file_done(message["worker"],message["member"].file_size)
                completed+=1; member_elapsed.append((message["archive"],message["member"],message["elapsed"]))
                member_profiles.append(message["profile"])
    return {"assignments":[[path.name for path,_ in batch] for batch in batches],
        "workers":len([batch for batch in batches if batch]),"completed":completed,"attempted":attempted,
        "failures":failures,"worker_results":worker_results,"member_elapsed":member_elapsed,
        "member_profiles":member_profiles,"journal_seconds":journal_seconds,
        "elapsed_seconds":time.monotonic()-started,"stop_reason":stop_reason}


def _seed_for(filename: str, seed: int) -> int:
    digest = hashlib.sha256(f"{seed}:{DATASET_ID}:{filename}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _chunks(size: int, chunk_size: int, filename: str, seed: int) -> set[int]:
    count = max(1, math.ceil(size / chunk_size))
    rng = np.random.default_rng(_seed_for(filename, seed))
    selected = {0, count - 1}
    if count > 2:
        selected.update(int(x) for x in rng.choice(np.arange(1, count - 1), size=min(2, count - 2), replace=False))
    return selected


def _numeric_summary(lines: list[bytes], columns: int, sample_depth: str,
                     *, allow_fast: bool = True) -> dict[str, Any]:
    if not lines:
        return {"rows": 0, "columns": []}
    text = b"\n".join(line for line in lines if line.strip()).decode("utf-8", "replace")
    if not text:
        return {"rows": 0, "columns": []}
    # E4 numeric rows are sampled as complete physical lines. Flattening their
    # newlines to delimiters lets NumPy's C parser handle the common unquoted,
    # rectangular case. A strict element-count check rejects ragged or malformed
    # input and preserves the established tolerant parser as the fallback.
    array = None
    if allow_fast:
        rows = [line for line in lines if line.strip()]
        try:
            flat = np.fromstring(b",".join(rows), sep=",", dtype=np.float64)
            if flat.size == len(rows) * columns:
                array = flat.reshape((-1, columns))
        except (ValueError, TypeError):
            pass
    if array is None:
        array = np.genfromtxt(io.StringIO(text), delimiter=",", dtype=np.float64, invalid_raise=False)
    array = np.asarray(array)
    if array.size == 0:
        return {"rows": 0, "columns": []}
    if array.ndim == 1:
        array = array.reshape((-1, columns)) if columns > 1 and array.size % columns == 0 else array.reshape((-1, 1))
    result = []
    for index in range(array.shape[1]):
        values = array[:, index]
        finite = values[np.isfinite(values)]
        result.append({
            "column": _tag(index + 1, "exact"),
            "minimum": _tag(float(np.min(finite)) if finite.size else None, sample_depth),
            "maximum": _tag(float(np.max(finite)) if finite.size else None, sample_depth),
            "nan_fraction": _tag(float(np.mean(~np.isfinite(values))) if values.size else None, sample_depth),
        })
    return {"rows": int(array.shape[0]), "columns": result}


def _scan_e4(archive: zipfile.ZipFile | None, member: zipfile.ZipInfo, chunk_size: int, seed: int,
             progress: Any = None, *, stream: Any | None = None,
             stage_timings: dict[str, float] | None = None,
             small_limit: int = 16 * 1024 * 1024,
             read_chunk_size: int | None = None) -> dict[str, Any]:
    """Single decompression pass for Empatica CSV: epoch start, rate, then samples."""
    channel = PurePosixPath(member.filename).stem.upper()
    metadata_rows = 1 if channel == "IBI" else 2
    chosen = _chunks(member.file_size, chunk_size, member.filename, seed)
    carry = b""
    physical_lf = total_bytes = 0
    final_byte = b""
    sampled: list[bytes] = []
    first_lines: list[bytes] = []
    metadata_tail = bytearray()
    chunks_read = 0
    quote_seen = False
    small_quoted = bytearray() if member.file_size <= small_limit else None
    timings = stage_timings if stage_timings is not None else {}
    read_size = max(chunk_size, int(read_chunk_size or chunk_size))
    timings.update({k: 0.0 for k in ("read_decompress", "byte_counting", "lf_count", "quote_detection", "sampled_parsing", "timestamp_glucose")})
    owner = contextlib.nullcontext(stream) if stream is not None else archive.open(member, "r")
    with owner as source:
        while True:
            t0 = time.perf_counter(); block = source.read(read_size)
            timings["read_decompress"] += time.perf_counter() - t0
            if not block:
                break
            t0 = time.perf_counter(); quote_seen = quote_seen or b'"' in block
            timings["quote_detection"] += time.perf_counter() - t0
            if small_quoted is not None:
                small_quoted.extend(block)
            t0=time.perf_counter(); total_bytes += len(block); timings["byte_counting"] += time.perf_counter()-t0
            final_byte = block[-1:]
            block_offset = 0
            while block_offset < len(block):
                sample_block = block[block_offset:block_offset + chunk_size]
                t0=time.perf_counter(); block_lf=sample_block.count(b"\n")
                global_row=physical_lf; physical_lf += block_lf
                timings["lf_count"] += time.perf_counter()-t0
                if len(first_lines) < metadata_rows:
                    metadata_tail.extend(sample_block)
                    while len(first_lines) < metadata_rows:
                        cut=metadata_tail.find(b"\n")
                        if cut<0: break
                        first_lines.append(bytes(metadata_tail[:cut])); del metadata_tail[:cut+1]
                if chunks_read in chosen:
                    t0=time.perf_counter()
                    combined = carry + sample_block
                    lines = combined.split(b"\n")
                    complete_count = len(lines) - 1
                    for offset, line in enumerate(lines[:complete_count]):
                        row_index = global_row + offset
                        if row_index >= metadata_rows and line.strip():
                            sampled.append(line)
                    sample_end = total_bytes - len(block) + block_offset + len(sample_block)
                    if chunks_read == max(chosen) and sample_end >= member.file_size:
                        tail = lines[-1]
                        if global_row + complete_count >= metadata_rows and tail.strip():
                            sampled.append(tail)
                    carry = lines[-1]
                    timings["sampled_parsing"] += time.perf_counter()-t0
                else:
                    lf_at = sample_block.rfind(b"\n")
                    carry = sample_block[lf_at + 1:] if lf_at >= 0 else carry + sample_block
                chunks_read += 1
                block_offset += len(sample_block)
            if progress:
                progress(len(block))
    if len(first_lines)<metadata_rows and metadata_tail:
        first_lines.append(bytes(metadata_tail))
    # Count is byte-exact. First two nonempty physical records are metadata.
    all_physical = physical_lf + int(total_bytes > 0 and final_byte != b"\n")
    metadata = [line.decode("ascii", "replace").strip().lstrip("\ufeff") for line in first_lines[:metadata_rows]]
    start_epoch = rate = None
    try:
        start_epoch = float(metadata[0].split(",")[0])
    except (IndexError, ValueError):
        pass
    if channel != "IBI":
        try:
            rate = float(metadata[1].split(",")[0])
        except (IndexError, ValueError):
            pass
    # Sparse chunk sampling omits boundary lines; physical newline counting remains exact.
    sample_lines = [x for x in sampled if x.strip()]
    sampled_data_rows = len(sample_lines)
    columns = 3 if channel == "ACC" else 2 if channel == "IBI" else 1
    sample_depth = f"sampled({len(chosen)}/{max(1, chunks_read)})"
    t0=time.perf_counter(); summaries = _numeric_summary(sample_lines, columns, sample_depth,
                                                            allow_fast=not quote_seen)
    timings["sampled_parsing"] += time.perf_counter()-t0
    data_rows = max(0, all_physical - metadata_rows)
    logical_data_rows = None
    if quote_seen and small_quoted is not None:
        t0=time.perf_counter()
        logical_records = list(csv.reader(io.StringIO(small_quoted.decode("utf-8", "replace"), newline="")))
        logical_data_rows = max(0, len(logical_records) - metadata_rows)
        timings["sampled_parsing"] += time.perf_counter()-t0
    if channel == "IBI":
        rate = None
    return {
        "member": member.filename,
        "role": "raw waveform" if channel in {"BVP", "ACC", "EDA", "TEMP"} else "derived/event series" if channel in {"HR", "IBI"} else "CSV role unknown",
        "classification_basis": "Empatica channel filename-derived",
        "channel": channel,
        "bytes_uncompressed": _tag(total_bytes, "exact"),
        "physical_rows_including_metadata": _tag(all_physical, "exact"),
        "data_rows": _tag(logical_data_rows if logical_data_rows is not None else data_rows,
                           "exact" if logical_data_rows is not None or not quote_seen else "exact for physical lines; logical record count sampled"),
        "metadata_lines": metadata,
        "start_epoch_seconds": _tag(start_epoch, "header-derived" if start_epoch is not None else "unknown"),
        "declared_rate_hz": _tag(rate, "header-derived" if rate is not None else "unknown"),
        "native_sampling_rate_hz": _tag(rate, "header-derived" if rate is not None else "unknown"),
        "rate_independently_timestamp_fit": _tag(None, "unknown"),
        "sampled_data_rows": _tag(sampled_data_rows, sample_depth),
        "sampled_chunks": _tag(sorted(chosen), "exact"),
        "sampled_values": summaries["columns"],
        "units": "unknown; local documentation members are inventory-only under R4",
        "timestamp_format": "IBI: first line Unix epoch start, event rows carry relative timestamps; other E4 streams: Unix start plus declared rate, no per-sample timestamp field",
        "timezone": "UTC is not asserted without decoded local documentation; start epoch convention is Unix seconds",
        "decompression_passes": _tag(1, "exact"),
        "member_open_count": _tag(1, "exact"),
        "contains_quote_characters": _tag(quote_seen, "exact"),
    }


def _scan_csv(archive: zipfile.ZipFile | None, member: zipfile.ZipInfo, *, chunk_size: int, seed: int,
              small_limit: int, progress: Any = None, stream: Any | None = None,
              stage_timings: dict[str, float] | None = None,
              read_chunk_size: int | None = None) -> dict[str, Any]:
    # The shared chunk scanner performs one archive.open(), byte-level LF counting,
    # quote detection, sparse NumPy parsing, and quote-aware parsing for small files.
    old_chunk = a2a.CHUNK_SIZE
    timestamp_reference_date = _timestamp_reference_date(member.filename)
    a2a.CHUNK_SIZE = chunk_size
    try:
        result = a2a._chunked_member_scan(archive, member, dataset_id=DATASET_ID, seed=seed,
            delimiter=",", has_header=True, progress=progress,
            small_quoted_csv_max_bytes=small_limit, stream=stream, stage_timings=stage_timings,
            read_chunk_size=read_chunk_size, timestamp_reference_date=timestamp_reference_date)
    finally:
        a2a.CHUNK_SIZE = old_chunk
    timestamp_summary=result.get("sampled_timestamp_summary",{})
    sampled_rate=timestamp_summary.get("rate_hz",_tag(None,"unknown"))
    result["rate_independently_timestamp_fit"]=sampled_rate if sampled_rate.get("value") is not None else _tag(None,"unknown")
    result["native_sampling_rate_hz"]=result["rate_independently_timestamp_fit"]
    member_name=member.filename
    result["timestamp_reference_date"]=_tag(timestamp_reference_date,
        "member-path-derived (date-order disambiguation only)" if timestamp_reference_date else "unknown")
    if member_name.startswith("zephyr/"):
        suffix_match=re.search(r"_(Accel|BB|Breathing|ECG|GPS|RR|SummaryEnhanced)$",PurePosixPath(member_name).stem,re.I)
        channel=suffix_match.group(1) if suffix_match else PurePosixPath(member_name).stem
        normalized=channel.casefold()
        result["channel"]=channel
        result["role"]=("raw waveform" if normalized in {"accel","bb","breathing","ecg"}
                        else "derived summary" if normalized in {"rr","gps","summaryenhanced"}
                        else "event/annotation data" if "event_data" in normalized else "CSV role unknown")
        result["classification_basis"]="Zephyr filename suffix-derived"
    elif PurePosixPath(member_name).name.casefold()=="cgm.csv":
        result["channel"]="CGM"; result["role"]="glucose measurements"; result["classification_basis"]="root filename-derived"
    else:
        result["channel"]=PurePosixPath(member_name).stem
        result["role"]="CSV role unknown"; result["classification_basis"]="unknown"
    result["member_open_count"] = _tag(1, "exact")
    return result


def _timestamp_reference_date(member_name: str) -> str | None:
    """Use a consistent Zephyr path date only to disambiguate sampled date order."""
    parts=PurePosixPath(member_name).parts
    if not parts or parts[0].casefold()!="zephyr": return None
    dates=[]
    for part in parts[1:]:
        match=re.search(r"(?<!\d)(20\d{2})[_-](\d{2})[_-](\d{2})(?!\d)",part)
        if not match: continue
        try: dates.append(datetime(*(int(value) for value in match.groups())).date().isoformat())
        except ValueError: return None
    return dates[0] if dates and len(set(dates))==1 else None


def _has_sampled_timestamp_tokens(record: dict[str,Any]) -> bool:
    tokens=record.get("sampled_timestamp_tokens",[])
    return any(str(token).strip() for token in tokens)


def _session_key(member_name: str) -> str:
    parts = PurePosixPath(member_name).parts
    if len(parts) >= 2 and parts[0].casefold() == "e4":
        return "/".join(parts[:2])
    return "archive-level" if len(parts) == 1 else "/".join(parts[:-1])


def _archive_summary(archive_path: Path, archive: zipfile.ZipFile, chunk_size: int,
                     seed: int, small_limit: int, progress: Any = None,
                     only_members: set[str] | None = None) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    members = sorted((m for m in archive.infolist() if not m.is_dir()), key=lambda m: m.filename)
    types = collections.Counter(PurePosixPath(m.filename).suffix.lower() or "[no extension]" for m in members)
    cohort = path_cohort(archive_path.name)
    inventory = {"archive": archive_path.name,
        "role_from_filename": f"cohort {cohort[-1]} RAW archive" if cohort in {"c1", "c2"} else "role unknown",
        "role_evidence": "archive filename prefix only; participant/cohort meaning is not independently documented",
        "member_count": _tag(len(members), "exact"),
        "uncompressed_bytes": _tag(sum(m.file_size for m in members), "exact"),
        "member_types": {k: _tag(v, "exact") for k, v in sorted(types.items())},
        "members": [{"path": m.filename, "size": _tag(m.file_size, "exact"),
                     "compressed_size": _tag(m.compress_size, "exact"),
                     "type": PurePosixPath(m.filename).suffix.lower() or "[no extension]"} for m in members]}
    records: list[dict[str, Any]] = []
    bytes_read = 0
    for member in members:
        suffix = PurePosixPath(member.filename).suffix.lower()
        if suffix != ".csv" or only_members is not None and member.filename not in only_members:
            continue
        if member.filename.startswith("e4/") and PurePosixPath(member.filename).stem.upper() in {"BVP", "ACC", "EDA", "TEMP", "HR", "IBI"}:
            record = _scan_e4(archive, member, chunk_size, seed, progress)
        else:
            record = _scan_csv(archive, member, chunk_size=chunk_size, seed=seed,
                               small_limit=small_limit, progress=progress)
        record.update({"archive": archive_path.name, "member_size_uncompressed": _tag(member.file_size, "exact"),
                       "session_key": _session_key(member.filename)})
        records.append(record)
        bytes_read += member.file_size
    return inventory, records, bytes_read


def _markdown(data: dict[str, Any]) -> str:
    lines = ["# PhysioCGM A2f RAW audit", "", f"Status: **{data['status']}**", "",
             "All measurements carry depth tags. Only RAW archives were audited; no archive was extracted. Non-signal members were inventoried only.", "",
             "## Runtime projection", "", json.dumps(data.get("runtime_projection", {}), sort_keys=True), "",
             "## Archive inventory", "", "| Archive | Members | Uncompressed bytes | Member types |", "|---|---:|---:|---|"]
    for a in data.get("archive_inventory", []):
        types = ", ".join(f"{k}={v['value']} (exact)" for k, v in a["member_types"].items())
        lines.append(f"| {a['archive']} | {a['member_count']['value']} (exact) | {a['uncompressed_bytes']['value']} (exact) | {types} |")
    lines += ["", "## Findings", "", f"Participants: {json.dumps(data.get('participants', {}), sort_keys=True)}", "",
              f"Sessions: {json.dumps(data.get('sessions', {}), sort_keys=True)}", "",
              f"Streams: {json.dumps(data.get('streams', {}), sort_keys=True)}", "",
              "## Source limitations", ""]
    lines.extend(f"- {issue}" for issue in data.get("open_issues", []))
    return "\n".join(lines) + "\n"


def _write_a2f_gate(path: Path, data: dict[str,Any], raw_root: Path) -> None:
    projection=data.get("runtime_projection",{})
    projected=projection.get("projected_total_seconds",{})
    if isinstance(projected,dict): projected=projected.get("value")
    r4=data.get("independent_r4_verification",{})
    if isinstance(r4,dict) and "value" in r4: r4=r4["value"]
    completed=(r4.get("completed_rows","unknown") if isinstance(r4,dict) else "unknown")
    if isinstance(completed,dict): completed=completed.get("value","unknown")
    gate_status="PASS" if data.get("status")=="complete" else "FAIL"
    text=("# A2f gate\n\n"+f"**{gate_status}**\n\n"+
        f"Run: `{data.get('run_id','unknown')}`.\n\n"+
        f"Runtime projection: {projected if projected is not None else 'unknown'} seconds; hard limit: 1200 seconds.\n\n"+
        f"Expected CSV members: {data.get('member_pass_evidence',{}).get('members_expected',{}).get('value','3327')}; "
        f"completed journal rows: {completed}.\n\n"+
        ("A successful done-marker was created only after the full audit and independent R4 verification passed.\n"
         if data.get("status")=="complete" else "The audit is incomplete or failed; no successful done-marker was created.\n"))
    _atomic(path,text,raw_root)


def run_a2f(*, repository_root: Path | None = None, seed: int | None = None) -> dict[str, Any]:
    """Run A2f with a persisted current-run pilot and one journaled pass per CSV member."""
    root=(repository_root or Path(__file__).resolve().parents[3]).resolve()
    paths=load_paths(root/"configs/paths.yaml"); raw_root=paths["raw_root"]; out=paths["reports_root"]/"audit"
    cfg=yaml.safe_load((root/"configs/audit.yaml").read_text(encoding="utf-8")); phase=cfg.get("a2f",{})
    chunk_size=int(phase.get("chunk_size_bytes",1_048_576)); read_chunk_size=int(phase.get("read_chunk_size_bytes",chunk_size)); small_limit=int(phase.get("small_quoted_csv_max_bytes",16*1024*1024))
    actual_seed=int(phase.get("sample_seed",cfg.get("seed",0)) if seed is None else seed)
    archives=sorted((raw_root/LOCAL_PATH).glob("*_raw*.zip"),key=lambda p:p.name)
    manifest=json.loads((paths["manifests_root"]/"raw_manifest.json").read_text(encoding="utf-8"))
    entries=sorted((x for x in manifest["files"] if x["path"].startswith(LOCAL_PATH+"/")),key=lambda x:x["path"])
    digest=_manifest_hash(entries); marker=out/"PhysioCGM.done.json"; report_path=out/"PhysioCGM.json"
    try:
        if json.loads(marker.read_text(encoding="utf-8"))=={"dataset_manifest_hash":digest,"audit_code_version":CODE_VERSION}:
            return {"status":"skipped_valid_done_marker","report":json.loads(report_path.read_text(encoding="utf-8"))}
    except (OSError,json.JSONDecodeError): pass
    run_id=_new_run_id(); run_started=time.monotonic(); opened={}; failures=[]; inventories=[]; records=[]; profile_rows=[]
    journal=R4Journal(out/f"A2f.{run_id}.members.sqlite",run_id,DATASET_ID); stage={}; limit=int(phase.get("max_projected_seconds",MAX_RUNTIME_SECONDS))
    try:
        t0=time.perf_counter()
        for path in archives:
            try: opened[path]=zipfile.ZipFile(path,"r")
            except Exception: failures.append({"archive":path.name,"status":"failed","traceback":traceback.format_exc()})
        candidates=[]
        for path,archive in sorted(opened.items(),key=lambda x:x[0].name):
            try:
                inv,_,_=_archive_summary(path,archive,chunk_size,actual_seed,small_limit,only_members=set())
                inv["compressed_bytes"]=_tag(path.stat().st_size,"exact"); inventories.append(inv)
                candidates.extend((path,archive,m) for m in archive.infolist() if not m.is_dir() and m.filename.lower().endswith(".csv"))
            except Exception:
                failures.append({"archive":path.name,"status":"failed","traceback":traceback.format_exc()})
        candidates.sort(key=lambda x:(x[0].name,x[2].filename)); stage["archive_index_and_inventory_seconds"]=time.perf_counter()-t0
        total_bytes=sum(m.file_size for _,_,m in candidates); total_files=len(candidates)
        state_path=out/"A2f.run-state.json"
        _atomic_json(state_path,{"run_id":run_id,"inventory":inventories,"expected_members":[[p.name,m.filename] for p,_,m in candidates]},raw_root)
        worker_count=max(1,min(8,int(phase.get("workers",2))))
        heartbeat=ProgressWriter(out/"A2f.heartbeat.json",raw_root,total_files,total_bytes)
        pilot,reasons=_select_pilot_with_reasons(candidates,actual_seed)
        population_rows=_annotate_population(candidates)
        population_hash=hashlib.sha256(json.dumps(population_rows,sort_keys=True,separators=(",",":" )).encode()).hexdigest()
        population_path=out/"physiocgm_population.json"
        if population_path.exists():
            existing_population=json.loads(population_path.read_text(encoding="utf-8"))
            if existing_population.get("population_hash")!=population_hash:
                raise RuntimeError("saved central-directory population hash differs from this run")
        else:
            _atomic_json(population_path,{"dataset_id":DATASET_ID,"archive_count":len(opened),
                "member_count":sum(i["member_count"]["value"] for i in inventories),
                "csv_count":total_files,"uncompressed_csv_bytes":total_bytes,"population_hash":population_hash,
                "files":population_rows,"created_at":datetime.now(timezone.utc).isoformat()},raw_root)
        pilot_manifest_path=out/f"pilot_manifest.{CODE_VERSION}.{run_id}.json"
        population_by_key={(r["archive"],r["member"]):r for r in population_rows}
        _atomic_json(pilot_manifest_path,{"audit_id":DATASET_ID,"run_id":run_id,"code_version":CODE_VERSION,
            "selector_version":PILOT_SELECTOR_VERSION,"selection_timestamp":datetime.now(timezone.utc).isoformat(),
            "config_sha256":hashlib.sha256((root/"configs/audit.yaml").read_bytes()).hexdigest(),
            "seed":actual_seed,"population_hash":population_hash,"worker_count":worker_count,
            "selected_members":[{**population_by_key[(p.name,m.filename)],"selection_reason":reasons[(p.name,m.filename)]} for p,_,m in pilot]},raw_root)
        pilot_t0=time.monotonic(); pilot_cpu_t0=time.process_time()
        pilot_run=_run_archive_workers(pilot,workers=worker_count,journal=journal,heartbeat=heartbeat,
            run_id=run_id,audit_id=DATASET_ID,chunk_size=chunk_size,read_chunk_size=read_chunk_size,
            seed=actual_seed,small_limit=small_limit,phase="pilot",population_hash=population_hash,
            result_prefix="A2f.pilot.json",stop_after_seconds=float(phase.get("pilot_max_seconds",PILOT_MAX_SECONDS)))
        pilot_elapsed=max(time.monotonic()-pilot_t0,1e-9)
        pilot_cpu=time.process_time()-pilot_cpu_t0
        failures.extend(pilot_run["failures"])
        pilot_times=pilot_run["member_elapsed"]; profile_rows.extend(pilot_run["member_profiles"])
        pilot_rows=journal.records(); pilot_results={}
        for row in pilot_rows:
            if row["phase"]=="pilot" and row["result_status"]=="complete" and row["result_payload"]:
                pilot_results[(row["archive"],row["member"])]=json.loads(row["result_payload"])["result"]
        projection=_pilot_projection(candidates,pilot_times,pilot_elapsed,workers=worker_count)
        pilot_document={"run_id":run_id,
            "results":{f"{p.name}:{m.filename}":pilot_results[(p.name,m.filename)] for p,_,m in pilot}}
        pilot_total_elapsed=max(time.monotonic()-run_started,1e-9)
        pilot_failed=(bool(pilot_run["failures"]) or len(pilot_times)!=len(pilot))
        from yagvi.tools.a2f_r4_verify import verify_pilot
        pilot_r4=verify_pilot(pilot_manifest_path,journal.path)
        projection.update({"pilot_scanner_seconds":pilot_elapsed,"pilot_elapsed_seconds":pilot_total_elapsed,
                           "pilot_cpu_seconds":pilot_cpu,"run_id":run_id,"worker_count":worker_count,"pilot_members":[f"{p.name}:{m.filename}" for p,_,m in pilot],
                           "limit_seconds":limit,"pilot_cap_seconds":float(phase.get("pilot_max_seconds",PILOT_MAX_SECONDS)),
                           "pilot_stop_reason":pilot_run["stop_reason"],"pilot_failed":pilot_failed,
                           "pilot_r4_verified":pilot_r4["ok"]})
        projection["projected_total_seconds"]=pilot_total_elapsed+projection["projected_remaining_seconds"]
        projection["decision"]="stop" if (projection["projected_total_seconds"]>limit or pilot_failed or not pilot_r4["ok"] or pilot_elapsed>float(phase.get("pilot_max_seconds",PILOT_MAX_SECONDS))) else "proceed"
        pilot_document["projection"]=_tag_projection(projection)
        pilot_document["worker_count"]=_tag(worker_count,"exact")
        pilot_document["pilot_wall_seconds"]=_tag(pilot_elapsed,"measured(current-run pilot)")
        pilot_document["pilot_cpu_seconds"]=_tag(pilot_cpu,"measured(current-run pilot)")
        pilot_document["r4_verification"]=_tag_numeric_tree(pilot_r4)
        pilot_profile_totals=collections.defaultdict(float)
        for member_profile in profile_rows:
            for name,value in member_profile.items(): pilot_profile_totals[name]+=float(value)
        pilot_document["profiling_seconds_by_stage"]=_tag_numeric_tree(dict(sorted(pilot_profile_totals.items())))
        _atomic_json(out/"A2f.pilot.json",pilot_document,raw_root)
        _atomic_json(out/f"A2f.pilot_r4_verification.{run_id}.json",pilot_r4,raw_root)
        if projection["decision"]=="stop":
            pilot_journal_rows=journal.records(); expected_set={(p.name,m.filename) for p,_,m in candidates}
            pilot_set={(r["archive"],r["member"]) for r in pilot_journal_rows}
            set_hash=lambda values:hashlib.sha256(json.dumps(sorted([list(x) for x in values]),separators=(",", ":")).encode()).hexdigest()
            journal.close_durable(); heartbeat.maybe_write(force=True)
            stopped={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"status":"runtime_projection_exceeded",
                "run_id":run_id,"dataset_manifest_hash":digest,"archive_inventory":inventories,
                "runtime_projection":_tag_projection(projection),"r4_journal":str(journal.path),
                "r4_evidence":{"expected_members":_tag(len(expected_set),"exact"),"journal_members":_tag(len(pilot_set),"exact"),
                    "missing_members":_tag(len(expected_set-pilot_set),"exact"),"unexpected_members":_tag(len(pilot_set-expected_set),"exact"),
                    "duplicate_members":_tag(len(pilot_journal_rows)-len(pilot_set),"exact"),"expected_set_sha256":set_hash(expected_set),
                    "journal_set_sha256":set_hash(pilot_set),"complete_one_pass_set_verified":_tag(False,"exact")},
                "open_issues":["Stopped after the current-run production-scanner pilot; remaining CSV members were not scanned."]}
            t0=time.perf_counter(); _atomic_json(report_path,stopped,raw_root); _atomic(out/"PhysioCGM.md",_markdown(stopped),raw_root)
            gate_path=paths["reports_root"]/"gates"/"A2f.md"; _write_a2f_gate(gate_path,stopped,raw_root)
            pilot_profile_totals["heartbeat_progress_write_seconds"]=heartbeat.write_seconds
            pilot_profile_totals["final_serialization_and_atomic_writes"]=time.perf_counter()-t0
            pilot_profile_totals["archive_index_and_inventory_seconds"]=stage.get("archive_index_and_inventory_seconds",0.0)
            timing_md="# A2f timing report\n\n"+json.dumps(_tag_numeric_tree({"run_id":run_id,"projection":projection,
                "stages_seconds":dict(sorted(pilot_profile_totals.items()))}),indent=2,sort_keys=True)+"\n"
            _atomic(out/"timing_A2f.md",timing_md,raw_root)
            for artifact in (report_path,out/"PhysioCGM.md",out/"timing_A2f.md",gate_path):
                stamp_artifact(artifact,{"raw_manifest":paths["manifests_root"]/"raw_manifest.json"},cfg,actual_seed)
            return stopped

        streamed=sum(m.file_size for p,_,m in pilot if (p.name,m.filename) in pilot_results)
        runtime_stop=False; live_state={"elapsed_seconds":pilot_total_elapsed,"done_bytes":streamed,
            "fixed_overhead_seconds":max(0.0,pilot_total_elapsed-pilot_elapsed),
            "projected_total_seconds":projection["projected_total_seconds"],
            "model_status":"pilot estimate until representative remainder work is observed"}
        last_model_member_count=0
        def live_projection(done_bytes:int, _:float, remainder_samples:list[tuple])->str|None:
            nonlocal last_model_member_count
            nonlocal runtime_stop
            elapsed=max(time.monotonic()-run_started,1e-9)
            remainder_done=sum((x[1] if len(x)==3 else x[0]).file_size for x in remainder_samples)
            combined_samples=pilot_times+remainder_samples
            estimate=float(live_state["projected_total_seconds"])
            status=str(live_state["model_status"])
            if remainder_done>=max(1,int(total_bytes*.05)) and len(remainder_samples)>=10 and len(remainder_samples)//10>last_model_member_count:
                model=_pilot_projection(candidates,combined_samples,elapsed,workers=worker_count,bootstrap_iterations=0)
                estimate=elapsed+model["projected_remaining_seconds"]
                live_state["family_model_projected_remaining_seconds"]=model["projected_remaining_seconds"]
                live_state["remaining_bytes_after_completed_members"]=model["remaining_uncompressed_bytes"]
                live_state["observed_remainder_members"]=len(remainder_samples)
                live_state["model_status"]="refit from current-run pilot and completed remainder members"
                status=live_state["model_status"]; last_model_member_count=len(remainder_samples)//10
            live_state.update({"elapsed_seconds":elapsed,"done_bytes":done_bytes,"projected_total_seconds":estimate,"model_status":status})
            if elapsed>limit:
                runtime_stop=True
                return f"hard runtime limit {limit}s reached"
            if estimate>limit:
                runtime_stop=True
                return f"live current-run projection {estimate:.3f}s exceeds {limit}s"
            return None
        completed_keys={(r["archive"],r["member"]) for r in pilot_rows if r["result_status"]=="complete"}
        remainder=[item for item in candidates if (item[0].name,item[2].filename) not in completed_keys]
        if remainder:
            remainder_run=_run_archive_workers(remainder,workers=worker_count,journal=journal,heartbeat=heartbeat,
                run_id=run_id,audit_id=DATASET_ID,chunk_size=chunk_size,read_chunk_size=read_chunk_size,
                seed=actual_seed,small_limit=small_limit,phase="audit",population_hash=population_hash,
                result_prefix=f"PhysioCGM.{run_id}.json",progress_gate=live_projection)
            failures.extend(remainder_run["failures"])
            runtime_stop=runtime_stop or bool(remainder_run["stop_reason"])
            profile_rows.extend(remainder_run["member_profiles"])
        # Materialize in central-directory order, independent of worker completion order.
        journal_rows=journal.records()
        result_by_key={}
        for row in journal_rows:
            if row["result_status"]=="complete" and row["result_payload"]:
                result_by_key[(row["archive"],row["member"])]=json.loads(row["result_payload"])["result"]
        for path,_,member in candidates:
            measured=result_by_key.get((path.name,member.filename))
            if measured is None: continue
            rec=dict(measured); rec.update({"archive":path.name,"member":member.filename,
                "member_size_uncompressed":_tag(member.file_size,"exact"),"session_key":_session_key(member.filename)})
            records.append(rec)
        heartbeat.maybe_write(force=True); stage["heartbeat_progress_write_seconds"]=heartbeat.write_seconds
        journal_rows=journal.records(); expected={(p.name,m.filename) for p,_,m in candidates}
        actual={(r["archive"],r["member"]) for r in journal_rows}
        sizes={(p.name,m.filename):m.file_size for p,_,m in candidates}
        r4_ok=verify_r4_records(sizes,journal_rows)
        set_hash=lambda values:hashlib.sha256(json.dumps(sorted([list(x) for x in values]),separators=(",", ":")).encode()).hexdigest()
        journal.close_durable()
        from yagvi.tools.a2f_r4_verify import verify_full
        independent_r4=verify_full(out/"physiocgm_population.json",journal.path,audit_id=DATASET_ID,run_id=run_id)
        _atomic_json(out/f"A2f.r4_verification.{run_id}.json",independent_r4,raw_root)
        if runtime_stop or len(records)!=total_files or failures or not r4_ok or not independent_r4["ok"]:
            stopped={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"status":"runtime_stopped_incomplete" if runtime_stop else "failed",
                "run_id":run_id,"dataset_manifest_hash":digest,"archive_inventory":inventories,
                "runtime_projection":{**projection,"live_projection":_tag_projection(live_state)},
                "r4_evidence":{"expected_members":_tag(len(expected),"exact"),"journal_members":_tag(len(actual),"exact"),
                    "missing_members":_tag(len(expected-actual),"exact"),"unexpected_members":_tag(len(actual-expected),"exact"),
                    "duplicate_members":_tag(len(journal_rows)-len(actual),"exact"),"independent_verifier":_tag_numeric_tree(independent_r4),"expected_set_sha256":set_hash(expected),
                    "journal_set_sha256":set_hash(actual),"verified":_tag(r4_ok,"exact"),"journal":str(journal.path)},
                "member_failures":failures,"open_issues":["Run is incomplete; no done-marker was created."]}
            t0=time.perf_counter(); _atomic_json(report_path,stopped,raw_root); _atomic(out/"PhysioCGM.md",_markdown(stopped),raw_root)
            gate_path=paths["reports_root"]/"gates"/"A2f.md"; _write_a2f_gate(gate_path,stopped,raw_root)
            partial_profile=collections.defaultdict(float)
            for member_profile in profile_rows:
                for name,value in member_profile.items(): partial_profile[name]+=float(value)
            partial_profile["heartbeat_progress_write_seconds"]=heartbeat.write_seconds
            partial_profile["final_serialization_and_atomic_writes"]=time.perf_counter()-t0
            partial_profile.update(stage)
            timing_md="# A2f timing report\n\n"+json.dumps(_tag_numeric_tree({"run_id":run_id,"projection":projection,
                "stages_seconds":dict(sorted(partial_profile.items()))}),indent=2,sort_keys=True)+"\n"
            _atomic(out/"timing_A2f.md",timing_md,raw_root)
            for artifact in (report_path,out/"PhysioCGM.md",out/"timing_A2f.md",gate_path):
                stamp_artifact(artifact,{"raw_manifest":paths["manifests_root"]/"raw_manifest.json"},cfg,actual_seed)
            return stopped
        participants=collections.defaultdict(set); sessions=collections.defaultdict(set); groups=collections.defaultdict(list); sync=collections.defaultdict(list)
        for rec in records:
            cohort="cohort_1" if path_cohort(rec["archive"])=="c1" else "cohort_2"; subject=rec["archive"].split("_raw")[0]
            participants[cohort].add(subject); sessions[f"{cohort}:{subject}"].add(rec["session_key"])
            channel=rec.get("channel") or PurePosixPath(rec["member"]).stem; groups[channel].append(rec)
            if rec.get("start_epoch_seconds",{}).get("value") is not None:
                sync[f"{rec['archive']}:{rec['session_key']}"].append({"channel":channel,"start_epoch_seconds":rec["start_epoch_seconds"]})
        summaries={}
        for channel,rows in sorted(groups.items()):
            rate_entries=[r.get("native_sampling_rate_hz",r.get("declared_rate_hz",_tag(None,"unknown"))) for r in rows]
            rate=rate_entries[0].get("value") if rate_entries else None
            declared_entry=rows[0].get("declared_rate_hz",_tag(None,"unknown"))
            nums=[r.get("data_rows",{}).get("value") for r in rows]
            hours=sum(n/entry["value"]/3600 for n,entry in zip(nums,rate_entries) if n is not None and entry.get("value")) if rate_entries else None
            hour_depth=rate_entries[0].get("depth","unknown") if rate_entries and all(e.get("depth")==rate_entries[0].get("depth") for e in rate_entries) else "unknown"
            empirical_rows=[r for r in rows if r.get("role")=="raw waveform" and not r["member"].startswith("e4/")]
            timestamped_rows=[r for r in empirical_rows if _has_sampled_timestamp_tokens(r)]
            empirical=bool(timestamped_rows) and all(
                r.get("rate_independently_timestamp_fit",{}).get("value") is not None for r in timestamped_rows)
            summaries[channel]={"file_count":_tag(len(rows),"exact"),"rows_sum":_tag(sum(x for x in nums if x is not None),"exact" if all(r.get("data_rows",{}).get("depth")=="exact" for r in rows) else "unknown"),
                "declared_rate_hz":declared_entry,
                "native_sampling_rate_hz":_tag(rate,hour_depth if rate is not None else "unknown"),"rate_empirically_verified":_tag(empirical,"exact"),
                "data_bearing_hours_from_rows_and_native_rate":_tag(hours,hour_depth if hours is not None else "unknown"),
                "classification":rows[0].get("role","unknown"),"files":rows}
        timing_totals=collections.defaultdict(float)
        for member_profile in profile_rows:
            for name,value in member_profile.items(): timing_totals[name]+=float(value)
        elapsed=time.monotonic()-run_started
        report={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"dataset_manifest_hash":digest,"run_id":run_id,
            "status":"complete","seed":_tag(actual_seed,"exact"),"worker_count":_tag(int(phase.get("workers",1)),"exact"),
            "runtime_projection":{**_tag_projection(projection),"live_projection":_tag_projection(live_state)},"actual_audit_seconds":_tag(elapsed,"measured(A2f wall time)"),"archive_inventory":inventories,
            "participants":{k:{"count":_tag(len(v),"exact"),"identifiers":sorted(v)} for k,v in sorted(participants.items())},
            "sessions_per_participant":{k:_tag(len(v),"exact") for k,v in sorted(sessions.items())},"streams":summaries,
            "synchronization_evidence":{k:v for k,v in sorted(sync.items())},"member_pass_evidence":{"journal":str(out/f"A2f.{run_id}.members.sqlite"),"members_expected":_tag(total_files,"exact"),"members_verified":_tag(len(journal_rows),"exact"),
                "missing_members":_tag(len(expected-actual),"exact"),"unexpected_members":_tag(len(actual-expected),"exact"),"duplicate_members":_tag(len(journal_rows)-len(actual),"exact"),
                "expected_set_sha256":set_hash(expected),"journal_set_sha256":set_hash(actual),"all_exactly_one_pass":_tag(r4_ok,"exact")},
            "profiling_seconds_by_stage":_tag_numeric_tree(dict(sorted(timing_totals.items())),"measured(stage accumulation)"),"member_failures":failures,
            "independent_r4_verification":_tag_numeric_tree(independent_r4),
            "wearable_device_and_placement":{"value":"unknown; local document contents were not decoded under R4","depth":"unknown"},
            "population":{"value":"unknown; local document contents were not decoded under R4","depth":"unknown"},
            "sleep_labels":{"value":"not established from sampled CSV headers; documentation contents not decoded","depth":"unknown"},
            "time_zone":"unspecified; local documentation not decoded","open_issues":["E4 sampling rates are metadata-derived; sample rows do not carry timestamps for independent rate fitting.","Local documentation members were inventory-only."]}
        zephyr_waveforms=[r for r in records if r.get("role")=="raw waveform" and not r["member"].startswith("e4/")]
        e4_waveforms=[r for r in records if r.get("role")=="raw waveform" and r["member"].startswith("e4/")]
        timestamped_zephyr=[r for r in zephyr_waveforms if _has_sampled_timestamp_tokens(r)]
        no_timestamp_zephyr=[r for r in zephyr_waveforms if not _has_sampled_timestamp_tokens(r)]
        zephyr_rates_ok=bool(timestamped_zephyr) and all(
            r.get("rate_independently_timestamp_fit",{}).get("value") is not None for r in timestamped_zephyr)
        e4_rates_ok=bool(e4_waveforms) and all(r.get("declared_rate_hz",{}).get("value") is not None and r.get("declared_rate_hz",{}).get("depth")=="header-derived" for r in e4_waveforms)
        report["measurement_gate"]={"zephyr_rates_timestamp_regression_verified":_tag(zephyr_rates_ok,"exact"),
            "zephyr_timestamped_waveform_members":_tag(len(timestamped_zephyr),"exact"),
            "zephyr_waveform_members_without_sampled_timestamps":_tag(len(no_timestamp_zephyr),"exact"),
            "zephyr_no_timestamp_members_by_channel":{channel:_tag(sum(r.get("channel")==channel for r in no_timestamp_zephyr),"exact")
                for channel in sorted({r.get("channel","unknown") for r in no_timestamp_zephyr})},
            "e4_rates_header_derived":_tag(e4_rates_ok,"exact"),"status":"pass" if zephyr_rates_ok and e4_rates_ok else "fail"}
        if not zephyr_rates_ok or not e4_rates_ok:
            report["status"]="failed"; report["open_issues"].append("Zephyr timestamp-fit rates or E4 header-derived rates are incomplete.")
        elif no_timestamp_zephyr:
            report["open_issues"].append(
                f"{len(no_timestamp_zephyr)} Zephyr waveform members have no sampled per-row timestamps; "
                "their independent timestamp-derived rates are unknown and are not represented as verified.")
        t0=time.perf_counter(); _atomic_json(report_path,report,raw_root); _atomic(out/"PhysioCGM.md",_markdown(report),raw_root)
        gate_path=paths["reports_root"]/"gates"/"A2f.md"; _write_a2f_gate(gate_path,report,raw_root)
        timing_totals["final_serialization_and_atomic_writes"]=time.perf_counter()-t0
        timing_totals.update(stage)
        timing_md="# A2f timing report\n\n"+json.dumps(_tag_numeric_tree({"run_id":run_id,"worker_count":report["worker_count"],"projection":projection,
            "actual_end_to_end_seconds":elapsed,"stages_seconds":dict(sorted(timing_totals.items()))}),indent=2,sort_keys=True)+"\n"
        _atomic(out/"timing_A2f.md",timing_md,raw_root)
        for output in (report_path,out/"PhysioCGM.md",out/"timing_A2f.md",gate_path):
            stamp_artifact(output,{"raw_manifest":paths["manifests_root"]/"raw_manifest.json"},cfg,actual_seed)
        if report["status"]=="complete" and independent_r4["ok"]: _atomic_json(marker,{"dataset_manifest_hash":digest,"audit_code_version":CODE_VERSION},raw_root)
        return report
    finally:
        for archive in opened.values(): archive.close()


def path_cohort(name: str) -> str:
    return "c1" if name.startswith("c1") else "c2" if name.startswith("c2") else "unknown"


def write_stopped_report(*, repository_root: Path, elapsed_seconds: float,
                         files_done: int, files_total: int, observed_mb_s: float,
                         projected_total_seconds: float) -> dict[str, Any]:
    """Reconstruct stopped outputs from the run snapshot; never reopen an archive."""
    root=repository_root.resolve(); paths=load_paths(root/"configs/paths.yaml")
    raw_root=paths["raw_root"]; out=paths["reports_root"]/"audit"
    state=json.loads((out/"A2f.run-state.json").read_text(encoding="utf-8"))
    manifest=json.loads((paths["manifests_root"]/"raw_manifest.json").read_text(encoding="utf-8"))
    entries=sorted((x for x in manifest["files"] if x["path"].startswith(LOCAL_PATH+"/")),key=lambda x:x["path"])
    projection={"measured_mb_per_second":_tag(observed_mb_s,f"sampled({files_done}/{files_total})" if files_total else "unknown"),
        "projected_total_seconds":_tag(projected_total_seconds,f"sampled({files_done}/{files_total})" if files_total else "unknown"),
        "elapsed_seconds":_tag(elapsed_seconds,f"sampled({files_done}/{files_total})" if files_total else "unknown"),
        "limit_seconds":_tag(1200,"exact"),"decision":"stop"}
    report={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"dataset_manifest_hash":_manifest_hash(entries),
        "run_id":state["run_id"],"status":"runtime_stopped_incomplete","archive_inventory":state["inventory"],
        "runtime_projection":projection,"open_issues":["Stopped report reconstructed from persisted central-directory inventory; no archive was reopened."]}
    _atomic_json(out/"PhysioCGM.json",report,raw_root); _atomic(out/"PhysioCGM.md",_markdown(report),raw_root)
    return report


def _population_markdown(rows: list[dict[str,Any]], inventory: list[dict[str,Any]], population_hash: str) -> str:
    archives=sorted({r["archive"] for r in rows}); families=sorted({r["family"] for r in rows})
    total_bytes=sum(r["uncompressed_bytes"] for r in rows); total_comp=sum(r["compressed_bytes"] for r in rows)
    lines=["# PhysioCGM central directory population", "",
        f"Population SHA256: `{population_hash}`.",
        f"Exact CSV population: {len(rows):,} members, {total_bytes:,} uncompressed bytes, {total_comp:,} compressed bytes.",
        "Families use member paths only. Archive names are workload partitions.", "",
        "## Per archive", "", "| Archive | Non-directory members | CSV members | Uncompressed CSV bytes | Compressed CSV bytes |", "|---|---:|---:|---:|---:|"]
    inv_by_archive={x["archive"]:x for x in inventory}
    for a in archives:
        subset=[r for r in rows if r["archive"]==a]
        inv=inv_by_archive.get(a,{})
        lines.append(f"| `{a}` | {inv.get('file_members','unknown')} | {len(subset)} | {sum(r['uncompressed_bytes'] for r in subset):,} | {sum(r['compressed_bytes'] for r in subset):,} |")
    lines += ["", "## Per family and tercile", "", "| Family | Members | Uncompressed bytes | Weighted ratio | Small / medium / large members | Tercile byte boundaries |", "|---|---:|---:|---:|---:|---|"]
    for family in families:
        subset=sorted([r for r in rows if r["family"]==family],key=lambda r:(r["uncompressed_bytes"],r["archive"],r["member"]))
        counts={s:sum(r["size_stratum"]==s for r in subset) for s in ("small","medium","large")}
        ratio=sum(r["compressed_bytes"] for r in subset)/max(1,sum(r["uncompressed_bytes"] for r in subset))
        i1=max(1,math.ceil(len(subset)/3))-1; i2=max(1,math.ceil(2*len(subset)/3))-1
        lines.append(f"| `{family}` | {len(subset)} | {sum(r['uncompressed_bytes'] for r in subset):,} | {ratio:.6f} | {counts['small']} / {counts['medium']} / {counts['large']} | ≤{subset[i1]['uncompressed_bytes']:,}; ≤{subset[i2]['uncompressed_bytes']:,}; remainder |")
    all_ratios=[r["compression_ratio"] for r in rows]
    lines += ["", "Compression ratio distribution (member compressed bytes / uncompressed bytes): " +
        f"min {min(all_ratios):.8f}, p10 {float(np.percentile(all_ratios,10)):.8f}, median {float(np.median(all_ratios)):.8f}, p90 {float(np.percentile(all_ratios,90)):.8f}, max {max(all_ratios):.8f}."]
    matrix={(a,f):sum(r["archive"]==a and r["family"]==f for r in rows) for a in archives for f in families}
    lines += ["", "## Archive by family matrix", "", "| Archive | "+" | ".join(f"`{f}`" for f in families)+" |", "|---|"+"---:|"*len(families)]
    for a in archives: lines.append("| `"+a+"` | "+" | ".join(str(matrix[(a,f)]) for f in families)+" |")
    sorted_f=sorted(families,key=lambda f:sum(r["uncompressed_bytes"] for r in rows if r["family"]==f),reverse=True)
    lines += ["", "## Population characteristics", "", "Heavy families by uncompressed bytes: "+", ".join(f"`{f}` ({sum(r['uncompressed_bytes'] for r in rows if r['family']==f):,} bytes)" for f in sorted_f[:5])+"."]
    total_by_archive={a:sum(r["uncompressed_bytes"] for r in rows if r["archive"]==a) for a in archives}
    med=float(np.median(list(total_by_archive.values()))) if total_by_archive else 0
    unusual=[a for a,v in total_by_archive.items() if med and abs(v-med)/med>.20]
    lines.append("Archives over 20% from median CSV bytes: "+(", ".join(f"`{a}` ({total_by_archive[a]:,})" for a in unusual) if unusual else "none" )+".")
    lines.append("Archive byte totals are heterogeneous." if max(total_by_archive.values(),default=0)>1.1*min(total_by_archive.values(),default=0) else "Archive byte totals are similar.")
    lines += ["", "## Complete member inventory", "", "| Archive | Member | Family | Size stratum | Uncompressed | Compressed | Method | Ratio |", "|---|---|---|---|---:|---:|---:|---:|"]
    for r in rows:
        lines.append(f"| `{r['archive']}` | `{r['member']}` | `{r['family']}` | {r['size_stratum']} | {r['uncompressed_bytes']} | {r['compressed_bytes']} | {r['compression_method']} | {r['compression_ratio']:.8f} |")
    return "\n".join(lines)+"\n"


def run_a2f_pilot(*, repository_root: Path | None = None, seed: int | None = None,
                  prepare_only: bool = False) -> dict[str,Any]:
    """Run only the population pass and representative current-run pilot; never scan the remainder."""
    from yagvi.tools.a2f_r4_verify import verify_pilot
    root=(repository_root or Path(__file__).resolve().parents[3]).resolve()
    paths=load_paths(root/"configs/paths.yaml"); raw_root=paths["raw_root"]; out=paths["reports_root"] / "audit"
    out.mkdir(parents=True,exist_ok=True)
    cfg_path=root/"configs/audit.yaml"; cfg_bytes=cfg_path.read_bytes(); cfg=yaml.safe_load(cfg_bytes); phase=cfg.get("a2f",{})
    actual_seed=int(phase.get("sample_seed",cfg.get("seed",0)) if seed is None else seed)
    archives=sorted((raw_root/LOCAL_PATH).glob("*_raw*.zip"),key=lambda p:p.name)
    if len(archives)!=10: raise RuntimeError(f"expected 10 PhysioCGM RAW archives, found {len(archives)}")
    audit_id="physiocgm-a2f"; run_id=None; chunk_size=int(phase.get("chunk_size_bytes",1_048_576)); read_chunk_size=int(phase.get("read_chunk_size_bytes",chunk_size)); small_limit=int(phase.get("small_quoted_csv_max_bytes",16*1024*1024))
    opened={}; candidates=[]; inv_started=time.monotonic(); cpu_started=time.process_time()
    try:
        for path in archives:
            archive=zipfile.ZipFile(path,"r"); opened[path]=archive
            candidates.extend((path,archive,m) for m in archive.infolist() if not m.is_dir() and m.filename.lower().endswith(".csv"))
        candidates.sort(key=lambda x:(x[0].name,x[2].filename))
        population=_annotate_population(candidates)
        population_hash=hashlib.sha256(json.dumps(population,sort_keys=True,separators=(",",":" )).encode()).hexdigest()
        inventory_seconds=time.monotonic()-inv_started
        total_bytes=sum(r["uncompressed_bytes"] for r in population); total_comp=sum(r["compressed_bytes"] for r in population)
        if len(candidates)!=EXPECTED_PILOT_CSV_MEMBERS or total_bytes!=EXPECTED_PILOT_CSV_BYTES:
            report={"status":"population_mismatch","archives":len(archives),"csv_members":len(candidates),"uncompressed_csv_bytes":total_bytes,"expected_csv_members":EXPECTED_PILOT_CSV_MEMBERS,"expected_uncompressed_csv_bytes":EXPECTED_PILOT_CSV_BYTES,"population_hash":population_hash}
            _atomic_json(out/"physiocgm_population.json",report,raw_root)
            _atomic(out/"physiocgm_population.md",_population_markdown(population,[],population_hash),raw_root)
            return report
        population_md=out/"physiocgm_population.md"; population_json=out/"physiocgm_population.json"
        per_archive=[]
        for path,archive in sorted(opened.items(),key=lambda kv:kv[0].name):
            infos=archive.infolist(); non_dirs=[m for m in infos if not m.is_dir()]
            archive_rows=[r for r in population if r["archive"]==path.name]
            per_archive.append({"archive":path.name,"central_directory_entries":len(infos),"directory_entries":len(infos)-len(non_dirs),
                "file_members":len(non_dirs),"csv_members":len(archive_rows),
                "uncompressed_csv_bytes":sum(r["uncompressed_bytes"] for r in archive_rows),
                "compressed_csv_bytes":sum(r["compressed_bytes"] for r in archive_rows)})
        pop_doc={"dataset_id":DATASET_ID,"archive_count":10,"central_directory_entries":sum(x["central_directory_entries"] for x in per_archive),
            "directory_entries":sum(x["directory_entries"] for x in per_archive),"member_count":sum(x["file_members"] for x in per_archive),
            "csv_count":len(candidates),"uncompressed_csv_bytes":total_bytes,"compressed_csv_bytes":total_comp,
            "population_hash":population_hash,"per_archive":per_archive,"files":population,"created_at":datetime.now(timezone.utc).isoformat()}
        _atomic_json(population_json,pop_doc,raw_root); _atomic(population_md,_population_markdown(population,per_archive,population_hash),raw_root)
        target_bytes=int(phase.get("pilot_target_bytes",PILOT_TARGET_BYTES)); pilot_cap=float(phase.get("pilot_max_seconds",PILOT_MAX_SECONDS))
        selected,reasons=_select_pilot_with_reasons(candidates,actual_seed,target_bytes)
        selected_keys={(p.name,m.filename) for p,_,m in selected}
        # Check selector invariants before persisting or streaming.
        archive_names={p.name for p in archives}; selected_archives={p.name for p,_,_ in selected}
        total_pop_bytes=sum(r["uncompressed_bytes"] for r in population)
        family_bytes=collections.Counter(); family_members=collections.Counter()
        for r in population: family_bytes[r["family"]]+=r["uncompressed_bytes"]; family_members[r["family"]]+=1
        required_families={f for f in family_bytes if family_bytes[f]>=.01*total_pop_bytes or family_members[f]>=.01*len(population)}
        selected_families={_modality(m) for _,_,m in selected}
        if len(selected_keys)!=len(selected) or selected_archives!=archive_names or not required_families<=selected_families:
            raise RuntimeError("pilot selector failed uniqueness, archive coverage, or family coverage")
        if sum(m.file_size>500_000_000 for _,_,m in selected)>2: raise RuntimeError("pilot selector exceeded the >500 MB member cap")
        row_by_key={(r["archive"],r["member"]):r for r in population}
        selected_records=[]
        for p,_,m in selected:
            row=row_by_key[(p.name,m.filename)]
            selected_records.append({**row,"selection_reason":reasons[(p.name,m.filename)]})
        selected_bytes=sum(r["uncompressed_bytes"] for r in selected_records)
        if selected_bytes>target_bytes: raise RuntimeError(f"mandatory pilot coverage exceeds {target_bytes} byte target")
        largest_row=max(population,key=lambda r:(r["uncompressed_bytes"],r["archive"],r["member"]))
        if (largest_row["archive"],largest_row["member"]) not in selected_keys: raise RuntimeError("largest population member missing from pilot")
        for family in sorted(family_bytes):
            rows_f=[r for r in population if r["family"]==family]
            if sum(r["uncompressed_bytes"] for r in rows_f)<.05*total_pop_bytes: continue
            strata_in_pilot={r["size_stratum"] for r in selected_records if r["family"]==family}
            if not {"small","medium","large"}<=strata_in_pilot:
                raise RuntimeError(f"heavy family {family} lacks pilot size-stratum coverage")
        for family in sorted({r["family"] for r in selected_records}):
            pop=[r for r in population if r["family"]==family]; pil=[r for r in selected_records if r["family"]==family]
            popratio=sum(r["compressed_bytes"] for r in pop)/max(1,sum(r["uncompressed_bytes"] for r in pop))
            pilratio=sum(r["compressed_bytes"] for r in pil)/max(1,sum(r["uncompressed_bytes"] for r in pil))
            if abs(pilratio-popratio)>.15*max(popratio,1e-12):
                raise RuntimeError(f"pilot compression balance exceeds 15% for represented family {family}")
        # Keep each scanner revision bound to its own pilot manifest. A code
        # change must create fresh measurements rather than reusing prior-run
        # results under a new implementation.
        manifest_path=out/f"pilot_manifest.{CODE_VERSION}.json"; config_hash=hashlib.sha256(cfg_bytes).hexdigest()
        if manifest_path.exists():
            manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("population_hash")!=population_hash:
                raise RuntimeError("persisted pilot population hash does not match current central-directory inventory")
            if manifest.get("config_sha256")!=config_hash or manifest.get("seed")!=actual_seed or manifest.get("selector_version")!=PILOT_SELECTOR_VERSION:
                raise RuntimeError("persisted pilot manifest config, seed, or selector version mismatch; refusing reselection")
            run_id=manifest["run_id"]
            prior_selected={(r["archive"],r["member"]):r for r in manifest.get("selected_members",[])}
            if set(prior_selected)!={(p.name,m.filename) for p,_,m in selected}:
                raise RuntimeError("persisted pilot selection differs from deterministic selection")
            selected_records=[prior_selected[(p.name,m.filename)] for p,_,m in selected]
        else:
            run_id=_new_run_id()
            manifest={"audit_id":audit_id,"run_id":run_id,"selector_version":PILOT_SELECTOR_VERSION,
                "code_version":CODE_VERSION,"config_sha256":config_hash,"seed":actual_seed,
                "population_hash":population_hash,"selection_timestamp":datetime.now(timezone.utc).isoformat(),
                "target_bytes":target_bytes,"actual_selected_bytes":sum(m.file_size for _,_,m in selected),
                "target_member_count":max(len(selected),round(target_bytes/(total_pop_bytes/len(population)))),
            "actual_selected_member_count":len(selected),"selected_members":selected_records}
            _atomic_json(manifest_path,manifest,raw_root)
        if prepare_only:
            for artifact in (population_md,population_json,manifest_path):
                stamp_artifact(artifact,{"raw_manifest":paths["manifests_root"]/"raw_manifest.json"},cfg,actual_seed)
            return {"status":"selection_prepared","run_id":run_id,"population_hash":population_hash,
                "population":{"archives":len(archives),"members":sum(x["file_members"] for x in per_archive),
                    "central_directory_entries":sum(x["central_directory_entries"] for x in per_archive),
                    "directory_entries":sum(x["directory_entries"] for x in per_archive),
                    "csv_members":len(population),"uncompressed_csv_bytes":total_bytes,"compressed_csv_bytes":total_comp},
                "pilot_manifest":str(manifest_path),"selected_members":selected_records,
                "selected_bytes":manifest["actual_selected_bytes"],"selected_member_count":len(selected_records)}
        journal_path=out/f"A2f.pilot.{run_id}.members.sqlite"; journal=R4Journal(journal_path,run_id,audit_id)
        heartbeat=ProgressWriter(out/"A2f.pilot.heartbeat.json",raw_root,len(selected),manifest["actual_selected_bytes"])
        result_path=out/f"pilot_results.{run_id}.json"; results={}; durations=[]; profiles=[]; member_cpus=[]
        pilot_wall_start=time.monotonic(); pilot_cpu_start=time.process_time(); stopped_reason=None
        resumed_elapsed=0.0; new_member_cpu=0.0
        prior_rows={(r["archive"],r["member"]):r for r in journal.records()}
        for path,archive,member in selected:
            key=f"{path.name}:{member.filename}"
            prior=prior_rows.get((path.name,member.filename))
            if prior and prior["result_status"]=="complete" and prior.get("result_payload"):
                payload=json.loads(prior["result_payload"])
                if "result" not in payload:
                    stopped_reason=f"completed journal entry lacks resumable result payload: {key}"; break
                result=payload["result"]; elapsed=float(payload["elapsed_seconds"]); profile=payload["stage_timings"]
                results[key]=result; durations.append((member,elapsed)); profiles.append(profile)
                member_cpus.append(float(payload.get("cpu_seconds",0.0)))
                resumed_elapsed+=elapsed
                _atomic_json(result_path,{"audit_id":audit_id,"run_id":run_id,"population_hash":population_hash,"results":results},raw_root)
                continue
            if prior:
                stopped_reason=f"member has prior incomplete/open journal entry and cannot be reopened: {key}"; break
            def progress(n:int)->None:
                heartbeat.add_bytes(n)
                if time.monotonic()-pilot_wall_start>pilot_cap:
                    raise TimeoutError(f"pilot wall-time cap {pilot_cap:g}s exceeded")
            cpu0=time.process_time()
            try:
                result,elapsed,profile=_member_scan(path,archive,member,journal=journal,run_id=run_id,
                    chunk_size=chunk_size,read_chunk_size=read_chunk_size,seed=actual_seed,small_limit=small_limit,progress=progress,
                    result_reference=f"pilot_results.{run_id}.json#results/{key}",phase="pilot",population_hash=population_hash)
                member_cpu=time.process_time()-cpu0; member_cpus.append(member_cpu); new_member_cpu+=member_cpu; durations.append((member,elapsed)); profiles.append(profile)
                journal.mark(path.name,member.filename,result_payload=json.dumps({"result":result,"elapsed_seconds":elapsed,
                    "stage_timings":profile,"cpu_seconds":member_cpu},ensure_ascii=False,separators=(",",":")))
                results[key]=result
                _atomic_json(result_path,{"audit_id":audit_id,"run_id":run_id,"population_hash":population_hash,"results":results},raw_root)
                heartbeat.file_done(member.file_size)
                if resumed_elapsed+(time.monotonic()-pilot_wall_start)>pilot_cap:
                    stopped_reason=f"pilot wall-time cap {pilot_cap:g}s exceeded after member completion"
                    break
            except Exception as exc:
                stopped_reason=f"{type(exc).__name__}: {exc}"
                journal.db.commit(); heartbeat.maybe_write(force=True)
                break
        pilot_wall=resumed_elapsed+(time.monotonic()-pilot_wall_start)
        pilot_cpu=sum(member_cpus)+max(0.0,time.process_time()-pilot_cpu_start-new_member_cpu)
        projection=_pilot_projection(candidates,durations,pilot_wall)
        projection.update({"decision":_pilot_decision(projection["projected_total_seconds"],pilot_wall,pilot_cap,bool(stopped_reason)),
            "hard_limit_seconds":1200,"conservative_review_band_seconds":int(phase.get("pilot_review_band_seconds",1080)),"pilot_cap_seconds":pilot_cap,
            "wall_seconds":pilot_wall,"cpu_seconds":pilot_cpu,"inventory_seconds":inventory_seconds,
            "population_hash":population_hash,"run_id":run_id})
        # Family compression coverage is report-only unless target deviation is above 15%; selector attempts balancing.
        compression={}
        for family in sorted(family_bytes):
            pop=[r for r in population if r["family"]==family]; pil=[r for r in selected_records if r["family"]==family]
            popratio=sum(r["compressed_bytes"] for r in pop)/max(1,sum(r["uncompressed_bytes"] for r in pop))
            pilratio=sum(r["compressed_bytes"] for r in pil)/max(1,sum(r["uncompressed_bytes"] for r in pil)) if pil else None
            compression[family]={"population_weighted_ratio":popratio,"pilot_weighted_ratio":pilratio,
                "relative_deviation":abs(pilratio-popratio)/max(popratio,1e-12) if pilratio is not None else None,
                "within_15_percent":bool(pilratio is not None and abs(pilratio-popratio)<=.15*max(popratio,1e-12))}
        manifest["compression_balance"]=compression
        _atomic_json(manifest_path,manifest,raw_root)
        rows=journal.records(); expected_sizes={(p.name,m.filename):m.file_size for p,_,m in selected}
        simple_ok=verify_r4_records(expected_sizes,rows)
        journal.close_durable()
        independent=verify_pilot(manifest_path,journal_path)
        stage_totals=collections.defaultdict(float)
        for prof in profiles:
            for name,value in prof.items(): stage_totals[name]+=float(value)
        stage_totals["archive_inventory_wall_seconds"]=inventory_seconds
        stage_totals["pilot_cpu_seconds"]=pilot_cpu
        stage_totals["pilot_wall_seconds"]=pilot_wall
        timing={"audit_id":audit_id,"run_id":run_id,"wall_seconds":pilot_wall,"cpu_seconds":pilot_cpu,
            "stage_seconds":dict(sorted(stage_totals.items())),"member_cpu_seconds":member_cpus,
            "pilot_bytes_completed":sum(m.file_size for m,_ in durations),"pilot_members_completed":len(durations),
            "projection":projection,"stopped_reason":stopped_reason}
        _atomic_json(out/f"timing_A2f_pilot.{run_id}.json",timing,raw_root)
        timing_md="# A2f pilot timing\n\n"+json.dumps(_tag_numeric_tree(timing),indent=2,sort_keys=True)+"\n"
        _atomic(out/"timing_A2f_pilot.md",timing_md,raw_root)
        _atomic_json(out/f"A2f.pilot_r4_verification.{run_id}.json",independent,raw_root)
        compression_ok=all(v["within_15_percent"] for v in compression.values() if v["pilot_weighted_ratio"] is not None)
        evidence_ok=not stopped_reason and pilot_wall<=pilot_cap and independent["ok"] and simple_ok and compression_ok
        if evidence_ok and projection["decision"]=="recommend_continue":
            gate="PASS"
        elif evidence_ok and projection["decision"]=="human_review":
            gate="PASS-WITH-CONDITIONS"
        else:
            gate="FAIL"
        report={"status":gate,"pilot_status":"completed" if not stopped_reason else "stopped",
            "stop_reason":stopped_reason,"audit_id":audit_id,"run_id":run_id,"population_hash":population_hash,
            "population":{"archives":len(archives),"members":sum(x["file_members"] for x in per_archive),
                "central_directory_entries":sum(x["central_directory_entries"] for x in per_archive),
                "directory_entries":sum(x["directory_entries"] for x in per_archive),"csv_members":len(population),
                "uncompressed_csv_bytes":total_bytes,"compressed_csv_bytes":total_comp,"family_count":len(family_bytes)},
            "pilot":{"selected_members":len(selected),"completed_members":len(durations),"selected_bytes":manifest["actual_selected_bytes"],
                "completed_bytes":sum(m.file_size for m,_ in durations),"archive_coverage":len(selected_archives),
                "family_coverage":sorted(selected_families),"selection_manifest":str(manifest_path),"journal":str(journal_path),
                "r4_independent_verification":independent,"r4_main_verification":simple_ok,
                "compression_balance":compression},"runtime_projection":projection}
        _atomic_json(out/f"A2f-pilot-report.{run_id}.json",report,raw_root)
        _atomic(out/"A2f-pilot-report.md",_pilot_report_markdown(report,selected_records,timing),raw_root)
        gate_md=_pilot_gate_markdown(report)
        _atomic(paths["reports_root"]/"gates"/"A2f-pilot.md",gate_md,raw_root)
        # Keep required stable artifact names while retaining all run-specific evidence files.
        for artifact in (population_md,population_json,manifest_path,out/"timing_A2f_pilot.md",out/"A2f-pilot-report.md",paths["reports_root"]/"gates"/"A2f-pilot.md",result_path,out/f"A2f.pilot_r4_verification.{run_id}.json"):
            stamp_artifact(artifact,{"raw_manifest":paths["manifests_root"]/"raw_manifest.json"},cfg,actual_seed)
        return report
    finally:
        for archive in opened.values(): archive.close()


def _pilot_report_markdown(report:dict[str,Any], selected:list[dict[str,Any]], timing:dict[str,Any])->str:
    proj=report["runtime_projection"]; pilot=report["pilot"]
    lines=["# A2f pilot report", "", f"Status: **{report['status']}**. Pilot: **{report['pilot_status']}**.",
        f"Run `{report['run_id']}`, population hash `{report['population_hash']}`.",
        f"Pilot selected {pilot['selected_members']} members and {pilot['selected_bytes']:,} bytes; {pilot['completed_members']} members completed.",
        f"Observed wall time {proj['wall_seconds']:.3f}s, CPU time {proj['cpu_seconds']:.3f}s, throughput {proj['measured_mb_per_second']:.3f} MB/s.",
        f"Projected total {proj['projected_total_seconds']:.3f}s; bootstrap 95% interval {proj['bootstrap_95_percent_seconds']}s; decision `{proj['decision']}`.",
        "", "## Family projection", "", "| Family | Rate MB/s | Fixed overhead s/member | Remaining bytes | Remaining members | Projected seconds |", "|---|---:|---:|---:|---:|---:|"]
    for f,d in proj["families"].items(): lines.append(f"| `{f}` | {d['rate_bytes_per_second']/1e6:.4f} | {d['fixed_member_overhead_seconds']:.6f} | {d['remaining_bytes']:,} | {d['remaining_members']} | {d['projected_remaining_seconds']:.3f} |")
    lines += ["", "## Stage timing seconds", "", "| Stage | Seconds |", "|---|---:|"]
    for k,v in timing["stage_seconds"].items(): lines.append(f"| `{k}` | {v:.6f} |")
    lines += ["", "## Selected members", "", "| Archive | Member | Family | Size stratum | Bytes | Compressed | Ratio | Reason |", "|---|---|---|---|---:|---:|---:|---|"]
    for r in selected: lines.append(f"| `{r['archive']}` | `{r['member']}` | `{r['family']}` | {r['size_stratum']} | {r['uncompressed_bytes']:,} | {r['compressed_bytes']:,} | {r['compression_ratio']:.6f} | {r['selection_reason']} |")
    lines += ["", "No non-pilot CSV member was opened. A full A2f scan was not run."]
    if report["stop_reason"]: lines.append("Stop reason: "+report["stop_reason"])
    return "\n".join(lines)+"\n"


def _pilot_gate_markdown(report:dict[str,Any])->str:
    p=report["runtime_projection"]
    decision={"recommend_continue":"recommend separate full A2f execution after review",
        "human_review":"stop for human review, projection lies in 1080 to 1200 second band",
        "hard_stop_runtime":"hard stop, projected total exceeds 1200 seconds",
        "hard_stop_pilot_time":"hard stop, pilot exceeded 120 second cap",
        "hard_stop_pilot_error":"hard stop, pilot failed"}.get(p["decision"],p["decision"])
    return ("# A2f pilot gate\n\n"+f"**{report['status']}**\n\n"+
        f"Pilot status: {report['pilot_status']}.\n\nDecision: {decision}.\n\n"+
        f"Projected total: {p['projected_total_seconds']:.3f} seconds. Hard limit: 1200 seconds. "+
        f"Pilot cap: 120 seconds. Bootstrap 95% interval: {p['bootstrap_95_percent_seconds']}.\n\n"+
        f"Population hash: `{report['population_hash']}`. Run: `{report['run_id']}`.\n\n"+
        "This pilot gate does not execute the remaining CSV members or create an A2f done marker.\n")


def main() -> None:
    parser = argparse.ArgumentParser(); parser.add_argument("--seed", type=int); args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run_a2f(seed=args.seed)
    print(json.dumps({"status": result.get("status"), "dataset_id": DATASET_ID}, sort_keys=True))


if __name__ == "__main__":
    main()
