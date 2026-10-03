from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import numpy as np

from yagvi.tools.a2a import (
    CODE_VERSION,
    _atomic_json,
    _chunked_member_scan,
    _valid_done,
    combine_date_time,
    execute_resumable,
    _timestamp_summary,
)


def assert_all_numbers_have_depth_tags(value) -> None:
    if isinstance(value, dict) and "value" in value and "depth" in value:
        depth = value["depth"]
        assert depth in {"exact", "header-derived", "unknown"} or depth.startswith("sampled(") or depth == "exact for physical lines; logical record count sampled"
        return
    if isinstance(value, dict):
        for item in value.values():
            assert_all_numbers_have_depth_tags(item)
    elif isinstance(value, list):
        for item in value:
            assert_all_numbers_have_depth_tags(item)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        pytest.fail(f"untagged numeric value: {value}")


def test_split_date_time_crosses_midnight_and_records_format() -> None:
    values, fmt = combine_date_time(["2024-01-01", "2024-01-02"], ["23:59:59", "00:00:01"])
    parsed = [__import__("datetime").datetime.strptime(value, fmt) for value in values]

    assert fmt == "%Y-%m-%d %H:%M:%S"
    assert parsed[1] > parsed[0]
    summary = _timestamp_summary(["Date", "Time", "Glucose"],
                                 np.array([["2024-01-01", "23:59:59", "100"], ["2024-01-02", "00:00:01", "101"]]), ",")
    assert summary["combined"] is True
    assert summary["parse_format"] == fmt
    assert summary["monotonic"] == {"value": True, "depth": "sampled(timestamp rows)"}


def test_iso_timestamp_column_reports_sampled_rate() -> None:
    summary = _timestamp_summary(
        ["Timestamp", "Glucose"],
        np.array([["2024-01-01 00:00:00", "100"], ["2024-01-01 00:00:05", "101"]]),
        ",",
    )
    assert summary["convention"] == "absolute calendar timestamp"
    assert summary["parse_format"] == "%Y-%m-%d %H:%M:%S"
    assert summary["rate_hz"] == {"value": 0.2, "depth": "sampled(timestamp rows)"}


def test_125_hz_timestamps_rounded_to_centiseconds_use_sample_index_slope() -> None:
    times = [f"{i / 125:.2f}" for i in range(500)]
    values = np.asarray([[value, "1"] for value in times])
    summary = _timestamp_summary(["Time [s]", "Signal"], values, ",")
    assert summary["rate_hz"]["value"] == pytest.approx(125, rel=0.01)


def test_small_quoted_csv_embedded_newline_counts_logical_records(tmp_path: Path) -> None:
    archive_path = tmp_path / "quoted.zip"
    payload = b'Time,Description,Value\n0,"first line\nsecond line",1\n0.01,plain,2\n'
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("quoted.csv", payload)
    with zipfile.ZipFile(archive_path) as archive:
        result = _chunked_member_scan(archive, archive.getinfo("quoted.csv"), dataset_id="fixture",
                                      seed=0, delimiter=",", has_header=True)
    assert result["contains_quote_characters"]["value"] is True
    assert result["physical_line_count"]["value"] == 3
    assert result["row_count"]["value"] == 2
    assert result["logical_record_count_method"] == "full quote-aware parse"

    with zipfile.ZipFile(archive_path) as archive:
        large_policy = _chunked_member_scan(archive, archive.getinfo("quoted.csv"), dataset_id="fixture",
                                            seed=0, delimiter=",", has_header=True,
                                            small_quoted_csv_max_bytes=1)
    assert large_policy["row_count"]["depth"] == "exact for physical lines; logical record count sampled"
    assert large_policy["row_count"]["value"] == 3


