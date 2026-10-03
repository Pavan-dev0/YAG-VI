"""Read-only access and write protection for the configured raw-data tree."""

from __future__ import annotations

from pathlib import Path
from typing import Any, IO

from yagvi.paths import load_paths


def _raw_root(raw_root: str | Path | None = None) -> Path:
    return Path(raw_root).resolve() if raw_root is not None else load_paths()["raw_root"]


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def assert_not_under_raw(path: str | Path, raw_root: str | Path | None = None) -> None:
    """Raise if a resolved path is within raw_root (including traversal/symlinks)."""
    candidate = Path(path).resolve(strict=False)
    root = _raw_root(raw_root)
    if _is_under(candidate, root):
        raise ValueError(f"Writes under immutable raw data are forbidden: {candidate}")


def open_raw(
    path: str | Path,
    mode: str = "r",
    *args: Any,
    raw_root: str | Path | None = None,
    **kwargs: Any,
) -> IO[Any]:
    """Open a path beneath raw_root in a strictly read-only mode."""
    if not mode or any(flag in mode for flag in ("w", "a", "x", "+")):
        raise ValueError(f"Raw data must be opened read-only; refused mode {mode!r}")
    candidate = Path(path).resolve(strict=False)
    root = _raw_root(raw_root)
    if not _is_under(candidate, root):
        raise ValueError(f"open_raw only accepts paths under raw_root: {candidate}")
    return candidate.open(mode, *args, **kwargs)
