#!/usr/bin/env python3
"""Require every changed Python production module to meet its coverage floor."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class CoverageGateError(RuntimeError):
    """Coverage evidence or changed-file discovery is invalid."""


def _git_commit(root: Path, revision: str, *, label: str) -> str:
    completed = subprocess.run(
        ("git", "rev-parse", "--verify", f"{revision}^{{commit}}"),
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "revision is not available"
        raise CoverageGateError(f"{label} is not a reachable commit: {revision}: {detail}")
    return completed.stdout.strip()


def _first_parent(root: Path, head: str) -> str | None:
    completed = subprocess.run(
        ("git", "show", "-s", "--format=%P", head),
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "could not inspect commit parents"
        raise CoverageGateError(f"could not inspect coverage head parents: {detail}")
    parents = completed.stdout.split()
    return parents[0] if parents else None


def _is_zero_oid(value: str | None) -> bool:
    return bool(value) and not value.strip("0")


def _require_ancestor(root: Path, base: str, head: str) -> None:
    completed = subprocess.run(
        ("git", "merge-base", "--is-ancestor", base, head),
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip()
        suffix = f": {detail}" if detail else ""
        raise CoverageGateError(
            f"non-zero coverage base is not reachable from coverage head: {base}{suffix}"
        )


def _git_changed_paths(root: Path, base: str | None, head: str) -> list[str]:
    head_commit = _git_commit(root, head, label="coverage head")
    if base and not _is_zero_oid(base):
        comparison_base = _git_commit(root, base, label="non-zero coverage base")
        _require_ancestor(root, comparison_base, head_commit)
    else:
        comparison_base = _first_parent(root, head_commit)
        if comparison_base is None:
            # The repository-wide pytest coverage floor is the baseline for the
            # initial public root. There is no pre-public commit to compare.
            return []

    completed = subprocess.run(
        (
            "git",
            "diff",
            "--name-only",
            "--diff-filter=ACMR",
            comparison_base,
            head_commit,
            "--",
            "src/opentrainer",
        ),
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise CoverageGateError(
            f"could not discover changed modules: {completed.stderr.strip()}"
        )
    return completed.stdout.splitlines()


def _production_modules(paths: Sequence[str]) -> list[str]:
    return sorted(
        {
            Path(path).as_posix()
            for path in paths
            if path.startswith("src/opentrainer/")
            and path.endswith(".py")
            and Path(path).name != "__init__.py"
        }
    )


def _load_coverage(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CoverageGateError(f"could not read coverage JSON {path}: {exc}") from exc
    files = payload.get("files")
    if not isinstance(files, dict):
        raise CoverageGateError("coverage JSON has no files mapping")
    return files


def check_changed_module_coverage(
    coverage_json: Path,
    changed_paths: Sequence[str],
    *,
    minimum: float = 85.0,
) -> list[str]:
    """Return reader-facing failures for changed production modules."""

    files = _load_coverage(coverage_json)
    failures: list[str] = []
    for module in _production_modules(changed_paths):
        record = files.get(module)
        if not isinstance(record, dict):
            failures.append(f"{module}: absent from coverage evidence (0.00% < {minimum:.2f}%)")
            continue
        summary = record.get("summary")
        if not isinstance(summary, dict):
            failures.append(f"{module}: missing coverage summary")
            continue
        statements = summary.get("num_statements")
        percent = summary.get("percent_covered")
        if statements == 0:
            continue
        if not isinstance(percent, int | float):
            failures.append(f"{module}: invalid percent_covered value")
            continue
        if float(percent) + 1e-9 < minimum:
            failures.append(f"{module}: {float(percent):.2f}% < {minimum:.2f}%")
    return failures


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--coverage-json",
        type=Path,
        default=Path("coverage.json"),
    )
    parser.add_argument("--base", help="Git base revision")
    parser.add_argument("--head", default="HEAD", help="Git head revision")
    parser.add_argument(
        "--paths-file",
        type=Path,
        help="Newline-delimited changed paths; avoids Git discovery",
    )
    parser.add_argument("--minimum", type=float, default=85.0)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    root = arguments.root.resolve()
    try:
        if arguments.paths_file:
            changed = arguments.paths_file.read_text(encoding="utf-8").splitlines()
        else:
            changed = _git_changed_paths(root, arguments.base, arguments.head)
        failures = check_changed_module_coverage(
            arguments.coverage_json.resolve(),
            changed,
            minimum=arguments.minimum,
        )
    except (CoverageGateError, OSError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if failures:
        print("Changed-module coverage gate failed:", file=sys.stderr)
        for failure in failures:
            print(f"- {failure}", file=sys.stderr)
        return 1
    print(
        f"Changed-module coverage gate passed at {arguments.minimum:.2f}% "
        f"for {len(_production_modules(changed))} modules."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
