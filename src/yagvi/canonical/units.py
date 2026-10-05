"""Deterministic, explicit linear unit conversions for canonical values."""

from __future__ import annotations

import math

__all__ = ["UnitConversionError", "CANONICAL_UNITS", "convert"]


class UnitConversionError(ValueError):
    """Raised when a source-to-target unit conversion is not documented."""


# Canonical symbol -> physical category. Static by design; no runtime lookup.
CANONICAL_UNITS = {
    "m/s^2": "acceleration",
    "deg/s": "angular_velocity",
    "s": "time",
    "degC": "temperature",
    "mg/dL": "glucose",
    "Hz": "frequency",
    "bpm": "heart_rate",
    "uS": "electrodermal_activity",
    "mV": "voltage",
}

# (source symbol, target symbol): multiplicative factor. Reverse edges are
# explicitly included so callers can verify/use the exact inverse mapping.
_CONVERSIONS = {
    ("m/s^2", "m/s^2"): 1.0,
    ("1/64 g (E4 info.txt)", "m/s^2"): 9.80665 / 64.0,
    ("m/s^2", "1/64 g (E4 info.txt)"): 64.0 / 9.80665,
    ("deg/s", "deg/s"): 1.0,
    ("s", "s"): 1.0,
    ("degrees Celsius (E4 info.txt)", "degC"): 1.0,
    ("degC", "degrees Celsius (E4 info.txt)"): 1.0,
    ("degrees Celsius", "degC"): 1.0,
    ("degC", "degrees Celsius"): 1.0,
    ("mg/dL", "mg/dL"): 1.0,
    ("Hz", "Hz"): 1.0,
    ("bpm, derived from BVP (E4 info.txt)", "bpm"): 1.0,
    ("bpm", "bpm, derived from BVP (E4 info.txt)"): 1.0,
    ("microsiemens (E4 info.txt)", "uS"): 1.0,
    ("uS", "microsiemens (E4 info.txt)"): 1.0,
    ("mV", "mV"): 1.0,
}


def convert(value, from_unit, to_unit) -> float:
    """Convert using an explicit, linear, invertible mapping only."""
    if not isinstance(from_unit, str) or not isinstance(to_unit, str):
        raise UnitConversionError(
            f"cannot convert source unit {from_unit!r} to target unit {to_unit!r}: unit symbols must be strings"
        )
    factor = _CONVERSIONS.get((from_unit, to_unit))
    if factor is None:
        raise UnitConversionError(
            f"unsupported conversion from source unit {from_unit!r} to target unit {to_unit!r}; "
            "unit is unknown, unresolved, or has no documented conversion"
        )
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise UnitConversionError(
            f"cannot convert value for source unit {from_unit!r} to target unit {to_unit!r}: value is not numeric"
        ) from exc
    if not math.isfinite(numeric):
        raise UnitConversionError(
            f"cannot convert value for source unit {from_unit!r} to target unit {to_unit!r}: value must be finite"
        )
    return numeric * factor
