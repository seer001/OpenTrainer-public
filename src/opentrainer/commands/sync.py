"""Durable sync CLI command implementations."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, Literal

import typer
from rich.console import Console

from opentrainer.config import Config

Notifier = Callable[[str, str], None]


def _detach_kwargs() -> dict[str, Any]:
    """Popen arguments that outlive the parent shell on this platform.

    ``start_new_session`` is ``setsid()``: Windows accepts the argument and
    silently ignores it, so a worker spawned there would still die with its
    console. The Windows equivalent is a detached process in its own group.
    """

    import subprocess
    import sys

    if sys.platform == "win32":  # pragma: no cover - exercised by the Windows CI job
        return {
            "creationflags": subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
        }
    return {"start_new_session": True}


def run_durable_sync(
    cfg: Config,
    console: Console,
    operation: Literal["daily", "streams", "zones", "lt", "rr"],
    *,
    require_schema: Callable[[Config], None],
    notifier: Notifier,
    ensure_private_dir: Callable[[Path], None],
    set_private_mode: Callable[[Path, int], None],
    limit: int = 50,
    since: date | None = None,
    through: date | None = None,
    sleep_seconds: float = 0.5,
    detach: bool = False,
) -> None:
    """Submit first, then follow the shared durable orchestrator to a terminal state."""

    from opentrainer.api.schemas.sync_jobs import SyncJobSubmitRequest
    from opentrainer.api.services.sync import (
        execute_durable_sync_job,
        submit_durable_sync_job,
    )
    from opentrainer.sources.garmin_api import GarminAPI

    require_schema(cfg)
    api = None
    if not detach:
        try:
            api = GarminAPI.login(
                cfg.garmin_email,
                prompt_mfa=lambda: typer.prompt("Garmin MFA code", hide_input=False),
            )
        except Exception as exc:
            notifier("Garmin sync failed", str(exc))
            console.print(f"[red]x[/] {exc}")
            raise typer.Exit(code=1) from exc

    payload = SyncJobSubmitRequest(
        operation=operation,
        limit=limit,
        sleep_seconds=sleep_seconds,
        from_date=since,
        through=through,
    )
    try:
        job = submit_durable_sync_job(cfg, payload, submitted_by="cli")
    except Exception as exc:
        console.print(f"[red]x[/] failed to submit durable sync job: {exc}")
        raise typer.Exit(code=1) from exc
    job_id = int(job["id"])
    console.print(f"[green]queued[/] sync job {job_id} ({operation})")
    if detach:
        import subprocess
        import sys

        # pip installs the console script as `opentrainer.exe` on Windows;
        # with_name("opentrainer") looks for an extensionless file that is
        # never created there.
        script = "opentrainer.exe" if sys.platform == "win32" else "opentrainer"
        executable = Path(sys.executable).with_name(script)
        if not executable.is_file():
            console.print(f"[red]x[/] durable worker executable is missing: {executable}")
            raise typer.Exit(code=1)
        ensure_private_dir(cfg.log_dir)
        log_path = cfg.log_dir / f"sync-job-{job_id}.log"
        with log_path.open("a", encoding="utf-8") as log:
            set_private_mode(log_path, 0o600)
            try:
                worker = subprocess.Popen(
                    [
                        str(executable),
                        "--config",
                        str(cfg.config_path),
                        "sync",
                        "run-job",
                        str(job_id),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                    **_detach_kwargs(),
                )
            except OSError as exc:
                console.print(
                    f"[red]x[/] failed to start durable worker for job {job_id}: {exc}"
                )
                raise typer.Exit(code=1) from exc
        console.print(f"job {job_id} worker pid={worker.pid}; log={log_path}")
        return

    assert api is not None
    try:
        final = execute_durable_sync_job(cfg, job_id, api_override=api)
    except Exception as exc:
        notifier("Garmin sync failed", str(exc))
        console.print(f"[red]x[/] sync job {job_id} execution failed: {exc}")
        raise typer.Exit(code=1) from exc

    status = str(final["status"])
    item_results = [
        item.get("result")
        for item in final.get("items", [])
        if isinstance(item.get("result"), dict)
    ]
    item_count = sum(
        int(result.get("items", 0))
        for result in item_results
        if isinstance(result, dict)
    )
    errors = [
        str(item.get("error_message") or item.get("error_code"))
        for item in final.get("items", [])
        if item.get("error_message") or item.get("error_code")
    ]
    if status == "success":
        console.print(f"[green]ok[/] sync job {job_id} succeeded ({item_count} item(s))")
        return

    marker = "[yellow]partial[/]" if status == "partial" else "[red]x[/]"
    console.print(f"{marker} sync job {job_id} ended as {status} ({item_count} item(s))")
    for error in errors:
        console.print(f"[yellow]warning[/] {error}")
    joined = "; ".join(errors) or str(final.get("error_message") or status)
    if "analysis rebuild failed" in joined.lower():
        notifier("Analysis rebuild failed after Garmin sync", joined)
    elif status != "partial":
        notifier("Garmin sync failed", joined)
    raise typer.Exit(code=1)


def run_submitted_job(
    cfg: Config,
    console: Console,
    *,
    job_id: int,
    require_schema: Callable[[Config], None],
) -> None:
    """Execute one already-submitted durable job."""

    from opentrainer.api.services.sync import execute_durable_sync_job

    require_schema(cfg)
    try:
        final = execute_durable_sync_job(cfg, job_id)
    except Exception as exc:
        console.print(f"[red]x[/] sync job {job_id} execution failed: {exc}")
        raise typer.Exit(code=1) from exc
    status = str(final["status"])
    completed = int(final.get("completed_items", 0))
    failed = int(final.get("failed_items", 0))
    marker = "[green]ok[/]" if status == "success" else "[red]x[/]"
    console.print(
        f"{marker} sync job {job_id} ended as {status}; "
        f"completed={completed}, failed={failed}"
    )
    raise typer.Exit(0 if status == "success" else 1)


def sync_fit(
    cfg: Config,
    console: Console,
    *,
    require_schema: Callable[[Config], None],
    maintenance_action: Callable[..., Any],
) -> None:
    """Import FIT files from a USB-connected watch."""

    from opentrainer.sources.fit_reader import find_mount
    from opentrainer.sync.fit_import import run_fit_import

    require_schema(cfg)
    mount = find_mount(cfg.fit_mount_candidates)
    if mount is None:
        console.print(f"[red]No watch mounted.[/] Tried: {cfg.fit_mount_candidates}")
        raise typer.Exit(code=1)
    console.print(f"Found mount: {mount}")
    imported = maintenance_action(
        cfg,
        lambda: run_fit_import(db_path=cfg.db_path, raw_dir=cfg.raw_dir, mount=mount),
    )
    console.print(f"[green]ok[/] imported {imported} FIT files")


def sync_backfill_ftp(
    cfg: Config,
    console: Console,
    *,
    require_schema: Callable[[Config], None],
    maintenance_action: Callable[..., Any],
    notifier: Notifier,
) -> None:
    """Compute cycling FTP from ride power and recompute power-based TSS."""

    from opentrainer.sync.backfill_ftp import run_backfill

    require_schema(cfg)
    try:
        count = maintenance_action(cfg, lambda: run_backfill(db_path=cfg.db_path))
        console.print(f"[green]ok[/] computed cycling FTP for {count} rides")
    except Exception as exc:
        notifier("Garmin FTP backfill failed", str(exc))
        console.print(f"[red]x[/] {exc}")
        raise typer.Exit(code=1) from exc


__all__ = [
    "run_durable_sync",
    "run_submitted_job",
    "sync_backfill_ftp",
    "sync_fit",
]