def test_compressed_member_counts_rows_and_decompresses_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archive_path = tmp_path / "fixture.zip"
    content = b"Timestamp,Value\n0,1\n1,2\n2,3"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("record.csv", content)
    calls = 0
    original = zipfile.ZipFile.open

    def counted(self, name, *args, **kwargs):
        nonlocal calls
        calls += 1
        return original(self, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", counted)
    with zipfile.ZipFile(archive_path) as archive:
        member = archive.getinfo("record.csv")
        result = _chunked_member_scan(archive, member, dataset_id="fixture", seed=2, delimiter=",", has_header=True)

    assert calls == 1
    assert result["row_count"] == {"value": 3, "depth": "exact"}
    assert result["decompression_passes"] == {"value": 1, "depth": "exact"}
    assert result["sample_fraction_chunks"]["depth"] == "exact"
    assert result["sampled_value_ranges"]["Value"]["minimum"]["depth"].startswith("sampled(")
    assert_all_numbers_have_depth_tags(result)


def test_sampled_member_output_is_byte_deterministic(tmp_path: Path) -> None:
    archive_path = tmp_path / "repeat.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("record.csv", b"Time [s],Value\n0,1\n1,2\n2,3\n")
    with zipfile.ZipFile(archive_path) as archive:
        member = archive.getinfo("record.csv")
        first = _chunked_member_scan(archive, member, dataset_id="fixture", seed=17, delimiter=",", has_header=True)
    with zipfile.ZipFile(archive_path) as archive:
        member = archive.getinfo("record.csv")
        second = _chunked_member_scan(archive, member, dataset_id="fixture", seed=17, delimiter=",", has_header=True)

    assert json.dumps(first, sort_keys=True, separators=(",", ":")) == json.dumps(second, sort_keys=True, separators=(",", ":"))


def test_resumable_runner_persists_success_and_retries_only_failed_job(tmp_path: Path) -> None:
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    out = tmp_path / "reports"
    calls: list[str] = []

    def worker(dataset: str) -> dict:
        calls.append(dataset)
        if dataset == "bad":
            raise InterruptedError("fixture interruption")
        return {"dataset_id": dataset, "status": "complete"}

    results, skipped = execute_resumable([("good", "hash-g"), ("bad", "hash-b")], worker, out, raw_root, 2)
    assert {item["status"] for item in results} == {"complete", "failed"}
    assert "fixture interruption" in json.loads((out / "BAD.json").read_text())["traceback"]
    assert _valid_done(out / "GOOD.done.json", out / "GOOD.json", "hash-g")
    assert not _valid_done(out / "BAD.done.json", out / "BAD.json", "hash-b")

    calls.clear()
    results2, skipped2 = execute_resumable([("good", "hash-g"), ("bad", "hash-b")], worker, out, raw_root, 1)
    assert skipped2 == ["good"]
    assert calls == ["bad"]
    assert any(item["dataset_id"] == "good" for item in results2)


def test_atomic_write_crash_leaves_no_partial_report_or_temp_file(tmp_path: Path) -> None:
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    report = tmp_path / "report.json"

    with pytest.raises(TypeError):
        _atomic_json(report, {"not_serializable": object()}, raw_root)

    assert not report.exists()
    assert list(tmp_path.glob(".report.json.*.tmp")) == []


def test_provenance_command_writes_sidecar(tmp_path: Path) -> None:
    output = tmp_path / "artifact.txt"
    source = tmp_path / "input.txt"
    config = tmp_path / "config.yaml"
    output.write_text("artifact", encoding="utf-8")
    source.write_text("source", encoding="utf-8")
    config.write_text("seed: 4\n", encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))

    result = subprocess.run([sys.executable, "-m", "yagvi.tools.provenance_stamp", str(output), "--input", str(source), "--config", str(config), "--seed", "4"], env=env, capture_output=True, text=True, check=True)
    sidecar = Path(f"{output}.provenance.json")
    saved = json.loads(sidecar.read_text(encoding="utf-8"))

    assert str(sidecar) in result.stdout
    assert saved["seed"] == 4
    assert saved["input_hashes"]
    assert saved["config_hash"]
    assert saved["git_commit"]
    assert saved["timestamp"]
    assert saved["tool_versions"]


def test_failed_aggregate_runner_is_disabled_from_cli() -> None:
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))

    result = subprocess.run([sys.executable, "-m", "yagvi.tools.raw_audit", "run"], env=env, capture_output=True, text=True)

    assert result.returncode == 2
    assert "aggregate A2 runner is disabled" in result.stderr
