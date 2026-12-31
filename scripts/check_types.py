#!/usr/bin/env python3
"""Run the incremental type-safety gate.

Legacy modules receive a repository-wide baseline check.  Stable domains are
checked separately with strict mode so their imports do not turn the gradual
migration into an accidental whole-project flag day.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _run(*arguments: str) -> None:
    command = (sys.executable, "-m", "mypy", *arguments)
    print("+ " + " ".join(command), flush=True)
    completed = subprocess.run(command, cwd=PROJECT_ROOT, check=False)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def main() -> None:
    _run("src")
    _run(
        "--strict",
        "src/opentrainer/archive",
        "src/opentrainer/sync/jobs.py",
    )
    _run("--strict", "src/opentrainer/api/schemas")


if __name__ == "__main__":
    main()
