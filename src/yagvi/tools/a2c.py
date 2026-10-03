"""Bounded, sequential A2c audit for PPG-DaLiA and WESAD."""
from __future__ import annotations

import argparse
import json
import math
import pickle
import re
import time
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import yaml
from scipy.io import loadmat, whosmat

from yagvi.paths import load_paths
from yagvi.provenance import stamp_artifact
from yagvi.registry import load_registry
from yagvi.tools import a2a

CODE_VERSION = "a2c-pickle-mat-framework-9"
DATASETS = ("ppg_dalia", "wesad")
STEMS = {"ppg_dalia": "PPG-DaLiA", "wesad": "WESAD"}


def _tag(value: Any, depth: str) -> dict[str, Any]:
    return a2a.tagged(value, depth)


def _manifest_entries(manifest: Mapping[str, Any], local: str) -> list[dict[str, Any]]:
    prefix = local.rstrip("/") + "/"
    return sorted((dict(x) for x in manifest.get("files", []) if x["path"].startswith(prefix)), key=lambda x: x["path"])


def _inventory(entries: list[dict[str, Any]]) -> dict[str, Any]:
    suffixes = Counter(Path(row["path"]).suffix.lower() or "<none>" for row in entries)
    return {"files": _tag(len(entries), "exact"), "bytes": _tag(sum(x["size"] for x in entries), "exact"),
            "formats": {k: _tag(suffixes[k], "exact") for k in sorted(suffixes)},
            "files_by_path": [{"path": x["path"], "size_bytes": _tag(x["size"], "exact"), "sha256": x["sha256"]} for x in entries]}


def _stats(arr: Any, seed: int, key: str, dataset_id: str = "a2c") -> dict[str, Any]:
    x = np.asarray(arr)
    if x.size == 0:
        return {"shape": [_tag(int(d), "exact") for d in x.shape], "dtype": str(x.dtype), "sampled_fraction": _tag(0.0, "sampled(0/1)"),
                "nan_fraction": _tag(None, "unknown"), "minimum": _tag(None, "unknown"), "maximum": _tag(None, "unknown"), "gap_info": "unknown"}
    flat = x.reshape(-1)
    n = min(flat.size, 4096)
    # One deterministic contiguous chunk supports missingness, range and repeated-value checks.
    rng = np.random.default_rng(a2a._derived_seed(dataset_id, key, seed))
    start=int(rng.integers(0,flat.size-n+1)) if n<flat.size else 0
    sample = flat[start:start+n]
    try:
        values = sample.astype(np.float64, copy=False)
        finite = np.isfinite(values)
        lo = float(np.min(values[finite])) if finite.any() else None
        hi = float(np.max(values[finite])) if finite.any() else None
        nan = float(1 - finite.mean())
        repeated = float(np.mean(values[1:] == values[:-1])) if n > 1 else None
    except (TypeError, ValueError):
        lo = hi = nan = None
        repeated = None
    return {"shape": [_tag(int(d), "exact") for d in x.shape], "array_size": _tag(int(flat.size), "exact"), "dtype": str(x.dtype), "sample_size": _tag(n, f"sampled({n}/{flat.size})"),
            "sampled_fraction": _tag(n / flat.size, f"sampled({n}/{flat.size})"),
            "nan_fraction": _tag(nan, f"sampled({n}/{flat.size})"), "minimum": _tag(lo, f"sampled({n}/{flat.size})"),
            "maximum": _tag(hi, f"sampled({n}/{flat.size})"),
            "sampled_adjacent_equal_fraction": _tag(repeated, f"sampled({n}/{flat.size})")}


