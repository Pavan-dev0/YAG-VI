from __future__ import annotations

import zipfile
from pathlib import Path

from yagvi.tools.a2a import execute_resumable
from yagvi.tools.a2b import CODE_VERSION, _audit_cgmacros, _audit_hupa


def _assert_depth_tags(value) -> None:
    if isinstance(value, dict) and {"value", "depth"} <= set(value):
        depth = value["depth"]
        assert depth in {"exact", "header-derived", "unknown"} or (
            depth.startswith("sampled(") and depth.endswith(")")
        )
        return
    if isinstance(value, dict):
        for child in value.values():
            _assert_depth_tags(child)
    elif isinstance(value, list):
        for child in value:
            _assert_depth_tags(child)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        raise AssertionError(f"untagged number: {value}")


def test_hupa_missing_payload_is_incomplete_and_not_done(tmp_path: Path) -> None:
    local = "hupa_ucm"
    dataset = tmp_path / "data/raw" / local
    dataset.mkdir(parents=True)
    (dataset / "README_DOWNLOAD.txt").write_text("official page; no archive", encoding="utf-8")
    manifest = {"files": [{"path": f"{local}/README_DOWNLOAD.txt", "size": 24, "sha256": "fixture"}]}
    result = _audit_hupa(tmp_path, manifest, local)
    assert result["status"] == "incomplete_data"
    assert result["local_evidence"]["payload_absent"] is True
    assert result["channels"] == {}
    out = tmp_path / "reports"
    raw = tmp_path / "data/raw"
    rows, _ = execute_resumable([("hupa_ucm", "hash")], lambda _: result, out, raw, 1,
                                filename_by_dataset={"hupa_ucm": "HUPA-UCM"}, code_version=CODE_VERSION)
    assert rows[0]["status"] == "incomplete_data"
    assert (out / "HUPA-UCM.json").is_file()
    assert not (out / "HUPA-UCM.done.json").exists()


def test_cgmacros_fixture_single_pass_depth_and_stable_facts(tmp_path: Path, monkeypatch) -> None:
    raw_root = tmp_path / "data/raw"
    raw = raw_root / "cgmacros"
    raw.mkdir(parents=True)
    archive_path = raw / "fixture.zip"
    content = ("Date,Time,Glucose (mg/dL),Activity\n"
               "2024-01-01,23:59:58,100,walk\n"
               "2024-01-01,23:59:59,101,walk\n"
               "2024-01-02,00:00:00,102,sleep\n").encode()
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("CGMacros/CGMacros-001/CGMacros-001.csv", content)
    manifest = {"files": [{"path": "cgmacros/fixture.zip", "size": archive_path.stat().st_size,
                            "sha256": "fixture-hash"}]}
    opened_csv_members = []
    original_open = zipfile.ZipFile.open

    def counted_open(self, name, *args, **kwargs):
        if isinstance(name, zipfile.ZipInfo) and name.filename.endswith(".csv"):
            opened_csv_members.append(name.filename)
        return original_open(self, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", counted_open)
    timings = {}
    report = _audit_cgmacros(tmp_path, raw_root, manifest, "cgmacros", 17,
                             tmp_path / "heartbeat.json", timings)
    assert report["status"] == "complete"
    assert report["archive_structure"]["member_count"]["value"] == 1
    assert report["csv_members_scanned"]["value"] == 1
    assert report["csv_row_count_total"]["value"] == 3
    assert report["sampled_timestamp_findings"][0]["summary"]["combined"] is True
    assert report["sampled_timestamp_findings"][0]["summary"]["parse_format"] == "%Y-%m-%d %H:%M:%S"
    assert report["runtime_projection"]["projected_seconds"]["value"] > 0
    assert opened_csv_members == ["CGMacros/CGMacros-001/CGMacros-001.csv"]
    _assert_depth_tags(report)
    again = _audit_cgmacros(tmp_path, raw_root, manifest, "cgmacros", 17,
                             tmp_path / "heartbeat2.json", {})
    assert report["streams"] == again["streams"]
    assert report["archive_structure"] == again["archive_structure"]


def test_a2b_code_version_done_marker_resumes(tmp_path: Path) -> None:
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    out = tmp_path / "reports"
    calls = []

    def worker(dataset: str):
        calls.append(dataset)
        return {"dataset_id": dataset, "status": "complete"}

    execute_resumable([("cgmacros", "manifest-digest")], worker, out, raw_root, 1,
                      filename_by_dataset={"cgmacros": "CGMacros"}, code_version=CODE_VERSION)
    calls.clear()
    results, skipped = execute_resumable([("cgmacros", "manifest-digest")], worker, out, raw_root, 1,
                                         filename_by_dataset={"cgmacros": "CGMacros"}, code_version=CODE_VERSION)
    assert skipped == ["cgmacros"]
    assert calls == []
    assert results[0]["status"] == "complete"


def test_sampled_csv_parser_respects_quoted_commas() -> None:
    from yagvi.tools.a2a import _sample_arrays

    headers, values = _sample_arrays(
        [b'Timestamp,Meal Type,Value', b'2024-01-01,"meal, large, lunch",123'],
        ",", True)
    assert headers == ["Timestamp", "Meal Type", "Value"]
    assert values.shape == (1, 3)
    assert values[0, 1] == "meal, large, lunch"
