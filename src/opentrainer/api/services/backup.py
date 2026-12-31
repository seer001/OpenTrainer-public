"""Backup destination settings and single-file export.

The interface can only offer a backup destination honestly if it also reports
which destination is actually in effect: an environment variable set by an
installer, or an installed job's own ``--out``, outranks anything chosen here.
"""

from __future__ import annotations

import io
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from opentrainer.api.errors import ApiError
from opentrainer.config import Config
from opentrainer.db.coordination import CoordinationBusy, maintenance_lock
from opentrainer.db.restore import (
    resolve_backup_directory,
    stored_backup_preference,
)
from opentrainer.db.upgrade import create_paired_backup

# A destination has to be somewhere the running user can write, and somewhere
# that is not swallowed by the next backup. Everything else is the operator's
# business: this is a local, single-user application managing its own files.
_MAX_PATH_LENGTH = 4096


def _reject(code: str, message: str, **details: Any) -> ApiError:
    return ApiError(code, message, status_code=422, details=details)


def validate_backup_directory(config: Config, raw: str) -> Path:
    """Return the directory a backup may be written to, or raise ApiError.

    The value arrives from a browser form, so it is checked rather than
    trusted. The checks are deliberately about whether a backup written there
    would survive and stay findable — not about confining the user to a
    sandbox, which would defeat the point of choosing an external disk.
    """

    text = raw.strip()
    if not text:
        raise _reject("backup_directory_empty", "備份路徑不能是空的。")
    if len(text) > _MAX_PATH_LENGTH:
        raise _reject("backup_directory_too_long", "備份路徑過長。")
    if "\x00" in text:
        raise _reject("backup_directory_invalid", "備份路徑含有無效字元。")

    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        raise _reject(
            "backup_directory_not_absolute",
            "備份路徑必須是絕對路徑，例如 /Users/you/Backups 或 D:/Backups。",
            path=str(candidate),
        )

    resolved = candidate.resolve(strict=False)
    data_dir = config.data_dir.resolve(strict=False)
    # A backup inside data_dir would be archived into the *next* backup's
    # raw tarball, so every run would grow by the size of all previous runs.
    if resolved == data_dir or data_dir in resolved.parents:
        raise _reject(
            "backup_directory_inside_data_dir",
            "備份路徑不能放在資料目錄裡面，否則每次備份都會把前一次的備份再包進去。",
            path=str(resolved),
            data_dir=str(data_dir),
        )
    if resolved.exists() and not resolved.is_dir():
        raise _reject(
            "backup_directory_not_a_directory", "這個路徑已經存在，而且不是資料夾。",
            path=str(resolved),
        )
    # Create the leaf if asked, but not a whole missing tree — a typo like
    # /Volumes/Backup when the disk is unmounted should fail loudly rather
    # than quietly writing to a new directory on the boot drive.
    if not resolved.exists() and not resolved.parent.is_dir():
        raise _reject(
            "backup_directory_parent_missing",
            "上層資料夾不存在。外接磁碟沒有掛載時常會這樣——請先確認磁碟已連接。",
            path=str(resolved),
            parent=str(resolved.parent),
        )
    return candidate


def backup_settings_resource(config: Config) -> dict[str, Any]:
    """The stored destination plus the one that will actually be used."""

    stored_directory, stored_keep = stored_backup_preference(config)
    effective, source = resolve_backup_directory(config)
    return {
        "directory": stored_directory,
        "keep": stored_keep if stored_keep is not None else 8,
        "effective_directory": str(effective),
        "effective_source": source,
        "effective_directory_exists": effective.expanduser().is_dir(),
    }


def export_backup_archive(config: Config) -> tuple[str, bytes]:
    """Build one downloadable file holding a complete, verified backup set.

    The set is produced by the same ``create_paired_backup`` the CLI uses, so
    what downloads is exactly what ``opentrainer db restore`` accepts once
    extracted — an export that could not be restored would be worse than no
    export at all.
    """

    with tempfile.TemporaryDirectory(prefix="opentrainer-export-") as staging:
        try:
            with maintenance_lock(config.db_path):
                pair = create_paired_backup(config, Path(staging))
        except CoordinationBusy as exc:
            raise ApiError(
                "maintenance_busy",
                "另一個維護作業正在進行，請稍後再試。",
                status_code=409,
            ) from exc
        except FileNotFoundError as exc:
            raise ApiError(
                "database_missing", "還沒有資料庫可以備份。", status_code=409
            ) from exc

        name = f"opentrainer-backup-{pair.manifest_path.stem.removeprefix('manifest-')}.tar.gz"
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for member in (pair.db_path, pair.raw_path, pair.manifest_path):
                # arcname keeps the staging directory out of the archive, so
                # extraction produces the three files and nothing else.
                archive.add(member, arcname=member.name)
        return name, buffer.getvalue()