def _mat_subject(sub: Any, path: str, seed: int) -> dict[str, Any]:
    fields = getattr(sub, "_fieldnames", []) or []
    channels = {}
    for name in fields:
        item = getattr(sub, name)
        item_fields = getattr(item, "_fieldnames", []) or []
        if "v" in item_fields:
            arr = getattr(item, "v")
            fs = getattr(item, "fs", None)
            channels[name] = {"native_rate_hz": _tag(float(fs) if fs is not None else None,
                                                        "header-derived" if fs is not None else "unknown"),
                "samples": _tag(int(np.asarray(arr).size), "exact"),
                              "duration_seconds": _tag(float(np.asarray(arr).size / fs) if fs else None,
                                                        "header-derived" if fs else "unknown"),
                              "units": "not specified in inspected MAT fields",
                              "sampled": _stats(arr, seed, f"{path}:{name}", "ppg_dalia")}
    fix = getattr(sub, "fix", None)
    subject = getattr(fix, "subj_name", None) if fix is not None else None
    activity = getattr(fix, "activity", None) if fix is not None else None
    demographics = {}
    if fix is not None:
        for key in ("age", "weight", "height", "gender", "skin_type", "exercise_freq"):
            value = getattr(fix, key, None)
            if value is not None:
                clean = str(value) if isinstance(value, (str, bytes)) else value.item() if hasattr(value, "item") else value
                unit_obj = getattr(fix, "units", None)
                unit = getattr(unit_obj, key, None) if unit_obj is not None else None
                demographics[key] = {"value": clean, "unit": str(unit) if unit is not None else "not specified",
                                     "depth": "exact" if isinstance(clean, (int, float)) else "header-derived"}
    reference = {}
    ref = getattr(sub, "ref", None)
    hr = getattr(getattr(getattr(ref, "param", None), "hr", None), "v", None) if ref is not None else None
    if hr is not None:
        hr_struct = ref.param.hr
        rate = getattr(hr_struct, "fs", None)
        units = getattr(getattr(ref, "param", None), "units", None)
        hr_unit = getattr(units, "hr", None) if units is not None else None
        reference["HR"] = {"native_rate_hz": _tag(float(rate) if rate is not None else None, "header-derived" if rate is not None else "unknown"),
                           "duration_seconds": _tag(float(np.asarray(hr).size / rate) if rate else None, "header-derived" if rate else "unknown"),
                           "units": str(hr_unit) if hr_unit is not None else "unknown", "sampled": _stats(hr, seed, f"{path}:ref.hr", "ppg_dalia")}
    return {"subject": str(subject) if subject is not None else None, "activity": str(activity) if activity is not None else None,
            "channels": channels, "reference_labels": reference, "demographics": demographics}


