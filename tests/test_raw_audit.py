"""Focused tests for the streaming A2 audit primitives."""

from __future__ import annotations

import io
import json

from yagvi.tools.raw_audit import NumericStats, TimeStats, scan_csv_stream


def test_timestamp_scanner_measures_rate_gaps_and_duplicates_deterministically() -> None:
    fixture = b"Timestamp,Glucose,Event Type\n2024-01-01T00:00:00,100,EGV\n2024-01-01T00:05:00,101,EGV\n2024-01-01T00:05:00,101,EGV\n2024-01-01T00:20:00,102,EGV\n"
    first = scan_csv_stream(io.BytesIO(fixture), repeat_threshold=3, gap_ratio=1.5)
    second = scan_csv_stream(io.BytesIO(fixture), repeat_threshold=3, gap_ratio=1.5)

    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["rows"] == 4
    assert first["timestamps"]["duplicate_timestamps"] == 1
    assert first["timestamps"]["modal_interval_rate_hz"] == 1 / 300
    assert first["timestamps"]["intervals_over_configured_gap_ratio"] == 1
    assert first["channels"]["Glucose"]["minimum"] == 100
    assert first["channels"]["Glucose"]["maximum"] == 102


def test_numeric_stats_reports_flatline_candidates_without_mutating_values() -> None:
    stats = NumericStats(repeat_threshold=4)
    for value in (1, 1, 1, 1, 1, 2, 3, 3, 3, 3):
        stats.add(str(value))
    result = stats.as_dict()

    assert result["flatline_candidate_runs"] == 2
    assert result["longest_identical_run_samples"] == 5
    assert result["numeric_count"] == 10


def test_time_stats_reports_timezone_kind_and_empirical_interval() -> None:
    stats = TimeStats()
    stats.add("2024-01-01T00:00:00+00:00")
    stats.add("2024-01-01T00:00:02+00:00")
    result = stats.as_dict(gap_ratio=1.5)

    assert result["timestamp_kind"] == "timezone_aware_datetime"
    assert result["modal_positive_interval_seconds"] == 2
    assert result["modal_interval_rate_hz"] == 0.5

