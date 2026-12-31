from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import scripts.audit_python_dependencies as audit


def test_audit_uses_frozen_hashed_production_export(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (tmp_path / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        text: bool,
        check: bool,
    ) -> subprocess.CompletedProcess[str]:
        del text, check
        calls.append(command)
        assert cwd == tmp_path
        if command[:2] == ["uv", "export"]:
            output = Path(command[command.index("--output-file") + 1])
            output.write_text(
                "example==1.0 --hash=sha256:" + ("0" * 64) + "\n",
                encoding="utf-8",
            )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(audit.subprocess, "run", fake_run)

    audit.audit_locked_dependencies(tmp_path)

    assert calls[0][:3] == ["uv", "export", "--quiet"]
    assert "--frozen" in calls[0]
    assert "--no-dev" in calls[0]
    assert "--extra" not in calls[0]  # the release ships no optional extras
    assert "--no-emit-project" in calls[0]
    assert calls[1][:3] == [audit.sys.executable, "-m", "pip_audit"]
    assert "--require-hashes" in calls[1]
    assert "--disable-pip" in calls[1]
    assert "--strict" in calls[1]


def test_audit_requires_lockfile(tmp_path: Path) -> None:
    with pytest.raises(audit.AuditError, match="uv.lock"):
        audit.audit_locked_dependencies(tmp_path)


def test_main_returns_nonzero_for_failed_command(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        audit,
        "audit_locked_dependencies",
        lambda root: (_ for _ in ()).throw(audit.AuditError("boom")),
    )

    assert audit.main(["--root", str(tmp_path)]) == 1
