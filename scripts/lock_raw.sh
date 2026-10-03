#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
raw_root="$(python -c 'from pathlib import Path; import yaml, sys; cfg=yaml.safe_load(Path(sys.argv[1]).open()); root=Path(sys.argv[2]); p=Path(cfg["raw_root"]); print((p if p.is_absolute() else root / p).resolve())' "$repo_root/configs/paths.yaml" "$repo_root")"
if [[ ! -d "$raw_root" ]]; then
  printf 'Configured raw root does not exist: %s\n' "$raw_root" >&2
  exit 2
fi
find "$raw_root" -type f -exec chmod a-w -- {} +
find "$raw_root" -type d -exec chmod a-w -- {} +
printf 'Removed write permission from files and directories under %s\n' "$raw_root"
