from __future__ import annotations

import subprocess
from pathlib import Path

from scripts.check_public_history import main, validate_history


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(("git", *arguments), cwd=root, check=True, capture_output=True)


def _commit(root: Path, name: str) -> None:
    (root / name).write_text(name, encoding="utf-8")
    _git(root, "add", name)
    _git(root, "commit", "-qm", name)


def _repository(root: Path) -> None:
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "History Test")
    _git(root, "config", "user.email", "history@example.invalid")


def test_linear_single_root_history_passes(tmp_path: Path) -> None:
    _repository(tmp_path)
    _commit(tmp_path, "first")
    _commit(tmp_path, "second")

    assert validate_history(tmp_path) == []
    assert main(["--root", str(tmp_path)]) == 0


def test_merge_commit_fails(tmp_path: Path) -> None:
    _repository(tmp_path)
    _commit(tmp_path, "first")
    _git(tmp_path, "checkout", "-qb", "topic")
    _commit(tmp_path, "topic")
    _git(tmp_path, "checkout", "-q", "main")
    _commit(tmp_path, "main")
    _git(tmp_path, "merge", "--no-ff", "-qm", "merge", "topic")

    assert validate_history(tmp_path) == [
        "merge commits are not allowed on public history (1 found)"
    ]
    assert main(["--root", str(tmp_path)]) == 1


def test_missing_ref_fails_closed(tmp_path: Path) -> None:
    _repository(tmp_path)
    _commit(tmp_path, "first")

    assert main(["--root", str(tmp_path), "--ref", "missing"]) == 2
