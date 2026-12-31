from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.check_repo_privacy import (
    forbidden_path_reason,
    main,
    notebook_reasons,
    public_provenance_reasons,
    scan_history,
    scan_tree,
    secret_reasons,
)


@pytest.mark.parametrize(
    "path",
    [
        "tracker.db",
        "backup/TRACKER.SQLITE3-WAL",
        "data/raw/activities/123.json",
        "exports/raw-20260725.tar.gz",
        "activity.FIT",
        "activity.fit.gz",
        "route.gpx",
        "workout.TCX.GZ",
        "activity.fit.hex",
        "route.gpx.base64",
        "workout.tcx.b64",
        "lt-report.html",
        "lt-report-2026-07-25.HTML",
        "coverage.json",
        "htmlcov/index.html",
        "playwright-report/index.html",
        "test-results/failure/trace.zip",
        "web/coverage/index.html",
        "web/playwright-report/index.html",
        "web/test-results/result.json",
        "reports/recovery-report.json",
        "docs/project-audit-2026-07-25.md",
        "privacy-report.html",
        ".env.local",
        ".envrc",
        "config.toml",
        "settings/config.toml",
        "data/example.json",
        "." + "clau" + "de/settings.json",
        "." + "co" + "dex/config.toml",
        "AGENTS.md",
        "HANDOFF.md",
        "docs/screenshots/dashboard.png",
        "docs/retirement-evidence/internal.md",
        "docs/ux-gap-runalyze.md",
    ],
)
def test_forbidden_private_paths(path: str) -> None:
    assert forbidden_path_reason(path) is not None


@pytest.mark.parametrize(
    "path",
    [
        "src/opentrainer/sync/raw_store.py",
        "tests/test_sync/test_raw_store.py",
        "docs/privacy.md",
        "reports/coverage.html",
        "nested/coverage.json",
        "docs/privacy-report.html",
        ".env.example",
        ".streamlit/config.toml",
    ],
)
def test_non_data_paths_are_allowed(path: str) -> None:
    assert forbidden_path_reason(path) is None


def _notebook(
    *,
    outputs: list[object] | None = None,
    execution_count: int | None = None,
    attachments: dict[str, object] | None = None,
) -> bytes:
    notebook = {
        "cells": [
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": ["# Safe"],
                "attachments": attachments or {},
            },
            {
                "cell_type": "code",
                "metadata": {},
                "source": ["1 + 1"],
                "outputs": outputs or [],
                "execution_count": execution_count,
            },
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    return json.dumps(notebook).encode()


def test_clean_notebook_is_allowed() -> None:
    assert notebook_reasons(_notebook()) == []


def test_public_provenance_markers_are_rejected() -> None:
    marker = ("Clau" + "de-generated").encode()
    assert public_provenance_reasons(marker)
    assert public_provenance_reasons(b"ordinary generated API client") == []


def test_high_confidence_credentials_are_rejected_without_echoing_values() -> None:
    token = ("gh" + "p_" + "a" * 24).encode()
    reasons = secret_reasons(b"token=" + token)
    assert reasons == ["contains a repository access token"]
    assert token.decode() not in " ".join(reasons)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (_notebook(outputs=[{"output_type": "stream", "text": "private"}]), "outputs"),
        (_notebook(execution_count=1), "execution_count"),
        (_notebook(attachments={"private.png": {"image/png": "encoded"}}), "attachments"),
        (b"not-json", "valid UTF-8 JSON"),
    ],
)
def test_notebook_private_state_is_rejected(content: bytes, expected: str) -> None:
    assert any(expected in reason for reason in notebook_reasons(content))


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def test_scan_reads_staged_content_and_ignores_untracked_files(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    notebook = tmp_path / "review.ipynb"
    notebook.write_bytes(_notebook(outputs=[{"output_type": "stream", "text": "private"}]))
    _git(tmp_path, "add", "review.ipynb")

    # Cleaning only the working tree must not hide the sensitive staged blob.
    notebook.write_bytes(_notebook())
    (tmp_path / "untracked.db").write_bytes(b"private")

    checked, violations = scan_tree(tmp_path)

    assert checked == 1
    assert any("outputs" in violation.reason for violation in violations)
    assert all(violation.path != "untracked.db" for violation in violations)
    assert main(["--root", str(tmp_path)]) == 1


def test_scan_ref_detects_forbidden_file(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.name", "Privacy Test")
    _git(tmp_path, "config", "user.email", "privacy@example.invalid")
    payload = tmp_path / "activity.fit"
    payload.write_bytes(b"synthetic")
    _git(tmp_path, "add", "activity.fit")
    _git(tmp_path, "commit", "-qm", "fixture")

    checked, violations = scan_tree(tmp_path, "HEAD")

    assert checked == 1
    assert len(violations) == 1
    assert violations[0].path == "activity.fit"
    assert violations[0].revision == "HEAD"
    assert "FIT/GPX/TCX" in violations[0].reason


def test_history_scan_checks_commit_messages(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.name", "Privacy Test")
    _git(tmp_path, "config", "user.email", "privacy@example.invalid")
    (tmp_path / "safe.txt").write_text("safe", encoding="utf-8")
    _git(tmp_path, "add", "safe.txt")
    unsafe_message = "Generated with " + "AI"
    _git(tmp_path, "commit", "-qm", unsafe_message)

    checked, violations = scan_history(tmp_path, "HEAD")

    assert checked == 1
    assert any(violation.path == "<commit-message>" for violation in violations)