def _audit_ppg(root: Path, manifest: Mapping[str, Any], local: str, seed: int) -> dict[str, Any]:
    entries = _manifest_entries(manifest, local)
    base = {"dataset_id": "ppg_dalia", "display_name": "PPG-DaLiA", "local_path": local,
            "status": "complete", "file_inventory": _inventory(entries)}
    recordings = []
    sub_ids: set[str] = set()
    try:
        mats=[row for row in entries if Path(row["path"]).suffix.lower()==".mat"]
        progress=a2a.Progress(len(mats),sum(row["size"] for row in mats),root/"reports/audit/A2c.heartbeat.json",root/"data/raw")
        ppg_projection={"projected_seconds":_tag(None,"unknown"),"method":"not measured"}
        first_path=root/"data/raw"/mats[0]["path"] if mats else None
        first_loaded=None
        if first_path:
            probe_start=time.monotonic(); first_loaded=loadmat(first_path,variable_names=["data"],struct_as_record=False,squeeze_me=True)
            probe_elapsed=max(time.monotonic()-probe_start,1e-9)
            projected=sum(x["size"] for x in mats)*probe_elapsed/max(mats[0]["size"],1)
            ppg_projection={"sample_file":first_path.name,"sample_bytes":_tag(mats[0]["size"],"exact"),"sample_elapsed_seconds":_tag(probe_elapsed,"exact"),
                            "measured_mb_s":_tag(mats[0]["size"]/probe_elapsed/1e6,"exact"),"total_bytes":_tag(sum(x["size"] for x in mats),"exact"),
                            "projected_seconds":_tag(projected,"exact"),"limit_seconds":_tag(a2a.MAX_RUNTIME_SECONDS,"exact"),
                            "method":"first MAT loaded once for throughput and reused as first audit result"}
            if projected>a2a.MAX_RUNTIME_SECONDS:
                return {**base,"status":"stopped_runtime_projection","runtime_projection":ppg_projection,"open_issues":["Stopped before MAT audit because projected runtime exceeds 20 minutes."]}
        for row in entries:
            path = root / "data/raw" / row["path"]
            if path.suffix.lower() != ".mat":
                continue
            variables = whosmat(path)
            if "data" not in {v[0] for v in variables}:
                recordings.append({"file": path.name, "status": "no data variable", "variables": variables})
                continue
            loaded = first_loaded if path==first_path else loadmat(path, variable_names=["data"], struct_as_record=False, squeeze_me=True)
            people = np.atleast_1d(loaded["data"])
            subs = [_mat_subject(sub, path.name, seed) for sub in people]
            del loaded, people
            for sub in subs:
                if sub["subject"]: sub_ids.add(sub["subject"])
            recordings.append({"file": path.name, "subject_count": _tag(len(subs), "exact"), "subjects": subs})
            progress.add_bytes(row["size"]); progress.file_done()
            if path==first_path: first_loaded=None
        sessions = {s: sorted({r["file"] for r in recordings if any(x.get("subject") == s for x in r.get("subjects", []))}) for s in sorted(sub_ids)}
        # Channel inventory and rate summaries are derived from stored fs fields.
        rate_sets: dict[str, set[float]] = {}
        for rec in recordings:
            for sub in rec.get("subjects", []):
                for chan, facts in sub["channels"].items():
                    rate = facts["native_rate_hz"]["value"]
                    if rate is not None: rate_sets.setdefault(chan, set()).add(rate)
                for chan, facts in sub["reference_labels"].items():
                    rate = facts["native_rate_hz"]["value"]
                    if rate is not None: rate_sets.setdefault(f"reference.{chan}", set()).add(rate)
        hours={}
        for rec in recordings:
            for sub in rec.get("subjects",[]):
                for chan,facts in sub["channels"].items():
                    rate=facts["native_rate_hz"]["value"]; seconds=facts["duration_seconds"]["value"]
                    if rate and seconds is not None: hours[chan]=hours.get(chan,0.0)+seconds/3600
                for chan,facts in sub["reference_labels"].items():
                    rate=facts["native_rate_hz"]["value"]
                    if rate:
                        samples=facts["sampled"].get("shape",[])
                        seconds=facts["duration_seconds"]["value"]
                        hours[f"reference.{chan}"]=hours.get(f"reference.{chan}",0.0)+seconds/3600
        hr_duration_findings=[]
        for rec in recordings:
            for sub in rec.get("subjects",[]):
                hr=sub.get("reference_labels",{}).get("HR",{}).get("duration_seconds",{}).get("value")
                ecg=sub.get("channels",{}).get("ecg",{}).get("duration_seconds",{}).get("value")
                if hr is not None and ecg is not None:
                    hr_duration_findings.append({"file":rec["file"],"subject":sub["subject"],"reference_HR_duration_seconds":_tag(hr,"header-derived"),"ECG_duration_seconds":_tag(ecg,"header-derived")})
        return {**base, "runtime_projection":ppg_projection,"unique_recording_hours_by_modality":{k:_tag(v,"header-derived") for k,v in sorted(hours.items())},
                "subjects": _tag(len(sub_ids), "exact"), "subject_identifiers": sorted(sub_ids),
                "sessions_per_subject": {s: _tag(len(files), "exact") for s, files in sessions.items()},
                "recordings": recordings, "channels_and_rates_hz": {k: [_tag(x, "header-derived") for x in sorted(v)] for k, v in sorted(rate_sets.items())},
                "modality_mapping": {"ppg": "wrist (MAT field ppg)", "ecg": "ECG waveform (MAT field ecg; sensor placement not stated in inspected MAT fields)", "acc_ppg_site": "accelerometry at PPG site (field name; wrist mapping not explicitly documented)", "eda_w": "wrist (MAT field name)", "temp_w": "wrist (MAT field name)"},
                "units": {"channel_units": "not established by inspected MAT fields", "reference_hr": "bpm (ref.param.units.hr)", "demographic_units": "stored under fix.units per subject"}, "timestamp_convention": "No timestamp vectors in inspected channel structs; sample-index-relative; timezone unknown.",
                "labels": {"HR": "reference HR values present in ref.param.hr.v; 0.5 Hz stored in ref.param.hr.fs; units bpm stored in ref.param.units.hr", "SpO2": "not observed", "respiration": "not observed", "activity": "activity name stored in fix.activity per recording", "affect/stress": "not observed", "sleep stage": "not observed", "glucose": "not observed"},
                "glucose": {"availability": "not observed in inspected MAT structure", "source": "unknown", "cadence": _tag(None,"unknown"), "units": "unknown"},
                "population": "unknown; no cohort population description inspected locally", "demographic_fields": sorted({k for rec in recordings for s in rec.get("subjects",[]) for k in s.get("demographics",{})}),
                "sampled_anomalies": "Each channel has one seeded contiguous sample with min/max, NaN fraction and adjacent-equal fraction; timestamps are absent, so temporal gaps are unknown. Exhaustive anomaly/flatline/dropout scans are deferred to A5.",
                "sleep_stage_availability": "not observed", "duration_consistency_findings":hr_duration_findings,
                "open_issues": ["No locally inspected dataset documentation establishes population or physical units.", "Reference HR sample count divided by its stored 0.5 Hz rate implies substantially longer duration than ECG/PPG waveforms in the same file; its timebase/alignment is unresolved and is not treated as aligned supervision.", "No timestamps are available to resolve the HR reference/waveform duration mismatch."]}
    except Exception as exc:
        return {**base, "status": "failed", "traceback": f"{type(exc).__name__}: {exc}", "open_issues": ["Audit failed; see traceback."]}


