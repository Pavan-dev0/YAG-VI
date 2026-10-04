from __future__ import annotations

import csv
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from yagvi.tools.a2d import (
    CODE_VERSION,
    LOCAL_PATH,
    ZIP_PATH,
    Progress,
    _audit_food,
    _audit_glucose,
    _scan_waveform,
    convention_mismatch_pairs,
    intervals_overlap_hours,
    _time_convention,
    run_a2d,
    select_extracted_audit_source,
)


def test_e4_header_duration_uses_exact_rows_over_header_rate(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    path = raw / "BVP_001.csv"
    path.write_text("1570000000\n4\n0.1\n0.2\n0.3\n0.4\n", encoding="ascii")
    progress = Progress(1, path.stat().st_size, tmp_path / "out" / "heartbeat.json", raw)
    result, projection = _scan_waveform(path, path.name, seed=0, chunk_size=8,
        progress=progress, pilot=True, total_bytes=path.stat().st_size, max_projected_seconds=1200)
    assert projection is not None
    assert result["header_layout"].startswith("Empatica E4")
    assert result["rate_hz"] == {"value": 4.0, "depth": "header-derived"}
    assert result["exact_rows"] == {"value": 4, "depth": "exact"}
    assert result["duration_seconds"]["value"] == result["exact_rows"]["value"] / result["rate_hz"]["value"]


def test_per_sample_timestamp_csv_is_not_misidentified_as_e4(tmp_path: Path) -> None:
    raw=tmp_path/"raw";raw.mkdir();path=raw/"BVP_001.csv"
    path.write_text("datetime,bvp\n2020-01-01 00:00:00,1\n2020-01-01 00:00:00.5,2\n2020-01-01 00:00:01,3\n2020-01-01 00:00:01.5,4\n",encoding="utf-8")
    progress=Progress(1,path.stat().st_size,tmp_path/"out/heartbeat.json",raw)
    result,_=_scan_waveform(path,path.name,seed=0,chunk_size=128,progress=progress,pilot=False,
        total_bytes=path.stat().st_size,max_projected_seconds=1200)
    assert result["kind"]=="timestamped waveform"
    assert result["time_convention"]=="local timestamp with no zone"
    assert result["exact_rows"]["value"]==4
    assert result["rate_hz"]["value"]==pytest.approx(2.0)
    assert result["duration_seconds"]["value"]==pytest.approx(1.5)


def test_glucose_low_high_tokens_are_counted(tmp_path: Path) -> None:
    path = tmp_path / "Dexcom_001.csv"
    path.write_text(
        "Timestamp,Event Type,Glucose Value (mg/dL)\n"
        "2020-01-01T00:00:00,EGV,Low\n"
        "2020-01-01T00:05:00,EGV,High\n"
        "2020-01-01T00:10:00,EGV,123\n", encoding="utf-8")
    result = _audit_glucose(path, path.name)
    assert result["non_numeric_glucose_tokens"] == {"High": {"value": 1, "depth": "exact"},
                                                      "Low": {"value": 1, "depth": "exact"}}
    assert result["numeric_glucose_rows"]["value"] == 1
    assert result["units"] == "mg/dL"


def test_food_log_quote_parser_handles_comma_and_embedded_newline(tmp_path: Path) -> None:
    path = tmp_path / "Food_Log_001.csv"
    path.write_text('date,time,logged_food,comment\n2020-01-01,12:00:00,"Soup, with rice","line one\nline two"\n', encoding="utf-8")
    result = _audit_food(path, path.name)
    headers, rows, quoted = __import__("yagvi.tools.a2d", fromlist=["_csv_records"])._csv_records(path)
    assert result["quote_aware_full_parse"] is True
    assert result["row_count"]["value"] == 1
    assert quoted is True
    assert rows[0][2] == "Soup, with rice"
    assert rows[0][3] == "line one\nline two"


def test_different_timestamp_conventions_are_flagged_without_conversion() -> None:
    pairs = convention_mismatch_pairs({"wearable": "UTC epoch", "glucose": "local timestamp with no zone"})
    assert pairs == [("wearable", "glucose", "UTC epoch", "local timestamp with no zone")]


def test_separate_date_and_time_columns_cross_midnight() -> None:
    convention, label, values, parse_format = _time_convention(
        ["Date", "Time"],
        [["2020-01-01", "23:59:30"], ["2020-01-02", "00:00:30"]],
        "food.csv",
    )
    assert convention == "local timestamp with no zone"
    assert label == "Date + Time"
    assert parse_format == "combined Date + Time"
    assert (values[1] - values[0]) / 1e9 == 60


def test_overlap_computation_returns_expected_hours() -> None:
    assert intervals_overlap_hours(0, 7200, 3600, 10800) == pytest.approx(1.0)
    assert intervals_overlap_hours(0, 3600, 3601, 7200) == 0.0


def test_zip_and_extracted_copy_are_inventory_sources_but_count_extracted_once() -> None:
    entries = [{"path": ZIP_PATH, "size": 99}, {"path": f"{LOCAL_PATH}/001/BVP_001.csv", "size": 10}]
    extracted, archive = select_extracted_audit_source(entries)
    assert len(extracted) == 1
    assert archive["size"] == 99
    assert extracted[0]["path"].startswith(LOCAL_PATH)


def _fixture_repository(root: Path) -> None:
    raw = root / "data/raw"
    participant = raw / LOCAL_PATH / "001"
    participant.mkdir(parents=True)
    top = raw / LOCAL_PATH
    records = {
        "BVP_001.csv": "1570000000\n2\n0.1\n0.2\n0.3\n0.4\n",
        "ACC_001.csv": "1570000000\n1\n1,2,3\n2,3,4\n",
        "EDA_001.csv": "1570000000\n1\n0.5\n0.6\n",
        "HR_001.csv": "1570000000\n1\n70\n71\n",
        "TEMP_001.csv": "1570000000\n1\n32\n33\n",
        "IBI_001.csv": "datetime,ibi\n2020-01-01 00:00:00,0.8\n2020-01-01 00:00:01,0.9\n",
        "Dexcom_001.csv": "Timestamp (msec),Event Type,Glucose Value (mg/dL)\n1570000000000,EGV,100\n1570000300000,EGV,110\n",
        "Food_Log_001.csv": 'date,time,logged_food\n2020-01-01,12:00:00,"Meal, test"\n',
    }
    for name, text in records.items():
        (participant / name).write_text(text, encoding="utf-8")
    (top / "Demographics.csv").write_text("ID,Gender,HbA1c\n1,FEMALE,5.5\n", encoding="utf-8")
    (top / "LICENSE.txt").write_text("Dataset license.\n", encoding="utf-8")
    (top / "SHA256SUMS.txt").write_text("checksums\n", encoding="utf-8")
    (raw / ZIP_PATH).write_bytes(b"zip fixture")
    all_paths = sorted(p for p in raw.rglob("*") if p.is_file())
    files = [{"path": p.relative_to(raw).as_posix(), "size": p.stat().st_size,
              "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in all_paths]
    (root / "data/manifests").mkdir(parents=True)
    (root / "data/manifests/raw_manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    (root / "configs").mkdir()
    (root / "configs/paths.yaml").write_text("\n".join(f"{key}: {value}" for key,value in {
        "raw_root":"data/raw","interim_root":"data/interim","canonical_root":"data/canonical",
        "splits_root":"data/splits","corpus_root":"data/corpus","manifests_root":"data/manifests",
        "reports_root":"reports","runs_root":"runs","checkpoints_root":"checkpoints"}.items()), encoding="utf-8")
    (root / "configs/audit.yaml").write_text("seed: 0\na2d:\n  chunk_size_bytes: 8\n  max_projected_seconds: 1200\n  sample_seed: 0\n", encoding="utf-8")
    (root / "configs/dataset_registry.yaml").write_text("schema_version: 1\ndatasets: []\n", encoding="utf-8")


def test_run_is_deterministic_and_resumes_from_valid_marker(tmp_path: Path) -> None:
    _fixture_repository(tmp_path)
    first = run_a2d(repository_root=tmp_path)
    assert first["status"] == "complete"
    assert first["report"]["participants"]["count"]["value"] == 1
    assert first["report"]["storage"]["zip_present"] is True
    assert first["report"]["storage"]["extracted_file_count"]["value"] == 11
    report_path = tmp_path / "reports/audit/BIG_IDEAs.json"
    before = report_path.read_bytes()
    marker = json.loads((tmp_path / "reports/audit/BIG_IDEAs.done.json").read_text())
    assert marker["audit_code_version"] == CODE_VERSION
    second = run_a2d(repository_root=tmp_path)
    assert second["skipped"] is True
    assert report_path.read_bytes() == before
    assert second["report"] == first["report"]
