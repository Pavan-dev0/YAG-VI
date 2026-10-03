from __future__ import annotations

import json
import pickle
import zipfile
from pathlib import Path

import numpy as np

from yagvi.tools import a2a
from yagvi.tools.a2c import CODE_VERSION, _safe_pickle_member, _stats


def test_pickle_member_is_read_from_single_archive_member(tmp_path: Path) -> None:
    path = tmp_path / "fixture.zip"
    payload = {"signal": {"chest": {"ECG": np.arange(12, dtype=np.float32)}}, "label": np.array([0, 1]), "subject": "S1"}
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("WESAD/S1/S1.pkl", pickle.dumps(payload, protocol=2))
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo("WESAD/S1/S1.pkl")
        loaded = _safe_pickle_member(archive, info)
        assert loaded["subject"] == "S1"
        assert loaded["signal"]["chest"]["ECG"].tolist() == list(range(12))


def test_corrupt_pickle_is_reported_without_affecting_neighbor_member(tmp_path: Path) -> None:
    path = tmp_path / "fixture.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("WESAD/S1/S1.pkl", b"not a pickle")
        archive.writestr("WESAD/S2/S2.pkl", pickle.dumps({"subject": "S2"}, protocol=2))
    with zipfile.ZipFile(path) as archive:
        try:
            _safe_pickle_member(archive, archive.getinfo("WESAD/S1/S1.pkl"))
        except (pickle.UnpicklingError, EOFError, ValueError):
            pass
        else:
            raise AssertionError("corrupt pickle unexpectedly loaded")
        assert _safe_pickle_member(archive, archive.getinfo("WESAD/S2/S2.pkl"))["subject"] == "S2"


def test_sample_is_deterministic_and_quantities_are_tagged() -> None:
    values = np.arange(100_000, dtype=np.float64)
    first = _stats(values, 23, "WESAD/S1/chest/ECG")
    second = _stats(values, 23, "WESAD/S1/chest/ECG")
    assert first == second
    assert first["sample_size"]["depth"].startswith("sampled(")
    assert all(set(value) == {"value", "depth"} for value in first["shape"])


def test_a2c_marker_resume_and_code_version(tmp_path: Path) -> None:
    raw = tmp_path / "raw"; raw.mkdir()
    calls = []
    worker = lambda ds: calls.append(ds) or {"dataset_id": ds, "status": "complete"}
    args = ([('wesad', 'manifest-hash')], worker, tmp_path / "audit", raw, 1)
    a2a.execute_resumable(*args, filename_by_dataset={"wesad": "WESAD"}, code_version=CODE_VERSION)
    calls.clear()
    _, skipped = a2a.execute_resumable(*args, filename_by_dataset={"wesad": "WESAD"}, code_version=CODE_VERSION)
    assert skipped == ["wesad"] and calls == []


def test_atomic_pickle_report_write_keeps_existing_report_on_serialization_failure(tmp_path: Path) -> None:
    target = tmp_path / "report.json"; target.write_text('{"old": true}\n')
    try:
        a2a._atomic_json(target, {"bad": object()}, tmp_path / "raw")
    except TypeError:
        pass
    assert json.loads(target.read_text()) == {"old": True}
    assert not list(tmp_path.glob(".report.json.*.tmp"))