def _safe_pickle_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> Any:
    with archive.open(info, "r") as stream:
        return pickle.load(stream, encoding="latin1")


def _audit_wesad(root: Path, manifest: Mapping[str, Any], local: str, seed: int,
                 heartbeat: Path, timing: dict[str, Any]) -> dict[str, Any]:
    entries = _manifest_entries(manifest, local)
    base = {"dataset_id": "wesad", "display_name": "WESAD", "local_path": local,
            "status": "complete", "file_inventory": _inventory(entries)}
    archive_path = root / "data/raw" / local / "WSEAD.zip"
    try:
        started = time.monotonic()
        with zipfile.ZipFile(archive_path) as z:
            infos = sorted((x for x in z.infolist() if not x.is_dir()), key=lambda x:x.filename)
            pkl = [x for x in infos if x.filename.lower().endswith(".pkl")]
            pkl_bytes = sum(x.file_size for x in pkl)
            if not pkl: raise ValueError("No subject pickle members found")
            first = pkl[0]
            probe_start = time.monotonic()
            probe = _safe_pickle_member(z, first)
            probe_elapsed = max(time.monotonic()-probe_start, 1e-9)
            projected = len(pkl)*probe_elapsed
            projection = {"sample_file": first.filename, "sample_compressed_bytes": _tag(first.compress_size,"exact"),
                          "sample_uncompressed_bytes": _tag(first.file_size,"exact"), "sample_elapsed_seconds": _tag(probe_elapsed,"exact"),
                          "measured_compressed_mb_s": _tag(first.compress_size/probe_elapsed/1e6,"exact"),
                          "pickle_count": _tag(len(pkl),"exact"), "pickle_uncompressed_bytes": _tag(pkl_bytes,"exact"),
                          "projected_seconds": _tag(projected,"exact"), "limit_seconds": _tag(a2a.MAX_RUNTIME_SECONDS,"exact"),
                          "method":"first pickle loaded once as throughput probe and reused as the first audit result; remaining members projected at its measured time"}
            if projected > a2a.MAX_RUNTIME_SECONDS:
                return {**base,"status":"stopped_runtime_projection","archive_structure":{"member_count":_tag(len(infos),"exact")},
                        "runtime_projection":projection,"open_issues":["Stopped before the full pickle pass because projection exceeds 20 minutes."]}
            subject_rows=[]; label_counts=Counter(); channel_rates:dict[str,set[float]]={}; channel_names:dict[str,set[str]]={}
            progress=a2a.Progress(len(pkl),sum(x.compress_size for x in pkl),heartbeat,root/"data/raw")
            for info in pkl:
                t=time.monotonic(); obj=probe if info == first else _safe_pickle_member(z,info)
                signal=obj.get("signal",{}) if isinstance(obj,dict) else {}
                subrow={"file":info.filename,"subject":str(obj.get("subject","unknown")),"streams":{}}
                sid=subrow["subject"]
                respiban=next((x for x in infos if x.filename == f"WESAD/{sid}/{sid}_respiban.txt"),None)
                chest_rate=None
                if respiban:
                    with z.open(respiban) as source:
                        source.readline(); respiban_head=source.readline().decode("utf-8","replace")
                    respiban_head=respiban_head.lstrip("# ")
                    match=re.search(r'"sampling rate"\s*:\s*(\d+)',respiban_head)
                    chest_rate=int(match.group(1)) if match else None
                wrist_rates={}
                for channel in ("ACC","BVP","EDA","HR","TEMP"):
                    csv_member=next((x for x in infos if x.filename == f"WESAD/{sid}/{sid}_E4_Data/{channel}.csv"),None)
                    if csv_member:
                        with z.open(csv_member) as source:
                            source.readline(); rate_line=source.readline().decode("ascii","replace").strip().split(",")[0]
                        try: wrist_rates[channel]=float(rate_line)
                        except ValueError: pass
                if "HR" in wrist_rates:
                    channel_rates.setdefault("wrist.HR",set()).add(float(wrist_rates["HR"]))
                auxiliary={}
                hr_member=next((x for x in infos if x.filename == f"WESAD/{sid}/{sid}_E4_Data/HR.csv"),None)
                if hr_member:
                    auxiliary["wrist.HR"]={"path":hr_member.filename,"availability":"present in E4 CSV; derived from BVP per local info.txt","native_rate_hz":_tag(wrist_rates.get("HR"),"header-derived" if wrist_rates.get("HR") else "unknown"),"units":"bpm per local info.txt","timestamps":"Unix UTC start in first CSV row per local info.txt"}
                ibi_member=next((x for x in infos if x.filename == f"WESAD/{sid}/{sid}_E4_Data/IBI.csv"),None)
                if ibi_member:
                    auxiliary["wrist.IBI"]={"path":ibi_member.filename,"availability":"present in E4 CSV; detected inter-beat intervals from BVP per local info.txt","native_rate_hz":_tag(None,"unknown"),"cadence":"event-based; no fixed sample rate per local info.txt","units":"seconds per local info.txt","timestamps":"time relative to session start in first column; interval duration in second column"}
                subrow["auxiliary_csv_streams"]=auxiliary
                for device,channels in signal.items() if isinstance(signal,dict) else []:
                    if not isinstance(channels,dict): continue
                    subrow["streams"][device]={}
                    for name,value in channels.items():
                        if not isinstance(value,np.ndarray): continue
                        channel_names.setdefault(device,set()).add(str(name))
                        ar=np.asarray(value)
                        if ar.ndim>1 and ar.shape[-1] <= 4: n=ar.shape[0]
                        else: n=ar.shape[0] if ar.ndim else 1
                        rate=chest_rate if device=="chest" else wrist_rates.get(str(name))
                        if rate: channel_rates.setdefault(f"{device}.{name}",set()).add(float(rate))
                        units={"TEMP":"°C","EDA":"µS","ACC":"1/64 g","IBI":"s","HR":"bpm"}
                        unit=units.get(str(name)) if device=="wrist" else "not specified in inspected RespiBAN metadata"
                        duration=float(ar.shape[0]/rate) if rate and ar.ndim else None
                        subrow["streams"][device][str(name)]={"shape":[_tag(int(d),"exact") for d in ar.shape],"dtype":str(ar.dtype),"native_rate_hz":_tag(rate,"header-derived" if rate else "unknown"),"duration_seconds":_tag(duration,"header-derived" if duration is not None else "unknown"),"rate_source":"subject-specific local RespiBAN header" if device=="chest" else "subject-specific E4 CSV second row" if rate else "not found","units":unit,"sampled":_stats(ar,seed,info.filename+device+str(name),"wesad")}
                labels=np.asarray(obj.get("label",[]))
                if labels.size:
                    subrow["label_codes"]={str(int(k)):_tag(int(v),"exact") for k,v in zip(*np.unique(labels,return_counts=True))}
                    label_counts.update({str(int(k)):int(v) for k,v in zip(*np.unique(labels,return_counts=True))})
                readme=next((x for x in infos if x.filename == f"WESAD/{sid}/{sid}_readme.txt"),None)
                if readme:
                    txt=z.read(readme).decode("utf-8","replace"); demo={}
                    for key,pattern,unit in (("age",r"Age:\s*(\d+)","years"),("height",r"Height \(cm\):\s*(\d+)","cm"),("weight",r"Weight \(kg\):\s*(\d+)","kg"),("gender",r"Gender:\s*([^\r\n]+)","documented category")):
                        match=re.search(pattern,txt,re.I)
                        if match: demo[key]={"value":_tag(int(match.group(1)),"exact") if key!="gender" else match.group(1).strip(),"unit":unit}
                    subrow["demographics_from_local_readme"]=demo
                subject_rows.append(subrow); del obj,signal
                progress.add_bytes(info.compress_size); progress.file_done()
                member_elapsed=time.monotonic()-t+(probe_elapsed if info==first else 0.0)
                timing.setdefault("pickle_members",[]).append({"file":info.filename,"elapsed_seconds":_tag(member_elapsed,"exact"),"compressed_bytes":_tag(info.compress_size,"exact")})
            # Local ancillary files document label mapping and rate/channel conventions.
            docs=[i.filename for i in infos if i.filename.lower().endswith(("readme.txt","info.txt"))]
            doc_text="\n".join(z.read(i).decode("utf-8","replace") for i in infos if i.filename in docs)
            labels_documented=bool(re.search(r"baseline|stress|amusement|meditation",doc_text,re.I))
            total=time.monotonic()-started
            modality_hours={}
            for subject in subject_rows:
                for device,channels in subject["streams"].items():
                    for name,facts in channels.items():
                        duration=facts["duration_seconds"]["value"]
                        if duration is not None: modality_hours[f"{device}.{name}"]=modality_hours.get(f"{device}.{name}",0.0)+duration/3600
            return {**base,"status":"complete","archive_structure":{"member_count":_tag(len(infos),"exact"),"members":[{"path":x.filename,"uncompressed_bytes":_tag(x.file_size,"exact"),"compressed_bytes":_tag(x.compress_size,"exact")} for x in infos],"pickle_members":_tag(len(pkl),"exact"),"subject_ids":sorted({Path(x.filename).stem for x in pkl}),"documentation_paths":docs},
                    "subjects":_tag(len(pkl),"exact"),"subject_identifiers":sorted({r["subject"] for r in subject_rows}),"sessions_per_subject":{r["subject"]:_tag(1,"exact") for r in subject_rows},
                    "subject_streams":subject_rows,"channels_and_rates_hz":{k:[_tag(v,"header-derived") for v in sorted(vs)] for k,vs in sorted(channel_rates.items())},"unique_recording_hours_by_modality":{k:_tag(v,"header-derived") for k,v in sorted(modality_hours.items())},
                    "labels":{"codes":{k:_tag(v,"exact") for k,v in sorted(label_counts.items())},"mapping":"Pickle contains integer label codes 0–7; local quest files identify protocol periods (Base, Fun, Medi, TSST, etc.) but no inspected local file maps each integer code to a named condition. Codes not recoded.", "activity":"protocol condition labels encoded as integer codes; mapping unresolved","affect/stress":"questionnaire (PANAS/STAI etc.) and TSST protocol data are locally present; integer-code mapping unresolved","HR":"wrist HR.csv is present and documented as derived from BVP; chest ECG stream also present","SpO2":"not observed","respiration":"chest Resp stream present","sleep stage":"not observed","glucose":"not observed"},
                    "glucose":{"availability":"not observed in inspected pickle and archive member inventory","source":"unknown","cadence":_tag(None,"unknown"),"units":"unknown"},
                    "signal_units":{"wrist.TEMP":"degrees Celsius (E4 info.txt)","wrist.EDA":"microsiemens (E4 info.txt)","wrist.ACC":"1/64 g (E4 info.txt)","wrist.BVP":"not specified in local info.txt","wrist.HR":"bpm, derived from BVP (E4 info.txt)","wrist.IBI":"seconds; event series rather than fixed-rate channel (E4 info.txt)","chest":"units not specified in inspected OpenSignals metadata"},
                    "timestamp_convention":"Pickle arrays are sample-index sequences, with no timestamps in the inspected schema. E4 CSV metadata documents Unix UTC session start. RespiBAN metadata has date/time but no timezone. Pickle-stream wall-clock mapping is unspecified.","population":"No explicit cohort diagnosis or population statement found in inspected local materials; readmes report age, height, weight, gender and study prerequisites.","demographic_fields":["age (years)","height (cm)","weight (kg)","gender","dominant hand","study prerequisite questionnaire"],
                    "sleep_stage_availability":"not observed in pickle arrays, archive members or inspected local documentation","sampled_anomalies":"Each stream has one seeded contiguous sample with min/max, NaN fraction and adjacent-equal fraction; pickle arrays have no timestamps, so temporal gaps are unknown. Exhaustive anomaly/flatline/dropout scans are deferred to A5.","runtime_projection":projection,"dataset_elapsed_seconds":_tag(total,"exact"),"open_issues":["The local archive does not map pickle label codes 0–7 to protocol condition names; do not interpret these codes as specific activities/stress classes.","Chest physical units are not stated in the inspected RespiBAN metadata."]}
    except Exception as exc:
        return {**base,"status":"failed","traceback":f"{type(exc).__name__}: {exc}","open_issues":["Audit failed; see traceback."]}


