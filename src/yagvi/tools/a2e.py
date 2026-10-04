"""A2e D1NAMO sparse, read-only archive audit."""
from __future__ import annotations

import argparse
import collections
import csv
import contextlib
import hashlib
import json
import logging
import os
import re
import tempfile
import time
import traceback
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from yagvi.paths import load_paths
from yagvi.provenance import stamp_artifact
from yagvi.raw_guard import assert_not_under_raw
from yagvi.tools import a2a

CODE_VERSION = "a2e-d1namo-sparse-2"
DATASET_ID = "d1namo"
LOCAL_PATH = "d1namo"
MAX_RUNTIME_SECONDS = 1200
LOG = logging.getLogger("yagvi.a2e")
PILOT_PREFERENCES = {
    "diabetes_subset_ecg_data/001/sensor_data/2014_10_02-10_56_44/2014_10_02-10_56_44_ECG.csv",
    "diabetes_subset_pictures-glucose-food-insulin/002/food.csv",
    "diabetes_subset_sensor_data/004/sensor_data/2014_10_03-08_05_42/2014_10_03-08_05_42_Summary.csv",
    "healthy_subset_ecg_data/014/sensor_data/2014_10_02-07_06_16/2014_10_02-07_06_16_ECG.csv",
    "healthy_subset_pictures-glucose-food/020/glucose.csv",
    "healthy_subset_sensor_data/017/sensor_data/2014_10_03-08_12_11/2014_10_03-08_12_11_Summary.csv",
}


def _tag(value: Any, depth: str) -> dict[str, Any]:
    return {"value": value, "depth": depth}


def data_bearing_hours(rows: int, rate_hz: float) -> float:
    return rows / rate_hz / 3600.0


def interval_minus_data_bearing(interval_hours: float, rows: int, rate_hz: float) -> float:
    return interval_hours - data_bearing_hours(rows, rate_hz)


def combine_date_time(date_values: list[str], time_values: list[str]) -> tuple[list[str], str, bool]:
    import numpy as np
    combined, fmt=a2a.combine_date_time(date_values,time_values)
    parsed=np.asarray(combined,dtype="datetime64[ns]")
    return combined,fmt,bool(len(parsed)<2 or np.all(np.diff(parsed.astype("int64"))>0))


