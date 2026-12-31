#!/usr/bin/env python3
"""Require a single-root, merge-free public history."""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class HistoryGateError(RuntimeError):
    """The requested history could not be inspected safely."""


def _git(root: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ("git", *arguments),
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "unknown Git error"
        raise HistoryGateError(f"git {' '.join(arguments)} failed: {detail}")
    return completed.stdout


def validate_history(root: Path, ref: str = "HEAD") -> list[str]:
    """Return policy failures for the connected history ending at *ref*."""

    commit = _git(root, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    roots = _git(root, "rev-list", "--max-parents=0", commit).splitlines()
    merges = _git(root, "rev-list", "--min-parents=2", commit).splitlines()

    failures: list[str] = []
    if len(roots) != 1:
        failures.append(f"expected exactly one root commit, found {len(roots)}")
    if merges:
        failures.append(f"merge commits are not allowed on public history ({len(merges)} found)")
    return failures


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--ref", default="HEAD")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        failures = validate_history(arguments.root.resolve(), arguments.ref)
    except HistoryGateError as error:
        print(f"public history gate could not run: {error}", file=sys.stderr)
        return 2
    if failures:
        print("public history gate failed:", file=sys.stderr)
        for failure in failures:
            print(f"- {failure}", file=sys.stderr)
        return 1
    print("public history gate passed: one root and no merge commits")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
