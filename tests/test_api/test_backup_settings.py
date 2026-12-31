"""Backup destination settings and the single-file export."""

from __future__ import annotations

import tarfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.db.restore import resolve_backup_directory, verify_backup_manifest


def _client(cfg) -> TestClient:
    return TestClient(create_app(cfg), base_url="http://localhost")


def test_default_reports_the_conventional_directory_and_its_source(cfg) -> None:
    body = _client(cfg).get("/api/v1/settings/backup").json()

    assert body["directory"] is None
    assert body["keep"] == 8
    assert body["effective_source"] == "default"
    assert body["effective_directory"] == str(cfg.data_dir / "backups")


def test_saving_a_directory_makes_it_effective_and_survives_a_reread(
    cfg, tmp_path: Path
) -> None:
    destination = tmp_path / "external" / "opentrainer-backups"
    destination.parent.mkdir(parents=True)
    client = _client(cfg)

    saved = client.put(
        "/api/v1/settings/backup", json={"directory": str(destination), "keep": 12}
    )

    assert saved.status_code == 200, saved.text
    assert saved.json()["effective_source"] == "settings"
    assert saved.json()["keep"] == 12
    assert Path(saved.json()["effective_directory"]) == destination

    reread = client.get("/api/v1/settings/backup").json()
    assert Path(reread["directory"]) == destination
    # The resolver is what the CLI consults, so the setting has to reach it —
    # otherwise the interface would accept a path that changes nothing.
    assert resolve_backup_directory(cfg) == (destination, "settings")


def test_an_environment_override_outranks_the_saved_directory_and_says_so(
    cfg, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chosen = tmp_path / "chosen"
    chosen.mkdir()
    forced = tmp_path / "forced-by-installer"
    forced.mkdir()
    client = _client(cfg)
    client.put("/api/v1/settings/backup", json={"directory": str(chosen), "keep": 8})

    monkeypatch.setenv("OPENTRAINER_BACKUP_DIR", str(forced))
    body = client.get("/api/v1/settings/backup").json()

    # The stated value is still reported, so the page can show both.
    assert Path(body["directory"]) == chosen
    assert Path(body["effective_directory"]) == forced
    assert body["effective_source"] == "environment"


def test_clearing_the_directory_hands_the_choice_back(cfg, tmp_path: Path) -> None:
    client = _client(cfg)
    destination = tmp_path / "somewhere"
    destination.mkdir()
    client.put("/api/v1/settings/backup", json={"directory": str(destination), "keep": 8})

    body = client.put("/api/v1/settings/backup", json={"directory": None, "keep": 8}).json()

    assert body["directory"] is None
    assert body["effective_source"] == "default"


def test_a_relative_path_is_refused(cfg) -> None:
    response = _client(cfg).put(
        "/api/v1/settings/backup", json={"directory": "relative/backups", "keep": 8}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "backup_directory_not_absolute"


def test_whitespace_clears_the_setting_rather_than_erroring(cfg, tmp_path: Path) -> None:
    # Selecting the field and deleting it leaves an empty or blank string, and
    # the obvious reading of that is "no longer set" — not a validation error.
    client = _client(cfg)
    destination = tmp_path / "chosen"
    destination.mkdir()
    client.put("/api/v1/settings/backup", json={"directory": str(destination), "keep": 8})

    body = client.put("/api/v1/settings/backup", json={"directory": "   ", "keep": 8}).json()

    assert body["directory"] is None
    assert body["effective_source"] == "default"


def test_the_service_still_guards_an_empty_path_for_direct_callers(cfg) -> None:
    # The route normalises blank input away before it gets here, so this guard
    # exists for callers that do not.
    from opentrainer.api.errors import ApiError
    from opentrainer.api.services.backup import validate_backup_directory

    with pytest.raises(ApiError) as raised:
        validate_backup_directory(cfg, "")

    assert raised.value.code == "backup_directory_empty"


def test_a_directory_inside_the_data_dir_is_refused(cfg) -> None:
    # Backing up into data_dir means the next raw archive swallows the previous
    # backup, and every run grows by the size of all the ones before it.
    response = _client(cfg).put(
        "/api/v1/settings/backup",
        json={"directory": str(cfg.data_dir / "backups-here"), "keep": 8},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "backup_directory_inside_data_dir"


def test_a_missing_parent_is_refused_rather_than_created(cfg, tmp_path: Path) -> None:
    # An unmounted external disk looks exactly like this, and silently writing
    # to a new directory on the boot drive would hide the real problem.
    missing = tmp_path / "not-mounted" / "deep" / "backups"

    response = _client(cfg).put(
        "/api/v1/settings/backup", json={"directory": str(missing), "keep": 8}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "backup_directory_parent_missing"
    assert not missing.exists()


def test_a_path_that_is_a_file_is_refused(cfg, tmp_path: Path) -> None:
    occupied = tmp_path / "not-a-directory"
    occupied.write_text("x", encoding="utf-8")

    response = _client(cfg).put(
        "/api/v1/settings/backup", json={"directory": str(occupied), "keep": 8}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "backup_directory_not_a_directory"


def test_export_downloads_one_file_that_restore_still_accepts(cfg, tmp_path: Path) -> None:
    response = _client(cfg).post("/api/v1/backup/export")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/gzip"
    disposition = response.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="opentrainer-backup-')

    extracted = tmp_path / "extracted"
    extracted.mkdir()
    archive_path = tmp_path / "download.tar.gz"
    archive_path.write_bytes(response.content)
    with tarfile.open(archive_path, "r:gz") as archive:
        names = archive.getnames()
        archive.extractall(extracted, filter="data")

    # Exactly the three files a paired backup consists of, with no directory
    # prefix — an export that cannot be restored would be worse than none.
    assert sorted(name.split("-")[0] for name in names) == ["manifest", "raw", "tracker"]
    assert all("/" not in name for name in names)

    manifest = next(extracted.glob("manifest-*.json"))
    verification = verify_backup_manifest(manifest, restore_smoke=True)
    assert verification.timestamp
