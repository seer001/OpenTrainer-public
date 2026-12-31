#!/usr/bin/env python3
"""Run the full upgrade rehearsal on a WAL-safe disposable source copy."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

from opentrainer.config import load_config
from opentrainer.db.upgrade import rehearse_upgrade_from_source_copy


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--timestamp")
    args = parser.parse_args()

    evidence = rehearse_upgrade_from_source_copy(
        load_config(args.config),
        workspace=args.workspace,
        as_of=args.as_of,
        timestamp=args.timestamp,
    )
    print(json.dumps(asdict(evidence), default=str, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
