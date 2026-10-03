"""Build and verify a streaming SHA256 inventory of immutable raw data."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
import tempfile
import platform
import subprocess
from pathlib import Path
from typing import Any
from datetime import datetime, timezone

import yaml

from yagvi.paths import load_paths
from yagvi.raw_guard import assert_not_under_raw

CHUNK_SIZE = 1024 * 1024
SCHEMA_VERSION = 1


def _hash_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def build_manifest(raw_root: str | Path) -> dict[str, Any]:
    """Hash regular files below raw_root with bounded memory use."""
    root = Path(raw_root).resolve(strict=True)
    entries: list[dict[str, Any]] = []
    summaries: dict[str, dict[str, int]] = {}
    symlinks: list[str] = []
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(directory)
        dirnames.sort()
        for dirname in list(dirnames):
            candidate = base / dirname
            if candidate.is_symlink():
                symlinks.append(candidate.relative_to(root).as_posix())
                dirnames.remove(dirname)
        for filename in sorted(filenames):
            path = base / filename
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                symlinks.append(relative)
                continue
            if not stat.S_ISREG(path.stat(follow_symlinks=False).st_mode):
                continue
            size, digest = _hash_file(path)
            entries.append({"path": relative, "size": size, "sha256": digest})
            dataset = Path(relative).parts[0] if len(Path(relative).parts) > 1 else "_root"
            summary = summaries.setdefault(dataset, {"file_count": 0, "total_bytes": 0})
            summary["file_count"] += 1
            summary["total_bytes"] += size
    if symlinks:
        raise ValueError("Raw tree contains symlinks, which are not followed or hashed: " + ", ".join(symlinks[:20]))
    return {
        "schema_version": SCHEMA_VERSION,
        "raw_root": str(root),
        "files": entries,
        "datasets": {name: summaries[name] for name in sorted(summaries)},
    }


def write_manifest(manifest: dict[str, Any], output_path: str | Path, raw_root: str | Path) -> None:
    output = Path(output_path).resolve(strict=False)
    assert_not_under_raw(output, raw_root)
    output.parent.mkdir(parents=True, exist_ok=True)
    assert_not_under_raw(output.parent, raw_root)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent)
    temporary = Path(temporary_name)
    assert_not_under_raw(temporary, raw_root)
    payload = dict(manifest)
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[3],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "no-git"
    config_path = Path(__file__).resolve().parents[3] / "configs" / "paths.yaml"
    config_digest = hashlib.sha256(config_path.read_bytes()).hexdigest() if config_path.exists() else "unavailable"
    payload["provenance"] = {
        "input_hashes": {entry["path"]: entry["sha256"] for entry in manifest["files"]},
        "config_hash": config_digest,
        "git_commit": commit,
        "seed": 0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tool_versions": {"python": platform.python_version(), "PyYAML": yaml.__version__},
    }
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def compare_manifests(expected: dict[str, Any], actual: dict[str, Any]) -> dict[str, list[str]]:
    before = {item["path"]: item for item in expected.get("files", [])}
    after = {item["path"]: item for item in actual.get("files", [])}
    added = sorted(after.keys() - before.keys())
    removed = sorted(before.keys() - after.keys())
    changed = sorted(
        path for path in before.keys() & after.keys()
        if before[path].get("size") != after[path].get("size")
        or before[path].get("sha256") != after[path].get("sha256")
    )
    return {"added": added, "removed": removed, "changed": changed}


def verify_manifest(raw_root: str | Path, manifest_path: str | Path) -> dict[str, Any]:
    with Path(manifest_path).open("r", encoding="utf-8") as stream:
        expected = json.load(stream)
    actual = build_manifest(raw_root)
    differences = compare_manifests(expected, actual)
    return {"ok": not any(differences.values()), **differences, "actual": actual}


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify"))
    args = parser.parse_args(argv)
    paths = load_paths()
    raw_root = paths["raw_root"]
    manifest_path = paths["manifests_root"] / "raw_manifest.json"
    if args.command == "build":
        manifest = build_manifest(raw_root)
        write_manifest(manifest, manifest_path, raw_root)
        print(json.dumps({"status": "BUILT", "file_count": len(manifest["files"]), "total_bytes": sum(v["total_bytes"] for v in manifest["datasets"].values()), "datasets": manifest["datasets"], "manifest": str(manifest_path)}, indent=2))
        return 0
    try:
        result = verify_manifest(raw_root, manifest_path)
    except FileNotFoundError:
        print(f"Manifest not found: {manifest_path}; run build first", file=sys.stderr)
        return 2
    print(json.dumps({key: value for key, value in result.items() if key != "actual"}, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())
