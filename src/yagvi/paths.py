"""Load repository paths from configs/paths.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

import yaml

_PATH_KEYS = (
    "raw_root",
    "interim_root",
    "canonical_root",
    "splits_root",
    "corpus_root",
    "manifests_root",
    "reports_root",
    "runs_root",
    "checkpoints_root",
)


def load_paths(config_file: str | Path | None = None) -> dict[str, Path]:
    """Load configured paths, resolving relative values from the repository root."""
    path = Path(config_file).resolve() if config_file else Path(__file__).resolve().parents[2] / "configs" / "paths.yaml"
    with path.open("r", encoding="utf-8") as stream:
        values = yaml.safe_load(stream)
    if not isinstance(values, Mapping):
        raise ValueError(f"Path configuration must be a mapping: {path}")
    root = path.parent.parent.resolve()
    missing = [key for key in _PATH_KEYS if key not in values]
    if missing:
        raise ValueError(f"Missing path configuration keys: {', '.join(missing)}")
    return {
        key: (Path(str(values[key])) if Path(str(values[key])).is_absolute() else root / str(values[key])).resolve()
        for key in _PATH_KEYS
    }