def _atomic(path: Path, payload: str, raw_root: Path) -> None:
    assert_not_under_raw(path, raw_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _dataset_hash(entries: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _role(name: str) -> str:
    base = PurePosixPath(name).name.casefold()
    if base.endswith("_ecg.csv"): return "ECG waveform"
    if base.endswith("_accel.csv"): return "accelerometer waveform"
    if base.endswith("_breathing.csv"): return "respiration waveform"
    if base.endswith("_summary.csv"): return "derived sensor summary"
    if base.endswith("_bb.csv"): return "beat-to-beat interval events"
    if base.endswith("_rr.csv"): return "R-to-R interval events"
    if base == "glucose.csv": return "glucose measurements"
    if base == "food.csv": return "food events"
    if base == "insulin.csv": return "insulin events"
    if base == "annotations.csv": return "annotations"
    return "CSV role unknown from filename"


def _cohort(name: str) -> str:
    n=name.casefold()
    return "diabetes_subset" if "diabetes_subset" in n else "healthy_subset" if "healthy_subset" in n else "unknown"


def _ids(name: str) -> tuple[str | None, str | None]:
    parts=PurePosixPath(name).parts
    subject=next((p for p in parts if re.fullmatch(r"\d{3}(?:_[A-Za-z]+)?",p)),None)
    session=next((p for p in parts if re.fullmatch(r"\d{4}_\d{2}_\d{2}-\d{2}_\d{2}_\d{2}",p)),None)
    return subject,session


def _session_reference_date(name: str) -> str | None:
    _,session=_ids(name)
    if not session: return None
    try: return datetime.strptime(session[:10],"%Y_%m_%d").date().isoformat()
    except ValueError: return None


def _write_json(path: Path, data: Any, raw_root: Path) -> None:
    _atomic(path,json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+"\n",raw_root)


def _heartbeat(path: Path, raw_root: Path, payload: dict[str, Any]) -> None:
    _write_json(path,payload,raw_root)


def _inventory(archives: list[Path], opened: dict[Path, zipfile.ZipFile]) -> list[dict[str, Any]]:
    result=[]
    for path in archives:
        members=sorted((m for m in opened[path].infolist() if not m.is_dir()),key=lambda m:m.filename)
        types=collections.Counter(PurePosixPath(m.filename).suffix.lower() or "[no extension]" for m in members)
        result.append({"archive":path.name,"role_from_archive_and_folder_names":path.stem.replace("_"," "),
                "member_count":_tag(len(members),"exact"),"uncompressed_bytes":_tag(sum(m.file_size for m in members),"exact"),
                "member_types":{k:_tag(v,"exact") for k,v in sorted(types.items())},
                "members":[{"path":m.filename,"size":_tag(m.file_size,"exact"),"compressed_size":_tag(m.compress_size,"exact"),
                            "type":PurePosixPath(m.filename).suffix.lower() or "[no extension]"} for m in members]})
    return result


def _projection(pilot_members: list[str], measured_bytes: int, elapsed: float,
                total_bytes: int, csv_count: int, config: dict[str, Any]) -> dict[str, Any]:
    rate=measured_bytes/max(elapsed,1e-9)/1_000_000
    projected=total_bytes*max(elapsed,1e-9)/max(measured_bytes,1)
    return {"pilot_members":pilot_members,"pilot_uncompressed_bytes":_tag(measured_bytes,"exact"),
            "pilot_elapsed_seconds":_tag(elapsed,"exact"),"measured_mb_s":_tag(rate,"exact"),
            "csv_member_count":_tag(csv_count,"exact"),"projected_seconds":_tag(projected,"exact"),
            "limit_seconds":_tag(int(config.get("max_projected_seconds",MAX_RUNTIME_SECONDS)),"exact"),
            "decision":"stop" if projected>int(config.get("max_projected_seconds",MAX_RUNTIME_SECONDS)) else "proceed",
            "method":"current-run pilot through the complete member scanner; pilot results are retained for the accepted audit"}


def _report_markdown(data: dict[str, Any]) -> str:
    p=data["runtime_projection"]
    lines=["# D1NAMO A2e audit","",f"Status: **{data['status']}**","",
        "All report numbers carry one depth tag (`exact`, `header-derived`, `sampled(...)`, or `unknown`). ZIPs were indexed without extraction. JPEGs and non-signal files were listed and counted only.","",
        "## Runtime gate","",f"Pilot throughput: {{value: {p['measured_mb_s']['value']:.3f}, depth: exact}} MB/s; projected: {{value: {p['projected_seconds']['value']:.2f}, depth: exact}} seconds; limit: {{value: {p['limit_seconds']['value']}, depth: exact}} seconds.","",
        "## Archive inventory","","| Archive | Role evidence in archive/folder names | Members | Uncompressed bytes | Types |","|---|---|---:|---:|---|"]
    for a in data["archive_inventory"]:
        type_text=", ".join(f"{key}: {{value: {item['value']}, depth: exact}}" for key,item in a["member_types"].items())
        lines.append(f"| {a['archive']} | {a['role_from_archive_and_folder_names']} | {{value: {a['member_count']['value']}, depth: exact}} | {{value: {a['uncompressed_bytes']['value']}, depth: exact}} | {type_text} |")
    lines += ["","Pictures, food, glucose, and insulin roles are indicated by archive/member names. Local documentation member names are inventoried, but document contents were not decoded under R4; statements requiring their contents remain unknown.","",
        "## Dataset measurements","",f"Participants: {{value: {data.get('participants',{}).get('count',{'value':'unknown'})['value']}, depth: exact}} across the two archive-name subsets. Session counts are exact from timestamped folder paths. Detailed identifiers, per-file rows, columns, sampled rates/ranges, glucose types, timestamps, and image counts are in the JSON.","",
        "### Sleep labels","",json.dumps(data.get("sleep_labels",{"status":"unknown"}),sort_keys=True),"",
        "### Open issues",""]
    lines += [f"- {x}" for x in data.get("open_issues",[])]
    return "\n".join(lines)+"\n"


def run_a2e(*, repository_root: Path | None = None, seed: int | None = None) -> dict[str, Any]:
    root=(repository_root or Path(__file__).resolve().parents[3]).resolve()
    paths=load_paths(root/"configs/paths.yaml"); raw_root=paths["raw_root"]; out=paths["reports_root"] / "audit"
    cfg=yaml.safe_load((root/"configs/audit.yaml").read_text(encoding="utf-8"))
    phase=cfg.get("a2e",{})
    a2a.CHUNK_SIZE=int(phase.get("chunk_size_bytes",1_048_576))
    actual_seed=int(phase.get("sample_seed",cfg.get("seed",0)) if seed is None else seed)
    max_time=int(phase.get("max_projected_seconds",1200))
    archives=sorted((raw_root/LOCAL_PATH).glob("*.zip"),key=lambda p:p.name)
    manifest=json.loads((paths["manifests_root"] / "raw_manifest.json").read_text())
    entries=sorted((x for x in manifest["files"] if x["path"].startswith(LOCAL_PATH+"/")),key=lambda x:x["path"])
    digest=_dataset_hash(entries)
    marker=out/"D1NAMO.done.json"; report_path=out/"D1NAMO.json"
    try:
        done=json.loads(marker.read_text()); prior=json.loads(report_path.read_text())
        if done=={"dataset_manifest_hash":digest,"audit_code_version":CODE_VERSION}:
            return {"status":"skipped_valid_done_marker","dataset_id":DATASET_ID,"report":prior}
    except (OSError,json.JSONDecodeError): pass

    opened={}; failures=[]
    for path in archives:
        try: opened[path]=zipfile.ZipFile(path,"r")
        except Exception: failures.append({"archive":path.name,"status":"failed","traceback":traceback.format_exc()})
    active_archives=sorted(opened,key=lambda p:p.name)
    inventory=_inventory(active_archives,opened)
    total_csv_bytes=sum(m["size"]["value"] for archive in inventory for m in archive["members"] if m["type"]==".csv")
    total_csv_count=sum(m["type"]==".csv" for archive in inventory for m in archive["members"])
    all_csv=[(path,member) for path in active_archives for member in sorted((m for m in opened[path].infolist() if not m.is_dir() and m.filename.casefold().endswith(".csv")),key=lambda m:m.filename)]
    preferred=[]
    for wanted in sorted(PILOT_PREFERENCES):
        preferred.extend((path,m) for path,m in all_csv if m.filename==wanted)
    pilot_pairs=[]
    for pair in preferred:
        if pair not in pilot_pairs: pilot_pairs.append(pair)
    if len(pilot_pairs)<3:
        for pair in all_csv:
            if pair not in pilot_pairs: pilot_pairs.append(pair)
            if len(pilot_pairs)>=3: break
    pilot_pairs=pilot_pairs[:6]
    start=time.monotonic(); pilot_results={}; pilot_bytes=0; pilot_elapsed=0.0; member_open_counts=collections.Counter()
    for archive_path,member in pilot_pairs:
        sample=[]; t0=time.monotonic(); member_open_counts[f"{archive_path.name}:{member.filename}"]+=1
        pilot_results[(archive_path,member.filename)]=a2a._chunked_member_scan(
            opened[archive_path],member,dataset_id=DATASET_ID,seed=actual_seed,delimiter=",",has_header=True,
            runtime_capture=sample,small_quoted_csv_max_bytes=int(phase.get("small_quoted_csv_max_bytes",16*1024*1024)),
            timestamp_reference_date=_session_reference_date(member.filename))
        pilot_elapsed+=time.monotonic()-t0; pilot_bytes+=pilot_results[(archive_path,member.filename)]["uncompressed_bytes"]["value"]
    projection=_projection([f"{p.name}:{m.filename}" for p,m in pilot_pairs],pilot_bytes,pilot_elapsed,total_csv_bytes,total_csv_count,phase)
    if projection["projected_seconds"]["value"]>max_time:
        result={"dataset_id":DATASET_ID,"status":"runtime_projection_exceeded","runtime_projection":projection,
                "archive_inventory":inventory,"open_issues":["Stopped before member audit because projected runtime exceeded configured limit."]}
        _write_json(report_path,result,raw_root); _atomic(out/"D1NAMO.md",_report_markdown(result),raw_root)
        for archive in opened.values(): archive.close()
        return result
    pilot_waveforms=[result for (path,name),result in pilot_results.items() if _role(name) in {"ECG waveform","accelerometer waveform","respiration waveform"}]
    unresolved=[{"member":result["file"],"timestamp_summary":result.get("sampled_timestamp_summary"),
                 "timestamp_tokens":result.get("sampled_timestamp_tokens",[])} for result in pilot_waveforms
                if result.get("sampled_timestamp_summary",{}).get("rate_hz",{}).get("value") is None]
    if unresolved:
        result={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"status":"timestamp_pilot_incomplete",
                "runtime_projection":projection,"archive_inventory":inventory,"pilot_timestamp_diagnostics":unresolved,
                "member_open_counts":{f"{p.name}:{n}":_tag(1,"exact") for p,n in pilot_results},
                "open_issues":["Stopped after the current-run pilot because a waveform sample could not establish a timestamp rate; no full dataset pass or done-marker was emitted."]}
        _write_json(report_path,result,raw_root); _atomic(out/"D1NAMO.md",_report_markdown(result),raw_root)
        for archive in opened.values(): archive.close()
        return result

    # Explicitly retain the pilot reads as partial results; no pilot member is reopened.
    members_out=[]; progress_total=total_csv_count; progress_done=0; progress_bytes=0; last_log=start
    partial_bytes=0
    participant_sessions:dict[str,set[str]]=collections.defaultdict(set); participants:dict[str,set[str]]=collections.defaultdict(set)
    image_counts=collections.Counter(); files_by_participant=collections.Counter()
    for archive_path in archives:
        LOG.info("A2e archive start: %s",archive_path.name)
        if archive_path not in opened:
            LOG.error("A2e archive open failed: %s",archive_path.name)
            continue
        try:
                archive=opened[archive_path]
                zinfos=sorted((m for m in archive.infolist() if not m.is_dir()),key=lambda m:m.filename)
                eligible=[m for m in zinfos if m.filename.casefold().endswith(".csv")]
                for member in zinfos:
                    subject,session=_ids(member.filename); cohort=_cohort(archive_path.name)
                    if subject:
                        participants[cohort].add(subject); files_by_participant[f"{cohort}:{subject}"]+=1
                        if session: participant_sessions[f"{cohort}:{subject}"].add(session)
                    if PurePosixPath(member.filename).suffix.lower() in {".jpg",".jpeg",".png",".bmp",".gif"}:
                        image_counts[f"{cohort}:{subject or 'unknown'}"]+=1
                    if not member.filename.casefold().endswith(".csv"): continue
                    try:
                        cache_key=(archive_path,member.filename)
                        if cache_key in pilot_results:
                            result=pilot_results[cache_key]
                        else:
                            sample=[]
                        def on_bytes(amount: int) -> None:
                            nonlocal partial_bytes,last_log
                            partial_bytes+=amount
                            now=time.monotonic()
                            if now-last_log>=30:
                                elapsed=max(now-start,1e-9); rate=(progress_bytes+partial_bytes)/elapsed/1e6
                                eta=max(0,(total_csv_bytes-progress_bytes-partial_bytes)/max(rate*1e6,1))
                                _heartbeat(out/"A2e.heartbeat.json",raw_root,{"files_done":progress_done,"files_total":total_csv_count,
                                    "mb_per_second":rate,"elapsed_seconds":elapsed,"eta_seconds":eta})
                                LOG.info("A2e progress files=%d/%d MB/s=%.3f elapsed=%.1f ETA=%.1f",progress_done,total_csv_count,rate,elapsed,eta)
                                last_log=now
                        if cache_key not in pilot_results:
                            member_open_counts[f"{archive_path.name}:{member.filename}"]+=1
                            result=a2a._chunked_member_scan(archive,member,dataset_id=DATASET_ID,seed=actual_seed,
                                delimiter=",",has_header=True,progress=on_bytes,
                                runtime_capture=sample,small_quoted_csv_max_bytes=int(phase.get("small_quoted_csv_max_bytes",16*1024*1024)),
                                timestamp_reference_date=_session_reference_date(member.filename))
                        subject,session=_ids(member.filename); cohort=_cohort(archive_path.name)
                        record={"archive":archive_path.name,"member":member.filename,"cohort":cohort,
                            "participant":f"{cohort}:{subject}" if subject else None,"session":session,
                            "role_from_filename":_role(member.filename),"file_size_uncompressed":_tag(member.file_size,"exact"),**result}
                        members_out.append(record)
                    except Exception:
                        failures.append({"archive":archive_path.name,"member":member.filename,"status":"failed","traceback":traceback.format_exc()})
                    progress_done+=1; progress_bytes+=member.file_size; partial_bytes=0
                    LOG.info("A2e member done %d/%d: %s",progress_done,total_csv_count,member.filename)
                    now=time.monotonic()
                    elapsed=max(now-start,1e-9); rate=progress_bytes/elapsed/1e6
                    eta=max(0,(total_csv_bytes-progress_bytes)/max(rate*1e6,1))
                    payload={"files_done":progress_done,"files_total":total_csv_count,
                             "mb_per_second":rate,"elapsed_seconds":elapsed,"eta_seconds":eta}
                    _heartbeat(out/"A2e.heartbeat.json",raw_root,payload)
                    if now-last_log>=30:
                        LOG.info("A2e progress files=%d/%d MB/s=%.3f elapsed=%.1f ETA=%.1f",progress_done,payload['files_total'],rate,elapsed,eta); last_log=now
        except Exception:
            failures.append({"archive":archive_path.name,"status":"failed","traceback":traceback.format_exc()})
        LOG.info("A2e archive complete: %s",archive_path.name)
    for archive in opened.values(): archive.close()

    # Group measured records by modality and participant without inferring unsampled values.
    modality=collections.defaultdict(list); by_subject=collections.defaultdict(list); glucose_types=collections.Counter()
    for rec in members_out:
        modality[rec["role_from_filename"]].append(rec)
        if rec.get("participant"): by_subject[rec["participant"]].append(rec)
        if rec["role_from_filename"]=="glucose measurements":
            for header,values in rec.get("sampled_categorical_values",{}).items():
                if header.casefold()=="type":
                    for token,count in values.items(): glucose_types[token]+=count["value"]
    # Preserve one-pass evidence, exact physical rows where unquoted and sampled timestamps/rates.
    stream_summaries={}
    for name,records in sorted(modality.items()):
        columns=sorted({column for r in records for column in r.get("sampled_headers",[])})
        rates=sorted({r.get("sampled_timestamp_summary",{}).get("rate_hz",{}).get("value") for r in records
                      if r.get("sampled_timestamp_summary",{}).get("rate_hz",{}).get("value") is not None})
        hours=sum(data_bearing_hours(r["row_count"]["value"],r["sampled_timestamp_summary"]["rate_hz"]["value"])
                  for r in records if r["row_count"]["value"] is not None and
                  r.get("sampled_timestamp_summary",{}).get("rate_hz",{}).get("value"))
        sampled_num=sum(len(r.get("sampled_chunks",{}).get("value",[])) for r in records)
        sampled_den=sum(max(1,(r.get("file_size_uncompressed",{}).get("value",0)+a2a.CHUNK_SIZE-1)//a2a.CHUNK_SIZE) for r in records)
        rate_depth=f"sampled({sampled_num}/{sampled_den})" if sampled_den else "unknown"
        stream_summaries[name]={"file_count":_tag(len(records),"exact"),
            "exact_row_count_sum":_tag(sum(r['row_count']['value'] for r in records if r['row_count']['depth']=='exact'),"exact"),
            "sampled_or_physical_only_files":_tag(sum(r['row_count']['depth']!='exact' for r in records),"exact"),
            "columns_sampled":columns,"units":"unknown unless documented in inspected dataset files; documents not decoded per R4",
            "sampled_regression_fit_rates_hz":[_tag(rate,rate_depth) for rate in rates],
            "total_recording_hours_from_rows_and_sampled_rate":_tag(hours,rate_depth),
            "classification":"raw waveform" if name in {"ECG waveform","accelerometer waveform","respiration waveform"} else "derived summary/event series",
            "files":records}
    participants_ids=sorted(f"{cohort}:{sid}" for cohort,ids in participants.items() for sid in ids)
    session_counts={k:_tag(len(v),"exact") for k,v in sorted(participant_sessions.items())}
    glucose_records=[r for r in members_out if r["role_from_filename"]=="glucose measurements"]
    glucose_num=sum(len(r.get("sampled_chunks",{}).get("value",[])) for r in glucose_records)
    glucose_den=sum(max(1,(r.get("file_size_uncompressed",{}).get("value",0)+a2a.CHUNK_SIZE-1)//a2a.CHUNK_SIZE) for r in glucose_records)
    glucose_depth=f"sampled({glucose_num}/{glucose_den})" if glucose_den else "unknown"
    glucose_quality={"per_participant_file":{
        r.get("participant") or r["member"]:r.get("sampled_glucose_metrics",{"status":"unknown"})
        for r in glucose_records},
        "duplicate_timestamp_count_total":{"value":sum(r.get("sampled_glucose_metrics",{}).get("duplicate_timestamp_count",{}).get("value",0) or 0 for r in glucose_records),"depth":glucose_depth},
        "sampled_gap_count_total":{"value":sum(r.get("sampled_glucose_metrics",{}).get("sampled_gap_count",{}).get("value",0) or 0 for r in glucose_records),"depth":glucose_depth},
        "non_numeric_glucose_token_count_total":{"value":sum(r.get("sampled_glucose_metrics",{}).get("non_numeric_glucose_token_count",{}).get("value",0) or 0 for r in glucose_records),"depth":glucose_depth},
        "cadence_by_measurement_type":"Per-participant-file sampled cadence_seconds_by_type are recorded above."}
    report={"dataset_id":DATASET_ID,"audit_code_version":CODE_VERSION,"dataset_manifest_hash":digest,
        "status":"failed" if failures else "complete","seed":_tag(actual_seed,"exact"),"worker_count":_tag(int(phase.get("workers",1)),"exact"),
        "timing_seconds":_tag(time.monotonic()-start,"exact"),"runtime_projection":projection,
        "archive_inventory":inventory,"participants":{"count":_tag(len(participants_ids),"exact"),"identifiers":participants_ids,
            "subset_counts":{k:_tag(len(v),"exact") for k,v in sorted(participants.items())}},
        "sessions_per_participant":session_counts,"per_participant_file_counts":{k:_tag(v,"exact") for k,v in sorted(files_by_participant.items())},
        "image_counts_per_participant":{k:_tag(v,"exact") for k,v in sorted(image_counts.items())},
        "streams_by_type":stream_summaries,"glucose_sampled_type_counts":{k:_tag(v,glucose_depth) for k,v in sorted(glucose_types.items())},
        "glucose_quality_summary":glucose_quality,
        "wearable_device_and_placement":{"status":"unknown; local documentation contents not decoded per R4","evidence_file_names":[m["path"] for a in inventory for m in a["members"] if PurePosixPath(m["path"]).name.casefold() in {"readme.txt","info.txt","readme.md"}]},
        "population_statement":{"value":"unknown; dataset documentation contents were not decoded under R4","evidence_file_names":[m["path"] for a in inventory for m in a["members"] if PurePosixPath(m["path"]).name.casefold() in {"readme.txt","info.txt","readme.md"}],"depth":"unknown"},
        "sleep_labels":{"status":"not established by the sampled CSV headers; documentation contents were not decoded under R4","depth":"unknown"},
        "non_signal_files":"Inventoried and counted from central directory; no images or documents decoded.",
        "time_conventions":"Timezone unspecified unless documented; sampled timestamp parse formats and separate Date+Time combination are recorded per CSV. No timestamps were converted or aligned.",
        "pilot_members_reused":projection["pilot_members"],"member_open_counts":{k:_tag(v,"exact") for k,v in sorted(member_open_counts.items())},
        "member_failures":failures,
        "open_issues":["D1NAMO sensor/sample channel units and placement were not established from sampled headers; local documentation members were inventoried but not decoded per R4.",
            "Quoted CSVs above the configured small-file limit have physical-line counts; logical record counts are sampled."]}
    report_path=out/"D1NAMO.json"; md_path=out/"D1NAMO.md"
    _write_json(report_path,report,raw_root); _atomic(md_path,_report_markdown(report),raw_root)
    # CSV overlap uses sampled interval endpoints and row/rate-derived whole-file duration.
    overlap=[]
    for pid,records in sorted(by_subject.items()):
        glucose=[r for r in records if r['role_from_filename']=='glucose measurements']
        for stream,files in sorted((k,[r for r in records if r['role_from_filename']==k]) for k in modality if k in {'ECG waveform','accelerometer waveform','respiration waveform'}):
            for g in glucose:
                gt=g.get('sampled_timestamp_summary',{}); ts=[]
                def parse_endpoint(obj):
                    val=obj.get('start') if obj else None
                    return val
                gs=gt.get('start'); ge=gt.get('end')
                for rec in files:
                    st=rec.get('sampled_timestamp_summary',{}); ts.append((st.get('start'),st.get('end'),rec))
                valid=[(s,e,r) for s,e,r in ts if isinstance(s,str) and isinstance(e,str) and gs and ge and isinstance(gs,str) and isinstance(ge,str)]
                overlap_hours=None
                if valid:
                    try:
                        g0=datetime.fromisoformat(gs); g1=datetime.fromisoformat(ge)
                        s0=min(datetime.fromisoformat(s) for s,_,_ in valid); s1=max(datetime.fromisoformat(e) for _,e,_ in valid)
                        overlap_hours=max(0,(min(g1,s1)-max(g0,s0)).total_seconds()/3600)
                    except ValueError: pass
                rates=[r.get('sampled_timestamp_summary',{}).get('rate_hz',{}).get('value') for _,_,r in valid]
                count=sum(r.get('row_count',{}).get('value',0) for _,_,r in valid)
                bearing=(count/rates[0]/3600 if rates and rates[0] else None)
                fraction_num=sum(len(r.get("sampled_chunks",{}).get("value",[])) for _,_,r in valid)
                fraction_den=sum(max(1,(r.get("file_size_uncompressed",{}).get("value",0)+a2a.CHUNK_SIZE-1)//a2a.CHUNK_SIZE) for _,_,r in valid)
                fraction_depth=f"sampled({fraction_num}/{fraction_den})" if fraction_den else "unknown"
                overlap.append({"participant":pid,"glucose_file":g['member'],"waveform_type":stream,
                    "interval_overlap_hours":_tag(overlap_hours,fraction_depth),
                    "data_bearing_hours":_tag(bearing,fraction_depth),
                    "waveform_rows":_tag(count,"exact" if all(r['row_count']['depth']=='exact' for _,_,r in valid) else fraction_depth),
                    "rate_hz":_tag(rates[0] if rates else None,fraction_depth),"interval_overlap_label":"upper bound; ignores internal gaps; naive local clock","depth":fraction_depth})
    aggregate_overlap=[]
    for stream in sorted({r["waveform_type"] for r in overlap}):
        for scope,subset in [("subset","diabetes_subset"),("subset","healthy_subset"),("total","all_participants")]:
            selected=[r for r in overlap if r["waveform_type"]==stream and
                      (scope=="total" or r["participant"].startswith(subset+":"))]
            if not selected: continue
            rate_parts=[]
            participant_ids={r["participant"] for r in selected}
            for rec in modality[stream]:
                if rec.get("participant") in participant_ids:
                    rate_parts.append((len(rec.get("sampled_chunks",{}).get("value",[])),
                        max(1,(rec.get("file_size_uncompressed",{}).get("value",0)+a2a.CHUNK_SIZE-1)//a2a.CHUNK_SIZE)))
            depth=f"sampled({sum(n for n,d in rate_parts)}/{sum(d for n,d in rate_parts)})" if rate_parts else "unknown"
            aggregate_overlap.append({"scope":scope,"participant":"SUBSET" if scope=="subset" else "TOTAL","subset":subset,
                "glucose_file":"","waveform_type":stream,
                "interval_overlap_hours":_tag(sum(r["interval_overlap_hours"]["value"] for r in selected if r["interval_overlap_hours"]["value"] is not None),depth),
                "interval_overlap_label":"upper bound; ignores internal gaps; naive local clock",
                "data_bearing_hours":_tag(sum(r["data_bearing_hours"]["value"] for r in selected if r["data_bearing_hours"]["value"] is not None),depth),
                "waveform_rows":_tag(sum(r["waveform_rows"]["value"] for r in selected),"exact" if all(r["waveform_rows"]["depth"]=="exact" for r in selected) else depth),
                "rate_hz":_tag(None,"unknown"),"depth":depth})
    overlap_path=out/"D1NAMO_glucose_waveform_overlap.csv"
    import io
    report["glucose_waveform_overlap"]={"participant_rows":overlap,"subset_and_total_rows":aggregate_overlap,
        "definitions":{"interval_overlap":"upper bound; ignores internal gaps; naive local clock",
            "data_bearing_hours":"exact rows / sampled verified rate; whole-stream hours and does not localize rows inside the glucose interval"}}
    expected_glucose={r.get("participant") for r in glucose_records if r.get("participant")}
    required_streams={"ECG waveform","accelerometer waveform","respiration waveform"}
    waveform_files=[r for name,rows in modality.items() if name in required_streams for r in rows]
    wave_rates_ok=all(r.get("sampled_timestamp_summary",{}).get("rate_hz",{}).get("value") is not None for r in waveform_files)
    glucose_metrics_ok=all(r.get("sampled_glucose_metrics") and
        all(r["sampled_glucose_metrics"][k]["depth"]!="unknown" for k in ("duplicate_timestamp_count","sampled_gap_count","non_numeric_glucose_token_count"))
        for r in glucose_records)
    overlap_ok=len(overlap)==len(expected_glucose)*len(required_streams) and all(r["interval_overlap_hours"]["value"] is not None and r["data_bearing_hours"]["value"] is not None for r in overlap)
    opens_ok=len(member_open_counts)==total_csv_count and all(v==1 for v in member_open_counts.values())
    report["measurement_gate"]={"waveform_rates_established":_tag(wave_rates_ok,"exact"),
        "glucose_sample_quality_established":_tag(glucose_metrics_ok,"exact"),"overlap_and_data_bearing_complete":_tag(overlap_ok,"exact"),
        "one_open_per_csv_member":_tag(opens_ok,"exact")}
    report["status"]="complete" if not failures and wave_rates_ok and glucose_metrics_ok and overlap_ok and opens_ok else "failed_incomplete_measurements"
    if report["status"]!="complete": report["open_issues"].append("At least one required measurement or single-open condition did not pass; no done-marker emitted.")
    _write_json(report_path,report,raw_root); _atomic(md_path,_report_markdown(report),raw_root)
    buffer=io.StringIO(newline=""); fields=["scope","participant","subset","glucose_file","waveform_type","interval_overlap_hours","interval_overlap_label","data-bearing hours: exact rows / verified rate","waveform_rows","rate_hz","depth"]
    writer=csv.DictWriter(buffer,fieldnames=fields,lineterminator="\n"); writer.writeheader()
    for row in overlap+aggregate_overlap:
        row={**row,"scope":row.get("scope","participant"),"subset":row.get("subset",row["participant"].split(":",1)[0]),
             "data-bearing hours: exact rows / verified rate":row["data_bearing_hours"]}
        writer.writerow({k:(json.dumps(row[k],sort_keys=True,separators=(",",":")) if isinstance(row[k],dict) else row[k]) for k in fields})
    _atomic(overlap_path,buffer.getvalue(),raw_root)
    workers=int(phase.get("workers",1)); timing={"workers":workers,"dataset_elapsed_seconds":report["timing_seconds"],"projection":projection}
    _atomic(out/"timing_A2e.md",f"# A2e timing report\n\nWorker count: {{value: {workers}, depth: exact}}.\n\nProjection measured throughput: {projection['measured_mb_s']} MB/s; projected runtime: {projection['projected_seconds']} seconds.\n\nObserved audit elapsed: {report['timing_seconds']} seconds. Archive order was sorted and sequential.\n",raw_root)
    # Faults are persisted; a done marker is emitted only for a complete dataset.
    for path in (report_path,md_path,overlap_path,out/"timing_A2e.md"):
        stamp_artifact(path,{"raw_manifest":paths["manifests_root"] / "raw_manifest.json"},cfg,actual_seed)
    if report["status"]=="complete":
        _write_json(marker,{"dataset_manifest_hash":digest,"audit_code_version":CODE_VERSION},raw_root)
    return report


def main() -> None:
    parser=argparse.ArgumentParser(); parser.add_argument("--seed",type=int); args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    result=run_a2e(seed=args.seed); print(json.dumps({"status":result.get("status"),"dataset_id":DATASET_ID},sort_keys=True))


if __name__=="__main__": main()
