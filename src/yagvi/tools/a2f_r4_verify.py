"""Independent consistency checks for A2f pilot R4 evidence."""
from __future__ import annotations

import json
import hashlib
import sqlite3
from pathlib import Path
from typing import Any


def verify_pilot(manifest_path: Path, journal_path: Path) -> dict[str, Any]:
    """Verify pilot manifest membership and committed stream evidence directly from disk."""
    manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
    selected=manifest.get("selected_members",[])
    expected={(x["archive"],x["member"]) for x in selected}
    population_path=manifest_path.parent/"physiocgm_population.json"
    population_doc=json.loads(population_path.read_text(encoding="utf-8"))
    population=population_doc.get("files",[])
    computed_population_hash=hashlib.sha256(json.dumps(population,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    inventory={(r["archive"],r["member"]):r for r in population}
    inventory_errors=[]
    if population_doc.get("population_hash")!=manifest.get("population_hash") or computed_population_hash!=manifest.get("population_hash"):
        inventory_errors.append("central-directory population hash mismatch")
    for member in selected:
        key=(member["archive"],member["member"]); indexed=inventory.get(key)
        if indexed is None: inventory_errors.append(f"pilot member absent from central-directory population: {key[0]}:{key[1]}")
        elif indexed["uncompressed_bytes"]!=member["uncompressed_bytes"]:
            inventory_errors.append(f"central-directory size mismatch: {key[0]}:{key[1]}")
    conn=sqlite3.connect(f"file:{journal_path}?mode=ro",uri=True)
    try:
        audit_id=manifest["audit_id"]; run_id=manifest["run_id"]
        rows=conn.execute("""SELECT audit_id,run_id,archive,member,phase,open_attempt,open_result,
            decompression_started,decompression_completed,eof_reached,bytes_consumed,
            central_directory_size,crc_ok,result_status,population_hash
            FROM member_pass WHERE audit_id=? AND run_id=? ORDER BY archive,member""",(audit_id,run_id)).fetchall()
        dups=conn.execute("""SELECT COUNT(*) FROM (SELECT audit_id,archive,member,COUNT(*) n
            FROM member_pass WHERE audit_id=? AND run_id=? GROUP BY audit_id,archive,member HAVING n!=1)""",(audit_id,run_id)).fetchone()[0]
    finally: conn.close()
    actual={(r[2],r[3]) for r in rows}
    bad=[]
    for r in rows:
        _,_,archive,member,phase,opens,open_result,started,completed,eof,consumed,size,crc,status,pop_hash=r
        if opens!=1: bad.append(f"{archive}:{member}: open_attempt={opens}")
        if phase!="pilot": bad.append(f"{archive}:{member}: phase={phase}")
        if pop_hash!=manifest["population_hash"]: bad.append(f"{archive}:{member}: population hash mismatch")
        if status=="complete" and not (open_result=="success" and started==1 and completed==1 and eof==1 and consumed==size and crc==1):
            bad.append(f"{archive}:{member}: invalid completion evidence")
        if status not in {"complete","failed","opening","streaming","incomplete"}: bad.append(f"{archive}:{member}: unexplained status={status}")
    missing=expected-actual; unexpected=actual-expected
    return {"ok":not (dups or missing or unexpected or bad or inventory_errors),"audit_id":audit_id,"run_id":run_id,
        "population_hash":manifest["population_hash"],"expected_rows":len(expected),"journal_rows":len(rows),
        "unique_rows":len(actual),"completed_rows":sum(r[13]=="complete" for r in rows),
        "missing":sorted([list(x) for x in missing]),"unexpected":sorted([list(x) for x in unexpected]),
        "duplicate_groups":dups,"inventory_verified":not inventory_errors,"inventory_errors":inventory_errors,"errors":bad}


def verify_full(population_path: Path, journal_path: Path, *, audit_id: str, run_id: str) -> dict[str, Any]:
    """Independently compare a complete A2f journal with its saved population."""
    population_doc=json.loads(population_path.read_text(encoding="utf-8"))
    population=population_doc.get("files",[])
    computed_hash=hashlib.sha256(json.dumps(population,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    inventory={(r["archive"],r["member"]):r for r in population}
    inventory_errors=[]
    if computed_hash!=population_doc.get("population_hash"):
        inventory_errors.append("population file hash mismatch")
    expected=set(inventory)
    conn=sqlite3.connect(f"file:{journal_path}?mode=ro",uri=True)
    try:
        rows=conn.execute("""SELECT audit_id,run_id,archive,member,phase,open_attempt,open_result,
            decompression_started,decompression_completed,eof_reached,bytes_consumed,
            central_directory_size,crc_ok,result_status,result_reference,result_payload,population_hash
            FROM member_pass WHERE audit_id=? AND run_id=? ORDER BY archive,member""",(audit_id,run_id)).fetchall()
        duplicate_groups=conn.execute("""SELECT COUNT(*) FROM (SELECT audit_id,archive,member,COUNT(*) n
            FROM member_pass WHERE audit_id=? AND run_id=? GROUP BY audit_id,archive,member HAVING n!=1)""",(audit_id,run_id)).fetchone()[0]
    finally:
        conn.close()
    actual={(r[2],r[3]) for r in rows}; errors=[]
    for r in rows:
        aid,rid,archive,member,phase,opens,opened,started,completed,eof,consumed,size,crc,status,ref,payload,pop_hash=r
        key=(archive,member); expected_row=inventory.get(key)
        if aid!=audit_id or rid!=run_id: errors.append(f"wrong audit/run identity: {archive}:{member}")
        if phase not in {"pilot","audit"}: errors.append(f"invalid phase: {archive}:{member}={phase}")
        if opens!=1: errors.append(f"open attempt count {opens}: {archive}:{member}")
        if status!="complete": errors.append(f"member not complete: {archive}:{member}={status}")
        if opened!="success" or started!=1 or completed!=1 or eof!=1 or crc!=1:
            errors.append(f"missing open/decompression/EOF/CRC evidence: {archive}:{member}")
        if expected_row is None: errors.append(f"member absent from inventory: {archive}:{member}")
        elif consumed!=size or size!=expected_row["uncompressed_bytes"]:
            errors.append(f"byte count or central-directory size mismatch: {archive}:{member}")
        if pop_hash!=computed_hash: errors.append(f"population hash mismatch: {archive}:{member}")
        if not ref or not payload:
            errors.append(f"missing result reference/payload: {archive}:{member}")
        else:
            try:
                if "result" not in json.loads(payload): errors.append(f"invalid result payload: {archive}:{member}")
            except (ValueError,TypeError): errors.append(f"unreadable result payload: {archive}:{member}")
    missing=expected-actual; unexpected=actual-expected
    expected_n=int(population_doc.get("csv_count",len(expected)))
    ok=not (inventory_errors or errors or duplicate_groups or missing or unexpected or len(expected)!=expected_n)
    return {"ok":ok,"audit_id":audit_id,"run_id":run_id,"population_hash":computed_hash,
        "expected_rows":len(expected),"journal_rows":len(rows),"unique_rows":len(actual),
        "completed_rows":sum(r[13]=="complete" for r in rows),
        "missing":sorted([list(x) for x in missing]),"unexpected":sorted([list(x) for x in unexpected]),
        "duplicate_groups":duplicate_groups,"inventory_verified":not inventory_errors,
        "inventory_errors":inventory_errors,"errors":errors}