def run_a2c(repository_root: Path|None=None, seed: int|None=None) -> dict[str,Any]:
    root=(repository_root or Path(__file__).resolve().parents[3]).resolve(); paths=load_paths(root/"configs/paths.yaml")
    manifest_path=paths["manifests_root"]/"raw_manifest.json"; manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
    registry=load_registry(root/"configs/dataset_registry.yaml"); specs={x["id"]:x for x in registry["datasets"]}
    config=yaml.safe_load((root/"configs/audit.yaml").read_text(encoding="utf-8"))
    settings=config.get("a2a",{})
    a2a.MAX_RUNTIME_SECONDS=int(settings.get("max_projected_seconds",a2a.MAX_RUNTIME_SECONDS))
    a2a.CHUNK_SIZE=int(settings.get("chunk_size_bytes",a2a.CHUNK_SIZE))
    config={"audit":config,"a2c":{"seed":0 if seed is None else seed,"workers":1}}
    audit_seed=0 if seed is None else seed; out=paths["reports_root"] / "audit"; out.mkdir(parents=True,exist_ok=True)
    raw=paths["raw_root"]; timing={}; rows=[]
    for ds in DATASETS:
        entries=_manifest_entries(manifest,specs[ds]["local_path"]); digest=a2a._dataset_hash(entries); stem=STEMS[ds]
        report=out/f"{stem}.json"; marker=out/f"{stem}.done.json"
        if a2a._valid_done(marker,report,digest,CODE_VERSION):
            row=json.loads(report.read_text()); rows.append(row); continue
        t=time.monotonic()
        result=_audit_ppg(root,manifest,specs[ds]["local_path"],audit_seed) if ds=="ppg_dalia" else _audit_wesad(root,manifest,specs[ds]["local_path"],audit_seed,out/"A2c.heartbeat.json",timing.setdefault(ds,{}))
        result["dataset_manifest_hash"]=digest; result["audit_code_version"]=CODE_VERSION
        a2a._atomic_json(report,result,raw); stamp_artifact(report,{"raw_manifest":manifest_path},config,audit_seed)
        md=out/f"{stem}.md"; a2a._atomic_text(md,"# "+stem+" audit\n\n```json\n"+json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False)+"\n```\n",raw); stamp_artifact(md,{"raw_manifest":manifest_path},config,audit_seed)
        if result.get("status")=="complete":
            a2a._atomic_json(marker,{"dataset_manifest_hash":digest,"audit_code_version":CODE_VERSION},raw); stamp_artifact(marker,{"raw_manifest":manifest_path},config,audit_seed)
        timing.setdefault(ds,{})["elapsed_seconds"]=_tag(time.monotonic()-t,"exact"); rows.append(result)
    timing_path=out/"timing_A2c.md"
    a2a._atomic_text(timing_path,"# A2c timing report\n\n"+"\n".join(f"- {ds}: `{json.dumps(row,sort_keys=True)}`" for ds,row in timing.items())+"\n",raw)
    stamp_artifact(timing_path,{"raw_manifest":manifest_path},config,audit_seed)
    return {"results":rows,"timings":timing}


def main(argv:list[str]|None=None)->int:
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument("run",nargs="?",default="run",choices=("run",)); ap.add_argument("--seed",type=int); args=ap.parse_args(argv)
    result=run_a2c(seed=args.seed); print(json.dumps({"datasets":[{"id":x["dataset_id"],"status":x["status"]} for x in result["results"]],"timings":result["timings"]},sort_keys=True)); return 0 if all(x["status"]=="complete" for x in result["results"]) else 1


if __name__=="__main__": raise SystemExit(main())
