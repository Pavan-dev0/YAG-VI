"""Command line wrapper for provenance sidecars."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from yagvi.provenance import stamp_artifact


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--input", action="append", default=[], type=Path)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)
    with args.config.open("r", encoding="utf-8") as stream:
        config = yaml.safe_load(stream)
    sidecar = stamp_artifact(args.output, args.input, config, args.seed)
    print(json.dumps({"sidecar": str(sidecar)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
