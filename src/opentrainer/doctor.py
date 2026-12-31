"""Structured, read-only operational diagnostics."""

from __future__ import annotations

import json
import os
import plistlib
import re
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from keyring.errors import KeyringError

from opentrainer.analysis import constants as C
from opentrainer.auth import get_password
from opentrainer.build import load_build_manifest
from opentrainer.config import Config
from opentrainer.db import analysis_snapshots as snapshot_repo
from opentrainer.db.migrate import (
    current_version,
    readonly_connection,
    required_schema_version,
)

_OBSERVED_SPECIALIZED_TABLES = (
    "activity_splits_auto",
    "activity_best_efforts",
    "strength_sets",
    "swim_lengths",
)
_LAUNCHD_PERMISSION_RECOVERY = (
    "enable every opentrainer item in macOS Login Items & Extensions, "
    "then run scripts/install.sh --repair-jobs"
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent a loopback health probe from leaving its validated endpoint."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def _open_loopback_url(
    request: urllib.request.Request,
    *,
    timeout: float,
) -> Any:
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(request, timeout=timeout)


def _iso_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _age_hours(moment: datetime | None, now: datetime) -> float | None:
    if moment is None:
        return None
    return max((now - moment).total_seconds() / 3600, 0.0)


def _launchctl_state(label: str) -> dict[str, Any]:
    if sys.platform == "win32":  # pragma: no cover - exercised by the Windows CI job
        # os.getuid() does not exist on Windows, so building the launchctl
        # domain target raises AttributeError out of a read-only diagnostic.
        # Elsewhere the missing launchctl binary already reports itself as an
        # OSError below.
        return {
            "loaded": False,
            "state": None,
            "pid": None,
            "last_exit": None,
            "error": "launchd is macOS-only",
        }
    target = f"gui/{os.getuid()}/{label}"
    try:
        result = subprocess.run(
            ["launchctl", "print", target],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return {
            "loaded": False,
            "state": None,
            "pid": None,
            "last_exit": None,
            "error": str(exc),
        }
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "launchctl print failed"
        return {
            "loaded": False,
            "state": None,
            "pid": None,
            "last_exit": None,
            "error": detail,
        }
    state_match = re.search(r"^\s*state\s*=\s*(\S+)", result.stdout, re.MULTILINE)
    pid_match = re.search(r"^\s*pid\s*=\s*(\d+)", result.stdout, re.MULTILINE)
    match = re.search(r"last exit (?:code|status)\s*=\s*(-?\d+)", result.stdout)
    return {
        "loaded": True,
        "state": state_match.group(1) if state_match is not None else None,
        "pid": int(pid_match.group(1)) if pid_match is not None else None,
        "last_exit": int(match.group(1)) if match is not None else None,
        "error": None,
    }


def _runtime_version(program: Path) -> dict[str, Any]:
    if not program.is_file() or not os.access(program, os.X_OK):
        return {"executable": False, "version": None, "build_id": None, "error": None}
    try:
        result = subprocess.run(
            [str(program), "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "executable": True,
            "version": None,
            "build_id": None,
            "error": str(exc),
        }
    output = result.stdout.strip()
    build_match = re.search(r"\bbuild=([^\s]+)", output)
    version_match = re.search(r"\bopentrainer\s+([^\s]+)", output)
    return {
        "executable": True,
        "version": version_match.group(1) if version_match else None,
        "build_id": build_match.group(1) if build_match else None,
        "error": result.stderr.strip() if result.returncode else None,
    }


def _is_current_release_program(program: Path) -> tuple[bool, str | None]:
    """Prove a plist program is the installed ``runtime/current`` CLI.

    Doctor must not execute an arbitrary path merely because an edited plist
    contains a directory component named ``current``.  Validate both the
    lexical launchd path and the resolved releases/<build-id> target first.
    """

    current = program.parent.parent
    if (
        program.name != "opentrainer"
        or program.parent.name != "bin"
        or current.name != "current"
        or not current.is_symlink()
        or program.is_symlink()
    ):
        return False, "program_is_not_runtime_current_cli"
    runtime = current.parent
    releases = runtime / "releases"
    if releases.is_symlink() or not releases.is_dir():
        return False, "runtime_releases_directory_is_unsafe"
    try:
        releases_root = releases.resolve(strict=True)
        selected = current.resolve(strict=True)
        resolved_program = program.resolve(strict=True)
        selected_relative = selected.relative_to(releases_root)
    except (OSError, RuntimeError, ValueError):
        return False, "runtime_current_target_is_invalid"
    if (
        len(selected_relative.parts) != 1
        or not selected.is_dir()
        or resolved_program != selected / "bin" / "opentrainer"
        or not resolved_program.is_file()
        or not os.access(resolved_program, os.X_OK)
    ):
        return False, "runtime_current_target_is_invalid"
    return True, None


def probe_live_meta(
    package_build_id: str,
    *,
    endpoint: str | None = None,
) -> dict[str, Any]:
    """Compare the running loopback API build with the installed package.

    The probe is deliberately limited to the same three loopback bind
    addresses accepted by ``dashboard``.  A stopped dashboard is reported as
    an operational state rather than raised as an exception.
    """

    configured = endpoint or os.environ.get(
        "OPENTRAINER_DASHBOARD_URL",
        "http://127.0.0.1:8000",
    )
    try:
        parsed = urlsplit(configured)
        host = parsed.hostname
        # Force port parsing here so malformed values become a report.
        _ = parsed.port
    except ValueError as exc:
        return {
            "endpoint": configured,
            "state": "invalid_configuration",
            "reachable": False,
            "build_id": None,
            "matches_package": None,
            "reason": f"invalid_dashboard_url:{exc}",
        }
    if (
        parsed.scheme != "http"
        or host not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        return {
            "endpoint": configured,
            "state": "unsafe_configuration",
            "reachable": False,
            "build_id": None,
            "matches_package": None,
            "reason": "dashboard_meta_probe_requires_loopback_http",
        }
    if parsed.path.rstrip("/") in {"", "/api/v1/meta"}:
        path = "/api/v1/meta"
    else:
        return {
            "endpoint": configured,
            "state": "invalid_configuration",
            "reachable": False,
            "build_id": None,
            "matches_package": None,
            "reason": "dashboard_url_path_must_be_empty_or_api_v1_meta",
        }
    resolved_endpoint = urlunsplit(
        (parsed.scheme, parsed.netloc, path, "", "")
    )
    request = urllib.request.Request(
        resolved_endpoint,
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with _open_loopback_url(request, timeout=2) as response:
            payload_bytes = response.read(1024 * 1024 + 1)
            status = getattr(response, "status", 200)
    except urllib.error.HTTPError as exc:
        return {
            "endpoint": resolved_endpoint,
            "state": "unavailable",
            "reachable": True,
            "build_id": None,
            "matches_package": None,
            "reason": f"meta_http_status:{exc.code}",
        }
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {
            "endpoint": resolved_endpoint,
            "state": "unavailable",
            "reachable": False,
            "build_id": None,
            "matches_package": None,
            "reason": f"dashboard_service_unavailable:{type(exc).__name__}",
        }
    if status != 200:
        return {
            "endpoint": resolved_endpoint,
            "state": "unavailable",
            "reachable": True,
            "build_id": None,
            "matches_package": None,
            "reason": f"meta_http_status:{status}",
        }
    if len(payload_bytes) > 1024 * 1024:
        return {
            "endpoint": resolved_endpoint,
            "state": "invalid_response",
            "reachable": True,
            "build_id": None,
            "matches_package": None,
            "reason": "meta_response_too_large",
        }
    try:
        payload = json.loads(payload_bytes)
        deployment = payload["deployment"]
        live_build_id = deployment["build_id"]
        if not isinstance(live_build_id, str) or not live_build_id:
            raise TypeError("deployment.build_id is not a string")
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        return {
            "endpoint": resolved_endpoint,
            "state": "invalid_response",
            "reachable": True,
            "build_id": None,
            "matches_package": None,
            "reason": f"invalid_meta_response:{type(exc).__name__}",
        }
    matches = live_build_id == package_build_id
    return {
        "endpoint": resolved_endpoint,
        "state": "current" if matches else "mismatch",
        "reachable": True,
        "build_id": live_build_id,
        "matches_package": matches,
        "reason": None if matches else "live_build_differs_from_package",
    }


def _argument_value(arguments: object, option: str) -> str | None:
    if not isinstance(arguments, list):
        return None
    try:
        index = arguments.index(option)
        value = arguments[index + 1]
    except (ValueError, IndexError):
        return None
    return value if isinstance(value, str) else None


def _read_plist(path: Path, label: str) -> dict[str, Any]:
    report: dict[str, Any] = {
        "label": label,
        "plist": str(path),
        "plist_exists": path.is_file() and not path.is_symlink(),
        "plist_valid": False,
        "program": None,
        "program_arguments": [],
    }
    if not report["plist_exists"]:
        return report
    try:
        with path.open("rb") as handle:
            payload = plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException, ValueError) as exc:
        report["error"] = str(exc)
        return report
    arguments = payload.get("ProgramArguments")
    if (
        payload.get("Label") != label
        or not isinstance(arguments, list)
        or not arguments
        or not all(isinstance(item, str) for item in arguments)
    ):
        report["error"] = "plist label or ProgramArguments is invalid"
        return report
    report["plist_valid"] = True
    report["program_arguments"] = arguments
    report["program"] = arguments[0]
    return report


def _latest_backup(
    config: Config,
    job: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    from opentrainer.db.restore import (
        configured_backup_directories,
        latest_complete_backup_manifest,
    )

    arguments = job.get("program_arguments") or []
    explicit: tuple[Path, ...] = ()
    try:
        index = arguments.index("--out")
        explicit = (Path(arguments[index + 1]),)
    except (ValueError, IndexError, TypeError):
        pass
    directories = configured_backup_directories(config, additional=explicit)
    latest = latest_complete_backup_manifest(directories)
    if latest is None:
        return {
            "directory": str(directories[0]) if directories else None,
            "searched_directories": [str(path) for path in directories],
            "latest_manifest": None,
            "age_hours": None,
            "fresh": False,
            "reason": "complete_backup_pair_missing",
        }
    created: datetime | None = None
    try:
        payload = json.loads(latest.read_text(encoding="utf-8"))
        created = _iso_datetime(payload.get("created_at"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    if created is None:
        created = datetime.fromtimestamp(latest.stat().st_mtime, tz=UTC)
    age = _age_hours(created, now)
    return {
        "directory": str(latest.parent),
        "searched_directories": [str(path) for path in directories],
        "latest_manifest": str(latest),
        "age_hours": age,
        "fresh": age is not None and age <= 9 * 24,
        "reason": None if age is not None and age <= 9 * 24 else "backup_older_than_9_days",
    }


def _database_report(config: Config, now: datetime) -> dict[str, Any]:
    required = required_schema_version()
    report: dict[str, Any] = {
        "path": str(config.db_path),
        "readable": False,
        "schema_version": 0,
        "required_schema_version": required,
        "schema_state": "missing",
        "integrity": None,
        "foreign_key_violations": None,
        "analysis": {"state": "unavailable", "reasons": ["database_unreadable"]},
        "daily_sync": {
            "ended_at": None,
            "status": None,
            "age_hours": None,
            "fresh": False,
            "reason": "successful_sync_missing",
        },
        "specialized_tables": {
            name: {
                "row_count": None,
                "parser_owner": False,
                "consumer": False,
            }
            for name in _OBSERVED_SPECIALIZED_TABLES
        },
    }
    if not config.db_path.is_file():
        return report
    try:
        schema = current_version(config.db_path)
        report["schema_version"] = schema
        report["schema_state"] = (
            "current" if schema == required else ("old" if schema < required else "new")
        )
        with readonly_connection(config.db_path) as conn:
            report["readable"] = True
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            foreign_keys = conn.execute("PRAGMA foreign_key_check").fetchall()
            report["integrity"] = integrity[0] if integrity else "missing"
            report["foreign_key_violations"] = len(foreign_keys)
            existing_tables = {
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            for table_name in _OBSERVED_SPECIALIZED_TABLES:
                if table_name in existing_tables:
                    row_count = conn.execute(
                        f'SELECT COUNT(*) FROM "{table_name}"'
                    ).fetchone()
                    report["specialized_tables"][table_name]["row_count"] = (
                        int(row_count[0]) if row_count is not None else 0
                    )
            if schema == required:
                freshness = snapshot_repo.snapshot_freshness(
                    conn,
                    algorithm_version=C.CURRENT_ALGORITHM_VERSION,
                    to_date=now.astimezone().date(),
                    include_daily=True,
                    include_activity=True,
                )
                report["analysis"] = {
                    "state": freshness["status"],
                    "reasons": list(freshness["reasons"]),
                    "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
                }
            row = conn.execute(
                "SELECT ended_at, status FROM sync_runs "
                "WHERE mode IN ('daily', 'api') AND status = 'success' "
                "AND ended_at IS NOT NULL "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row is not None:
                ended = _iso_datetime(row[0])
                age = _age_hours(ended, now)
                report["daily_sync"] = {
                    "ended_at": ended.isoformat() if ended is not None else str(row[0]),
                    "status": str(row[1]),
                    "age_hours": age,
                    "fresh": age is not None and age <= 36,
                    "reason": (
                        None
                        if age is not None and age <= 36
                        else "daily_sync_older_than_36_hours"
                    ),
                }
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    return report


def daily_sync_freshness(
    config: Config,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return the doctor daily/API success freshness contract."""

    resolved_now = (now or datetime.now(UTC)).astimezone(UTC)
    return dict(_database_report(config, resolved_now)["daily_sync"])


def latest_backup_freshness(
    config: Config,
    *,
    now: datetime | None = None,
    launch_agents_dir: Path | None = None,
) -> dict[str, Any]:
    """Find the latest complete pair using config/env and launchd ``--out``."""

    resolved_now = (now or datetime.now(UTC)).astimezone(UTC)
    label = "com.user.opentrainer.backup"
    directory = launch_agents_dir or Path.home() / "Library" / "LaunchAgents"
    job = _read_plist(directory / f"{label}.plist", label)
    return _latest_backup(config, job, resolved_now)


def collect_doctor_report(
    config: Config,
    *,
    launchd: bool,
    launch_agents_dir: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Collect JSON-safe diagnostics without mutating credentials, DB, or jobs."""

    resolved_now = (now or datetime.now(UTC)).astimezone(UTC)
    checks: dict[str, Any] = {}
    try:
        password_present = get_password(config.garmin_email) is not None
        checks["credentials"] = {
            "state": "present" if password_present else "missing",
            "error": None,
        }
    except (KeyringError, OSError) as exc:
        checks["credentials"] = {
            "state": "unavailable",
            "error": f"{type(exc).__name__}: {exc}",
        }

    checks["config"] = {
        "path": str(config.config_path),
        "readable": config.config_path.is_file()
        and os.access(config.config_path, os.R_OK),
    }
    checks["database"] = _database_report(config, resolved_now)
    build = load_build_manifest()
    checks["build"] = {
        "package_build_id": build["build_id"],
        "package_version": build["package_version"],
        "schema_head": build["schema_head"],
        "algorithm_versions": build["algorithm_versions"],
    }

    if launchd:
        directory = launch_agents_dir or Path.home() / "Library" / "LaunchAgents"
        jobs: dict[str, Any] = {}
        service_contracts = {"dashboard": {"port": "8000"}}
        for name in ("daily", "backup", "dashboard"):
            label = f"com.user.opentrainer.{name}"
            job = _read_plist(directory / f"{label}.plist", label)
            job.update(_launchctl_state(label))
            job["recovery_hint"] = (
                _LAUNCHD_PERMISSION_RECOVERY
                if job.get("plist_valid") and not job.get("loaded")
                else None
            )
            job["kind"] = "service" if name in service_contracts else "scheduled"
            program_value = job.get("program")
            if isinstance(program_value, str):
                program = Path(program_value)
                current_release, current_release_error = (
                    _is_current_release_program(program)
                )
                job["points_to_current_release"] = current_release
                if current_release:
                    job["runtime"] = _runtime_version(program)
                else:
                    job["runtime"] = {
                        "executable": False,
                        "version": None,
                        "build_id": None,
                        "error": current_release_error,
                    }
                job["config_matches"] = str(config.config_path) in (
                    job.get("program_arguments") or []
                )
            else:
                job["runtime"] = {
                    "executable": False,
                    "version": None,
                    "build_id": None,
                    "error": "program missing",
                }
                job["points_to_current_release"] = False
                job["config_matches"] = False
            if name in service_contracts:
                arguments = job.get("program_arguments")
                contract = service_contracts[name]
                address = _argument_value(arguments, "--address")
                port = _argument_value(arguments, "--port")
                job["service_contract"] = {
                    "address": address,
                    "port": port,
                    "loopback_only": address
                    in {"127.0.0.1", "localhost", "::1"},
                    "matches_expected_port": port == contract["port"],
                    "running": job.get("state") == "running",
                }
            jobs[name] = job
        checks["launchd"] = {
            "jobs": jobs,
            "backup": _latest_backup(config, jobs["backup"], resolved_now),
            "runtime_build_matches_package": all(
                job["runtime"].get("build_id") == build["build_id"]
                for job in jobs.values()
            ),
            "live_meta": probe_live_meta(str(build["build_id"])),
        }

    database = checks["database"]
    states = [
        checks["credentials"]["state"] == "present",
        checks["config"]["readable"],
        database["readable"],
        database["schema_state"] == "current",
        database["integrity"] == "ok",
        database["foreign_key_violations"] == 0,
        database["analysis"]["state"] == "current",
    ]
    if launchd:
        launch_report = checks["launchd"]
        scheduled_jobs = (
            launch_report["jobs"]["daily"],
            launch_report["jobs"]["backup"],
        )
        service_jobs = (launch_report["jobs"]["dashboard"],)
        states.extend(
            [
                all(
                    job["plist_valid"]
                    and job["loaded"]
                    and job["last_exit"] == 0
                    and job["runtime"]["executable"]
                    and job["points_to_current_release"]
                    and job["config_matches"]
                    for job in scheduled_jobs
                ),
                all(
                    job["plist_valid"]
                    and job["loaded"]
                    and job["runtime"]["executable"]
                    and job["points_to_current_release"]
                    and job["config_matches"]
                    and job["service_contract"]["loopback_only"]
                    and job["service_contract"]["matches_expected_port"]
                    and job["service_contract"]["running"]
                    for job in service_jobs
                ),
                database["daily_sync"]["fresh"],
                launch_report["backup"]["fresh"],
                launch_report["runtime_build_matches_package"],
                launch_report["live_meta"]["matches_package"] is True,
            ]
        )
    return {
        "status": "ok" if all(states) else "degraded",
        "checked_at": resolved_now.isoformat(),
        "process_executable": sys.executable,
        "checks": checks,
    }
