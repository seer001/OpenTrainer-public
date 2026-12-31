"""Read-only installation and data-health CLI implementation."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from opentrainer.config import Config
from opentrainer.db.migrate import current_version, required_schema_version


def is_protected_launchd_path(path: Path) -> bool:
    """Return whether macOS privacy controls commonly block a launch agent."""

    resolved = path.expanduser().resolve(strict=False)
    home = Path.home().resolve(strict=False)
    return any(
        resolved == root or root in resolved.parents
        for root in (home / "Documents", home / "Desktop", home / "Downloads")
    )


def launchd_job_status(label: str) -> tuple[bool, int | None, str]:
    """Return launch-agent loaded state and parsed last exit without mutation."""

    import os
    import re
    import subprocess
    import sys

    if sys.platform == "win32":  # pragma: no cover - exercised by the Windows CI job
        # os.getuid() does not exist on Windows, so the domain target below
        # cannot be built at all. Scheduling there is Task Scheduler's job and
        # is installed by its own script; this probe has nothing to report.
        return False, None, "launchd is macOS-only"

    target = f"gui/{os.getuid()}/{label}"
    try:
        result = subprocess.run(
            ["launchctl", "print", target],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return False, None, str(exc)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "launchctl print failed"
        return False, None, detail
    match = re.search(r"last exit (?:code|status)\s*=\s*(-?\d+)", result.stdout)
    last_exit = int(match.group(1)) if match is not None else None
    return True, last_exit, result.stdout


def doctor(
    cfg: Config,
    console: Console,
    *,
    launchd: bool,
    json_output: bool,
) -> None:
    """Read-only health check for credentials, schema, analysis, and install paths."""

    import os
    import re
    import sqlite3
    import sys

    from keyring.errors import KeyringError

    from opentrainer.analysis import constants as C
    from opentrainer.auth import get_password
    from opentrainer.db import analysis_snapshots as snapshot_repo
    from opentrainer.db.migrate import readonly_connection
    from opentrainer.db.quality import scan
    from opentrainer.sources.fit_reader import find_mount

    if json_output:
        import json

        from opentrainer.doctor import collect_doctor_report

        report = collect_doctor_report(cfg, launchd=launchd)
        console.print_json(json.dumps(report, ensure_ascii=False))
        raise typer.Exit(0 if report["status"] == "ok" else 1)

    ok = True
    try:
        password_present = get_password(cfg.garmin_email) is not None
    except (KeyringError, OSError) as exc:
        console.print(f"[red]x[/] Keychain check failed: {type(exc).__name__}: {exc}")
        ok = False
    else:
        if password_present:
            console.print("[green]ok[/] Keychain password present")
        else:
            console.print("[red]x[/] No Keychain password - run `init`")
            ok = False
    mount = find_mount(cfg.fit_mount_candidates)
    if mount:
        console.print(f"[green]ok[/] Watch mounted at {mount}")
    else:
        console.print("[yellow]...[/] Watch not mounted (OK for daily sync)")

    if not cfg.config_path.is_file() or not os.access(cfg.config_path, os.R_OK):
        console.print(f"[red]x[/] Config is not readable: {cfg.config_path}")
        ok = False
    else:
        console.print(f"[green]ok[/] Config readable: {cfg.config_path}")

    if launchd:
        launch_paths_ok = True
        launch_paths = {
            "runtime": Path(sys.executable),
            "config": cfg.config_path,
            "data": cfg.data_dir,
            "raw": cfg.raw_dir,
            "logs": cfg.log_dir,
        }
        for label, path in launch_paths.items():
            if is_protected_launchd_path(path):
                console.print(
                    f"[red]x[/] launchd {label} is inside a protected user folder: {path}"
                )
                ok = False
                launch_paths_ok = False
            else:
                console.print(f"[green]ok[/] launchd-safe {label}: {path}")
        if not os.access(sys.executable, os.X_OK):
            console.print(f"[red]x[/] Runtime is not executable: {sys.executable}")
            ok = False
            launch_paths_ok = False
        if launch_paths_ok:
            for job in ("daily", "backup"):
                label = f"com.user.opentrainer.{job}"
                loaded, last_exit, detail = launchd_job_status(label)
                if not loaded:
                    console.print(
                        f"[red]x[/] launchd {job} not loaded: {detail}; "
                        "enable every opentrainer item in macOS Login Items & "
                        "Extensions, then run scripts/install.sh --repair-jobs"
                    )
                    ok = False
                elif last_exit is None:
                    console.print(
                        f"[red]x[/] launchd {job} loaded but last exit status is unavailable"
                    )
                    ok = False
                elif last_exit != 0:
                    console.print(f"[red]x[/] launchd {job} loaded (last_exit={last_exit})")
                    ok = False
                else:
                    console.print(f"[green]ok[/] launchd {job} loaded (last_exit=0)")
            for job in ("dashboard",):
                label = f"com.user.opentrainer.{job}"
                loaded, last_exit, detail = launchd_job_status(label)
                state_match = re.search(
                    r"^\s*state\s*=\s*(\S+)",
                    detail,
                    re.MULTILINE,
                )
                state = state_match.group(1) if state_match is not None else None
                if not loaded:
                    console.print(
                        f"[red]x[/] launchd {job} not loaded: {detail}; "
                        "enable every opentrainer item in macOS Login Items & "
                        "Extensions, then run scripts/install.sh --repair-jobs"
                    )
                    ok = False
                elif state != "running":
                    console.print(
                        f"[red]x[/] launchd {job} is not running "
                        f"(state={state}, last_exit={last_exit})"
                    )
                    ok = False
                else:
                    console.print(f"[green]ok[/] launchd {job} running")
            from opentrainer.build import load_build_manifest
            from opentrainer.doctor import (
                daily_sync_freshness,
                latest_backup_freshness,
                probe_live_meta,
            )

            daily = daily_sync_freshness(cfg)
            if daily["fresh"]:
                console.print(
                    "[green]ok[/] daily/API success is fresh: "
                    f"{daily['ended_at']}"
                )
            else:
                console.print(
                    "[red]x[/] daily/API success freshness: "
                    f"{daily['reason']}"
                )
                ok = False

            backup = latest_backup_freshness(cfg)
            if backup["fresh"]:
                console.print(
                    "[green]ok[/] paired backup is fresh: "
                    f"{backup['latest_manifest']}"
                )
            else:
                console.print(
                    "[red]x[/] paired backup freshness: "
                    f"{backup['reason']}"
                )
                ok = False

            package_build_id = str(load_build_manifest()["build_id"])
            live_meta = probe_live_meta(package_build_id)
            if live_meta["matches_package"] is True:
                console.print(
                    "[green]ok[/] live /meta build matches package: "
                    f"{package_build_id}"
                )
            else:
                console.print(
                    "[red]x[/] live /meta build check: "
                    f"{live_meta['state']} ({live_meta['reason']})"
                )
                ok = False

    if cfg.db_path.exists():
        try:
            schema = current_version(cfg.db_path)
            required = required_schema_version()
            if schema < required:
                console.print(
                    "[red]x[/] schema upgrade required "
                    f"(current={schema}, required={required}); "
                    "run `opentrainer db upgrade --dry-run`"
                )
                ok = False
            else:
                console.print(f"[green]ok[/] Schema current: v{schema}")
            with readonly_connection(cfg.db_path) as conn:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()
                foreign_keys = conn.execute("PRAGMA foreign_key_check").fetchall()
                if integrity != ("ok",):
                    console.print(f"[red]x[/] SQLite integrity check failed: {integrity}")
                    ok = False
                elif foreign_keys:
                    console.print(
                        f"[red]x[/] SQLite foreign-key violations: {len(foreign_keys)}"
                    )
                    ok = False
                else:
                    console.print("[green]ok[/] SQLite integrity/foreign keys")

                if schema >= required:
                    freshness = snapshot_repo.snapshot_freshness(
                        conn,
                        algorithm_version=C.CURRENT_ALGORITHM_VERSION,
                        to_date=date.today(),
                        include_daily=True,
                        include_activity=True,
                    )
                    if freshness["status"] == "current":
                        console.print(
                            "[green]ok[/] Analysis current through "
                            f"{freshness['latest_snapshot_date']}"
                        )
                    else:
                        console.print(
                            "[red]x[/] Analysis not current: "
                            + ", ".join(freshness["reasons"])
                        )
                        ok = False
                    findings = scan(conn)
                    if findings:
                        table = Table(title="Data quality findings")
                        table.add_column("Check")
                        table.add_column("Count", justify="right")
                        table.add_column("Detail")
                        for finding in findings:
                            table.add_row(
                                finding.check,
                                str(finding.count),
                                finding.detail,
                            )
                        console.print(table)
                    else:
                        console.print("[green]ok[/] No data-quality findings")
        except (OSError, RuntimeError, sqlite3.Error) as exc:
            console.print(f"[red]x[/] Database read-only checks failed: {exc}")
            ok = False
    else:
        console.print("[red]x[/] No DB yet - run `init` before enabling launchd")
        ok = False
    raise typer.Exit(0 if ok else 1)


__all__ = ["doctor", "is_protected_launchd_path", "launchd_job_status"]
