from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scripts.check_changed_coverage import (
    CoverageGateError,
    _git_changed_paths,
    check_changed_module_coverage,
    main,
)


def _write_coverage(path: Path, files: dict[str, dict[str, object]]) -> None:
    path.write_text(json.dumps({"files": files}), encoding="utf-8")


def test_changed_modules_must_each_reach_floor(tmp_path: Path) -> None:
    coverage = tmp_path / "coverage.json"
    _write_coverage(
        coverage,
        {
            "src/opentrainer/good.py": {
                "summary": {"num_statements": 10, "percent_covered": 90.0}
            },
            "src/opentrainer/low.py": {
                "summary": {"num_statements": 10, "percent_covered": 84.9}
            },
        },
    )

    failures = check_changed_module_coverage(
        coverage,
        [
            "src/opentrainer/good.py",
            "src/opentrainer/low.py",
            "tests/test_good.py",
        ],
    )

    assert failures == ["src/opentrainer/low.py: 84.90% < 85.00%"]


def test_unmeasured_module_fails_but_empty_init_is_out_of_scope(tmp_path: Path) -> None:
    coverage = tmp_path / "coverage.json"
    _write_coverage(coverage, {})

    failures = check_changed_module_coverage(
        coverage,
        [
            "src/opentrainer/new_module.py",
            "src/opentrainer/__init__.py",
        ],
    )

    assert failures == [
        "src/opentrainer/new_module.py: absent from coverage evidence (0.00% < 85.00%)"
    ]


def test_paths_file_cli_passes_for_module_at_floor(tmp_path: Path) -> None:
    coverage = tmp_path / "coverage.json"
    paths = tmp_path / "paths.txt"
    module = "src/opentrainer/exact.py"
    _write_coverage(
        coverage,
        {module: {"summary": {"num_statements": 2, "percent_covered": 85.0}}},
    )
    paths.write_text(module + "\n", encoding="utf-8")

    assert (
        main(
            [
                "--root",
                str(tmp_path),
                "--coverage-json",
                str(coverage),
                "--paths-file",
                str(paths),
            ]
        )
        == 0
    )


def _git_result(
    *, returncode: int = 0, stdout: str = "", stderr: str = ""
) -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_git_discovery_uses_an_exact_reachable_base(tmp_path: Path) -> None:
    with patch(
        "scripts.check_changed_coverage.subprocess.run",
        side_effect=(
            _git_result(stdout="head-sha\n"),
            _git_result(stdout="base-sha\n"),
            _git_result(),
            _git_result(stdout="src/opentrainer/cli.py\nsrc/opentrainer/api/app.py\n"),
        ),
    ) as run:
        paths = _git_changed_paths(tmp_path, "base", "head")

    assert paths == [
        "src/opentrainer/cli.py",
        "src/opentrainer/api/app.py",
    ]
    commands = [call.args[0] for call in run.call_args_list]
    assert commands == [
        ("git", "rev-parse", "--verify", "head^{commit}"),
        ("git", "rev-parse", "--verify", "base^{commit}"),
        ("git", "merge-base", "--is-ancestor", "base-sha", "head-sha"),
        (
            "git",
            "diff",
            "--name-only",
            "--diff-filter=ACMR",
            "base-sha",
            "head-sha",
            "--",
            "src/opentrainer",
        ),
    ]


def test_git_discovery_uses_first_parent_without_an_explicit_base(tmp_path: Path) -> None:
    with patch(
        "scripts.check_changed_coverage.subprocess.run",
        side_effect=(
            _git_result(stdout="head-sha\n"),
            _git_result(stdout="parent-sha\n"),
            _git_result(stdout="src/opentrainer/cli.py\n"),
        ),
    ) as run:
        paths = _git_changed_paths(tmp_path, None, "HEAD")

    assert paths == ["src/opentrainer/cli.py"]
    assert run.call_args_list[-1].args[0][4:6] == ("parent-sha", "head-sha")


def test_git_discovery_treats_zero_base_root_as_global_baseline(tmp_path: Path) -> None:
    with patch(
        "scripts.check_changed_coverage.subprocess.run",
        side_effect=(
            _git_result(stdout="root-sha\n"),
            _git_result(stdout="\n"),
        ),
    ) as run:
        paths = _git_changed_paths(tmp_path, "0" * 40, "HEAD")

    assert paths == []
    assert len(run.call_args_list) == 2


def test_git_discovery_does_not_mistake_parent_lookup_failure_for_root(
    tmp_path: Path,
) -> None:
    with patch(
        "scripts.check_changed_coverage.subprocess.run",
        side_effect=(
            _git_result(stdout="head-sha\n"),
            _git_result(returncode=128, stderr="incomplete history"),
        ),
    ), pytest.raises(CoverageGateError, match="inspect coverage head parents"):
        _git_changed_paths(tmp_path, None, "HEAD")


def test_git_discovery_fails_closed_for_unavailable_nonzero_base(tmp_path: Path) -> None:
    with patch(
        "scripts.check_changed_coverage.subprocess.run",
        side_effect=(
            _git_result(stdout="head-sha\n"),
            _git_result(returncode=128, stderr="bad object"),
        ),
    ), pytest.raises(CoverageGateError, match="non-zero coverage base"):
        _git_changed_paths(tmp_path, "missing-sha", "HEAD")


def test_git_discovery_fails_closed_for_non_ancestor_base(tmp_path: Path) -> None:
    with patch(
        "scripts.check_changed_coverage.subprocess.run",
        side_effect=(
            _git_result(stdout="head-sha\n"),
            _git_result(stdout="base-sha\n"),
            _git_result(returncode=1),
        ),
    ), pytest.raises(CoverageGateError, match="not reachable"):
        _git_changed_paths(tmp_path, "base", "HEAD")
