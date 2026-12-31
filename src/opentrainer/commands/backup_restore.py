"""Backup, restore, and database-upgrade CLI implementations."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path

import typer
from rich.console import Console

from opentrainer.config import Config


def db_upgrade(
    cfg: Config,
    console: Console,
    *,
    dry_run: bool,
    rebuild: bool,
    backup_dir: Path | None,
    as_of: str | None,
) -> None:
    """Create a paired backup, rehearse migration/rebuild, and optionally cut over."""

    from opentrainer.db.upgrade import upgrade_database

    if dry_run == rebuild:
        raise typer.BadParameter("Choose exactly one of --dry-run or --rebuild")
    try:
        resolved_as_of = date.fromisoformat(as_of) if as_of else date.today()
    except ValueError as exc:
        raise typer.BadParameter("--as-of must be an ISO date (YYYY-MM-DD)") from exc
    destination = backup_dir or cfg.data_dir / "backups"
    try:
        report = upgrade_database(
            cfg,
            backup_dir=destination,
            dry_run=dry_run,
            rebuild=rebuild,
            as_of=resolved_as_of,
        )
    except Exception as exc:
        console.print(f"[red]x[/] database upgrade failed: {exc}")
        raise typer.Exit(code=1) from exc

    rehearsal = report.rehearsal
    console.print(f"[green]ok[/] DB backup: {report.backup.db_path}")
    console.print(f"[green]ok[/] raw backup: {report.backup.raw_path}")
    console.print(f"[green]ok[/] manifest: {report.backup.manifest_path}")
    console.print(f"schema rehearsal: v{rehearsal.schema_before} -> v{rehearsal.schema_after}")
    console.print(
        "validation: "
        f"integrity={rehearsal.integrity_check}, "
        f"foreign_key_violations={len(rehearsal.foreign_key_violations)}"
    )
    for table in sorted(set(rehearsal.source_counts) | set(rehearsal.candidate_counts)):
        console.print(
            f"{table}: {rehearsal.source_counts.get(table, 0)} -> "
            f"{rehearsal.candidate_counts.get(table, 0)}"
        )
    console.print(
        "rebuild: "
        f"{rehearsal.rebuild.activity_count} activity rows, "
        f"{rehearsal.rebuild.daily_count} daily rows"
    )
    console.print(f"analysis freshness: {rehearsal.freshness['status']}")
    console.print(
        f"latest snapshot: {rehearsal.freshness.get('latest_snapshot_date') or 'none'}"
    )
    console.print(f"rollback smoke: {'ok' if rehearsal.rollback_smoke else 'failed'}")
    console.print(
        "API smoke: "
        f"health={rehearsal.api_smoke.get('health', 'unknown')}, "
        f"dashboard={rehearsal.api_smoke.get('dashboard', 'unknown')}"
    )
    if report.dry_run:
        console.print(
            f"[green]ok[/] target unchanged at schema v{report.schema_after}; "
            "run again with --rebuild only after reviewing this report"
        )
    else:
        console.print(
            f"[green]ok[/] verified candidate cut over: "
            f"schema v{report.schema_before} -> v{report.schema_after}"
        )


def db_restore(
    cfg: Config,
    console: Console,
    *,
    manifest: Path,
    dry_run: bool,
    apply: bool,
    confirm: str | None,
    backup_dir: Path | None,
) -> None:
    """Verify or apply a manifest-selected DB/raw restoration."""

    from opentrainer.db.restore import restore_from_manifest

    if dry_run == apply:
        raise typer.BadParameter("Choose exactly one of --dry-run or --apply")
    destination = backup_dir or cfg.data_dir / "backups"
    try:
        report = restore_from_manifest(
            cfg,
            manifest,
            dry_run=dry_run,
            apply=apply,
            confirm=confirm,
            safety_backup_dir=destination,
        )
    except Exception as exc:
        console.print(f"[red]x[/] restore failed: {exc}")
        raise typer.Exit(code=1) from exc

    verified = report.verification
    console.print(
        f"[green]ok[/] verified backup {verified.timestamp}: "
        f"schema v{verified.schema_version}, {verified.raw_member_count} raw members"
    )
    if report.applied:
        assert report.safety_backup is not None
        console.print(
            f"[green]ok[/] pre-restore safety backup: "
            f"{report.safety_backup.manifest_path}"
        )
        console.print("[green]ok[/] verified DB/raw pair restored")
    else:
        console.print("[green]ok[/] dry-run complete; configured DB/raw unchanged")


def rotate_backups(out_dir: Path, keep: int) -> list[Path]:
    """Delete complete DB/raw/manifest sets beyond the newest ``keep``."""

    removed: list[Path] = []
    complete: list[tuple[str, tuple[Path, Path, Path]]] = []
    for manifest in out_dir.glob("manifest-*.json"):
        stamp = manifest.name.removeprefix("manifest-").removesuffix(".json")
        partners = (
            out_dir / f"tracker-{stamp}.db",
            out_dir / f"raw-{stamp}.tar.gz",
            manifest,
        )
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            declared_db = payload["db"]["name"]
            declared_raw = payload["raw"]["name"]
        except (OSError, KeyError, TypeError, json.JSONDecodeError):
            continue
        if (
            declared_db == partners[0].name
            and declared_raw == partners[1].name
            and all(path.is_file() for path in partners)
        ):
            complete.append((stamp, partners))
    complete.sort(key=lambda item: item[0])
    for _stamp, partners in complete[: max(len(complete) - keep, 0)]:
        for path in partners:
            path.unlink()
            removed.append(path)
        # Opening the backup database to validate it leaves empty -wal/-shm
        # sidecars beside it. They are not in the manifest, so rotation used to
        # walk past them and a weekly backup left two orphans behind every time
        # it rotated — for ever. They belong to the set being deleted, so they
        # go with it.
        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{partners[0]}{suffix}")
            if sidecar.is_file():
                sidecar.unlink()
                removed.append(sidecar)
    return removed


def backup(
    cfg: Config,
    console: Console,
    *,
    out_dir: Path | None,
    keep: int | None,
    ensure_private_dir: Callable[[Path], None],
) -> None:
    """Snapshot DB and raw directory, then rotate complete sets together.

    ``out_dir`` and ``keep`` default to the configured backup location and
    retention. Before, ``--out`` defaulted to a hard-coded ``~/Backups``, so a
    ``backup_dir`` set in config.toml was honoured when *looking* for backups
    but silently ignored when *writing* one.
    """

    from opentrainer.db.coordination import maintenance_lock
    from opentrainer.db.restore import resolve_backup_directory, stored_backup_preference
    from opentrainer.db.upgrade import create_paired_backup

    if out_dir is None:
        out_dir, source = resolve_backup_directory(cfg)
        console.print(f"[dim]backup directory: {out_dir} (來源：{source})[/]")
    if keep is None:
        _stored_dir, stored_keep = stored_backup_preference(cfg)
        keep = stored_keep or 8

    ensure_private_dir(out_dir)
    with maintenance_lock(cfg.db_path):
        pair = create_paired_backup(cfg, out_dir)
    console.print(f"[green]ok[/] DB -> {pair.db_path}")
    console.print(f"[green]ok[/] raw/ -> {pair.raw_path}")
    console.print(f"[green]ok[/] manifest -> {pair.manifest_path}")
    for path in rotate_backups(out_dir, keep):
        console.print(f"[yellow]rm[/] {path.name}")


def backup_verify(
    console: Console,
    *,
    out_dir: Path,
    latest: bool,
    all_backups: bool,
    restore_smoke: bool,
) -> None:
    """Verify manifest checksums, SQLite/FKs/counts, and raw tar safety."""

    from opentrainer.db.restore import backup_manifests, verify_backup_manifest

    if latest == all_backups:
        raise typer.BadParameter("Choose exactly one of --latest or --all")
    try:
        manifests = backup_manifests(out_dir, latest=latest)
        for manifest in manifests:
            verified = verify_backup_manifest(manifest, restore_smoke=restore_smoke)
            console.print(
                f"[green]ok[/] {verified.timestamp}: schema v"
                f"{verified.schema_version}, {verified.raw_member_count} raw members"
            )
    except Exception as exc:
        console.print(f"[red]x[/] backup verification failed: {exc}")
        raise typer.Exit(code=1) from exc
    console.print(f"[green]ok[/] verified {len(manifests)} complete backup pair(s)")


__all__ = [
    "backup",
    "backup_verify",
    "db_restore",
    "db_upgrade",
    "rotate_backups",
]
