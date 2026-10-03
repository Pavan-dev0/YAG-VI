"""Write reproducibility metadata beside generated artifacts."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from yagvi.raw_guard import assert_not_under_raw


def _hash_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def stamp_artifact(
    output_path: str | Path,
    inputs: Sequence[str | Path] | Mapping[str, str | Path],
    config: Any,
    seed: int,
) -> Path:
    """Write `<output>.provenance.json` with hashes and execution metadata."""
    output = Path(output_path).resolve(strict=False)
    sidecar = Path(f"{output}.provenance.json")
    assert_not_under_raw(output)
    assert_not_under_raw(sidecar)
    items = inputs.items() if isinstance(inputs, Mapping) else ((str(item), item) for item in inputs)
    hashes: dict[str, str] = {}
    for name, input_path in items:
        source = Path(input_path).resolve(strict=True)
        hashes[str(name)] = _hash_path(source)
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "no-git"
    metadata = {
        "input_hashes": hashes,
        "config_hash": _canonical_hash(config),
        "git_commit": commit,
        "seed": seed,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tool_versions": {"python": platform.python_version(), "PyYAML": yaml.__version__},
    }
    assert_not_under_raw(sidecar)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    with sidecar.open("w", encoding="utf-8") as stream:
        json.dump(metadata, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return sidecar
