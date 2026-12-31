"""Archive v2 CLI command implementations."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import typer
from rich.console import Console

from opentrainer.config import Config
from opentrainer.db.migrate import require_current_schema


def archive_reindex(
    cfg: Config,
    console: Console,
    *,
    dry_run: bool,
    apply: bool,
    require_schema: Callable[[Config], None],
    maintenance_action: Callable[..., Any],
    legacy_roots: tuple[Path, ...] = (),
) -> None:
    """Migrate legacy raw paths into the content-addressed Archive v2 layout."""

    from opentrainer.archive.reindex import reindex_raw_files

    if dry_run == apply:
        raise typer.BadParameter("Choose exactly one of --dry-run or --apply")
    require_schema(cfg)
    try:
        if apply:
            report = maintenance_action(
                cfg,
                lambda: reindex_raw_files(
                    cfg.db_path,
                    cfg.raw_dir,
                    apply=True,
                    legacy_roots=legacy_roots,
                ),
                ensure_analysis=False,
            )
        else:
            report = reindex_raw_files(
                cfg.db_path,
                cfg.raw_dir,
                apply=False,
                legacy_roots=legacy_roots,
            )
    except Exception as exc:
        console.print(f"[red]x[/] archive reindex failed: {exc}")
        raise typer.Exit(code=1) from exc

    mode = "dry-run" if report.dry_run else "applied"
    console.print(
        f"[green]ok[/] archive reindex {mode}: {len(report.items)} item(s), "
        f"{report.reused_count} reused, "
        f"{report.hardlink_or_copy_count} materialized"
    )
    for warning in report.warnings:
        console.print(f"[yellow]warning[/] {warning}")
    for error in report.errors:
        console.print(f"[red]x[/] {error}")
    if report.errors:
        raise typer.Exit(code=1)


def archive_verify(
    cfg: Config,
    console: Console,
    *,
    domain: str | None,
    require_schema: Callable[[Config], None],
) -> None:
    """Verify blob hashes, safe paths, parse state, provenance, and coverage."""

    from opentrainer.archive.verify import verify_archive

    require_schema(cfg)
    try:
        report = verify_archive(cfg.db_path, cfg.raw_dir, domain=domain)
    except Exception as exc:
        console.print(f"[red]x[/] archive verification failed: {exc}")
        raise typer.Exit(code=1) from exc

    state = "[green]ok[/]" if report.valid else "[red]x[/]"
    console.print(
        f"{state} archive: {report.blob_count} blob(s), "
        f"{report.capture_count} capture(s), "
        f"{report.verified_bytes} verified byte(s)"
    )
    for coverage_domain, states in report.coverage.items():
        detail = ", ".join(f"{name}={count}" for name, count in states.items())
        console.print(f"{coverage_domain}: {detail}")
    for issue in report.issues:
        marker = "[red]x[/]" if issue.severity == "error" else "[yellow]warning[/]"
        context = f" [{issue.domain}]" if issue.domain else ""
        console.print(f"{marker}{context} {issue.code}: {issue.message}")
    raise typer.Exit(0 if report.valid else 1)


def archive_seed_legacy(
    cfg: Config,
    console: Console,
    *,
    apply: bool,
    require_schema: Callable[[Config], None],
    maintenance_action: Callable[..., Any],
) -> None:
    """Capture the one-time canonical seed for rows lacking original payloads."""

    from opentrainer.archive.replay import capture_legacy_db_seed

    if not apply:
        console.print(
            "[red]x[/] Refusing to write a legacy seed without explicit `--apply`."
        )
        raise typer.Exit(code=2)
    require_schema(cfg)
    try:
        capture = maintenance_action(
            cfg,
            lambda: capture_legacy_db_seed(cfg.db_path, cfg.raw_dir),
            ensure_analysis=False,
        )
    except Exception as exc:
        console.print(f"[red]x[/] legacy seed capture failed: {exc}")
        raise typer.Exit(code=1) from exc
    console.print(
        f"[green]ok[/] legacy DB seed capture={capture.id} "
        f"sha256={capture.sha256}"
    )


def archive_replay(
    cfg: Config,
    console: Console,
    *,
    target_db: Path,
    as_of: str | None,
    require_schema: Callable[[Config], None],
    secure_sqlite_files: Callable[[Path], None],
) -> None:
    """Rebuild an empty DB and reconcile rows, keys, coverage, and aggregates."""

    from opentrainer.archive.replay import replay_archive
    from opentrainer.db.coordination import maintenance_lock

    require_schema(cfg)
    if target_db.resolve(strict=False) == cfg.db_path.resolve(strict=False):
        raise typer.BadParameter("--target-db must not be the configured database")
    try:
        resolved_as_of = date.fromisoformat(as_of) if as_of else date.today()
    except ValueError as exc:
        raise typer.BadParameter("--as-of must be an ISO date (YYYY-MM-DD)") from exc
    target_db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with maintenance_lock(cfg.db_path):
            require_current_schema(cfg.db_path)
            report = replay_archive(
                cfg.db_path,
                cfg.raw_dir,
                target_db,
                source_config=cfg,
                as_of=resolved_as_of,
            )
    except Exception as exc:
        console.print(f"[red]x[/] archive replay failed: {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        f"{'[green]ok[/]' if report.success else '[red]x[/]'} "
        f"replay schema v{report.schema_version}: "
        f"{report.captures_replayed} capture(s), "
        f"{report.local_events_replayed} local event(s)"
    )
    console.print(
        f"legacy seed: {report.seed_capture_id or 'none'}; "
        f"analysis rebuilt: {'yes' if report.analysis_rebuilt else 'no'}"
    )
    mismatched_tables = [
        item.table
        for item in report.table_comparisons
        if not item.content_match or item.natural_keys_match is False
    ]
    mismatched_aggregates = [
        item.name for item in report.aggregate_comparisons if not item.matched
    ]
    if mismatched_tables:
        console.print("[red]x[/] table mismatch: " + ", ".join(mismatched_tables))
    if mismatched_aggregates:
        console.print("[red]x[/] aggregate mismatch: " + ", ".join(mismatched_aggregates))
    if report.blocked_domains:
        console.print("[red]x[/] blocked domains: " + ", ".join(report.blocked_domains))
    if report.success:
        secure_sqlite_files(target_db)
    raise typer.Exit(0 if report.success else 1)


__all__ = [
    "archive_reindex",
    "archive_replay",
    "archive_seed_legacy",
    "archive_verify",
]
