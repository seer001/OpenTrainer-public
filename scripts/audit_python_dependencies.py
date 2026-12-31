#!/usr/bin/env python3
"""Audit the exact locked production Python dependency set.

The release installs the base package only.  Export that exact dependency set
with hashes, then make ``pip-audit`` consume it without invoking pip or
resolving a different graph.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class AuditError(RuntimeError):
    """The locked dependency graph could not be exported or audited."""


def _run(command: Sequence[str | Path], *, cwd: Path) -> None:
    completed = subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise AuditError(
            f"command failed ({completed.returncode}): "
            + " ".join(str(part) for part in command)
        )


def audit_locked_dependencies(root: Path = PROJECT_ROOT) -> None:
    lockfile = root / "uv.lock"
    if not lockfile.is_file():
        raise AuditError(f"locked dependency file is missing: {lockfile}")

    with tempfile.TemporaryDirectory(prefix="garmin-python-audit-") as temporary:
        requirements = Path(temporary) / "production-requirements.txt"
        _run(
            (
                "uv",
                "export",
                "--quiet",
                "--frozen",
                "--no-dev",
                "--no-emit-project",
                "--format",
                "requirements.txt",
                "--output-file",
                requirements,
            ),
            cwd=root,
        )
        _run(
            (
                sys.executable,
                "-m",
                "pip_audit",
                "--requirement",
                requirements,
                "--require-hashes",
                "--disable-pip",
                "--strict",
                "--progress-spinner",
                "off",
            ),
            cwd=root,
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=PROJECT_ROOT,
        help="Project containing pyproject.toml and uv.lock",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        audit_locked_dependencies(arguments.root.resolve())
    except AuditError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("Python production dependency audit passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
