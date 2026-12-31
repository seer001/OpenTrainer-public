"""CLI entrypoint (Typer)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any, Literal

import typer
from rich.console import Console
from rich.table import Table

from opentrainer.auth import set_password
from opentrainer.build import load_build_manifest, package_version
from opentrainer.config import Config, load_config
from opentrainer.db.migrate import (
    SchemaVersionMismatch,
    apply_migrations,
    current_version,
    require_current_schema,
    required_schema_version,
)
from opentrainer.demo import DEMO_SEED
from opentrainer.notify import notify

app = typer.Typer(help="Garmin local tracker.")
sync_app = typer.Typer(help="Sync commands.")
analysis_app = typer.Typer(help="Derived analysis commands.")
db_app = typer.Typer(help="Explicit database maintenance commands.")
auth_app = typer.Typer(help="Inspect or clear locally stored Garmin credentials.")
archive_app = typer.Typer(help="Archive v2 indexing, verification, and replay.")
knowledge_app = typer.Typer(
    help="Training-science evidence behind the planning parameters (offline, read-only)."
)
app.add_typer(sync_app, name="sync")
app.add_typer(analysis_app, name="analysis")
app.add_typer(db_app, name="db")
app.add_typer(auth_app, name="auth")
app.add_typer(archive_app, name="archive")
app.add_typer(knowledge_app, name="knowledge")

console = Console()

_state: dict = {"config": None, "config_path": None}


def _version_callback(value: bool) -> None:
    if value:
        build_id = load_build_manifest()["build_id"]
        console.print(f"opentrainer {package_version()} build={build_id}")
        raise typer.Exit()


def _set_private_mode(path: Path, mode: int) -> None:
    """Apply a POSIX privacy mode without pretending chmod models Windows ACLs."""
    import os

    if os.name == "posix":
        path.chmod(mode)


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    # mkdir's mode is filtered by umask and does not repair an existing dir.
    _set_private_mode(path, 0o700)


def _secure_sqlite_files(db_path: Path) -> None:
    """Secure the DB and any exact SQLite sidecars; never walk the data tree."""
    for path in (
        db_path,
        Path(f"{db_path}-wal"),
        Path(f"{db_path}-shm"),
        Path(f"{db_path}-journal"),
    ):
        if path.exists():
            _set_private_mode(path, 0o600)


def _config() -> Config:
    if _state.get("config") is None:
        path = _state.get("config_path") or Path("config.toml")
        _state["config"] = load_config(path)
    return _state["config"]


def _require_schema_or_exit(cfg: Config) -> None:
    try:
        require_current_schema(cfg.db_path)
    except SchemaVersionMismatch as exc:
        console.print(f"[red]x[/] {exc}")
        raise typer.Exit(code=1) from exc


def _run_maintenance_action(
    cfg: Config,
    action: Callable[[], Any],
    *,
    ensure_analysis: bool = True,
) -> Any:
    """Run a source writer and its analysis publish under one process lock."""

    from opentrainer.analysis.rebuild import ensure_analysis_current
    from opentrainer.db.coordination import maintenance_lock

    with maintenance_lock(cfg.db_path):
        require_current_schema(cfg.db_path)
        result = action()
        if ensure_analysis:
            ensure_analysis_current(cfg, as_of=date.today())
        return result


@app.callback()
def main(
    config: Path = typer.Option(  # noqa: B008
        Path("config.toml"), "--config", "-c", help="Path to config.toml"
    ),
    _version: bool = typer.Option(  # noqa: B008
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the installed package version and exit.",
    ),
) -> None:
    if _state.get("config_path") != config:
        _state["config"] = None
    _state["config_path"] = config


@knowledge_app.command("search")
def knowledge_search(
    query: str | None = typer.Argument(None, help="Substring over citation, claim, topics"),
    topic: str | None = typer.Option(None, "--topic", help="Filter by topic"),
    sport: str | None = typer.Option(None, "--sport", help="Filter by sport (includes 'any')"),
    strength: str | None = typer.Option(
        None, "--strength", help="strong|moderate|limited|emerging"
    ),
    since: int | None = typer.Option(None, "--since", help="Only entries from this year onward"),
    full: bool = typer.Option(False, "--full", help="Print each entry in full"),
) -> None:
    """Search the evidence corpus."""
    from opentrainer.commands.knowledge import search as run_search

    run_search(console, query, topic=topic, sport=sport, strength=strength,
               since=since, full=full)


@knowledge_app.command("coverage")
def knowledge_coverage() -> None:
    """Entries per topic, thinnest first, including topics with nothing in them."""
    from opentrainer.commands.knowledge import coverage as run_coverage

    run_coverage(console)


@knowledge_app.command("conflicts")
def knowledge_conflicts() -> None:
    """Recorded disagreements between entries."""
    from opentrainer.commands.knowledge import conflicts as run_conflicts

    run_conflicts(console)


@knowledge_app.command("summary")
def knowledge_summary() -> None:
    """Corpus size, coverage, thin topics, and what is held for reference."""
    from opentrainer.commands.knowledge import summary as run_summary

    run_summary(console)


@knowledge_app.command("export")
def knowledge_export(
    vault: Path = typer.Option(  # noqa: B008
        ...,
        "--vault",
        help="Directory to write the generated note tree into (created if absent)",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="List what would be written without touching the filesystem"
    ),
) -> None:
    """Export the evidence corpus as a linked Markdown note tree.

    The repo stays the source of truth; the notes are a generated view and are
    overwritten on every run.
    """
    from opentrainer.commands.knowledge import export as run_export

    run_export(console, vault, dry_run=dry_run)


@knowledge_app.command("why")
def knowledge_why(
    parameter: str = typer.Argument(..., help="e.g. TaperPolicy, injury, philosophy.polarized"),
) -> None:
    """Show the evidence a parameter or module rests on."""
    from opentrainer.commands.knowledge import why as run_why

    run_why(console, parameter)


@app.command()
def init() -> None:
    """First-time setup: apply schema, store password in Keychain."""
    cfg = _config()
    # Only touch the configured roots themselves. Existing files beneath them
    # remain user-owned and are not recursively chmodded.
    for directory in dict.fromkeys((cfg.data_dir, cfg.db_path.parent, cfg.raw_dir, cfg.log_dir)):
        _ensure_private_dir(directory)
    if cfg.db_path.exists() and cfg.db_path.stat().st_size > 0:
        current = current_version(cfg.db_path)
        required = required_schema_version()
        if current < required:
            console.print(
                "[red]x[/] existing database requires explicit schema upgrade "
                f"(current={current}, required={required}); run `opentrainer db upgrade`"
            )
            raise typer.Exit(code=1)
    version = apply_migrations(cfg.db_path)
    _secure_sqlite_files(cfg.db_path)
    console.print(f"[green]ok[/] DB ready at {cfg.db_path} (schema v{version})")

    pw = typer.prompt(f"Garmin password for {cfg.garmin_email}", hide_input=True)
    set_password(cfg.garmin_email, pw)
    console.print("[green]ok[/] Password stored in macOS Keychain")


@auth_app.command("status")
def auth_status() -> None:
    """Show non-secret credential-store state and privacy permissions."""
    from opentrainer.commands.auth import auth_status as run_auth_status

    run_auth_status(_config(), console)


@auth_app.command("logout")
def auth_logout(
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Required confirmation to remove the Keychain password and cached tokens",
    ),
) -> None:
    """Revoke this app's local Garmin session by clearing credentials."""
    from opentrainer.commands.auth import auth_logout as run_auth_logout

    run_auth_logout(_config(), console, yes=yes)


@db_app.command("upgrade")
def db_upgrade(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Back up and rehearse on copies; never replace the configured database",
    ),
    rebuild: bool = typer.Option(
        False,
        "--rebuild",
        help="Approve verified candidate rebuild and atomic cutover",
    ),
    backup_dir: Path | None = typer.Option(  # noqa: B008
        None,
        "--backup-dir",
        help="Private paired-backup directory (default: DATA_DIR/backups)",
    ),
    as_of: str | None = typer.Option(
        None,
        "--as-of",
        help="Local analysis horizon (ISO date; default: today)",
    ),
) -> None:
    """Create a paired backup, rehearse migration/rebuild, and optionally cut over."""
    from opentrainer.commands.backup_restore import db_upgrade as run_db_upgrade

    run_db_upgrade(
        _config(),
        console,
        dry_run=dry_run,
        rebuild=rebuild,
        backup_dir=backup_dir,
        as_of=as_of,
    )


@db_app.command("restore")
def db_restore(
    manifest: Path = typer.Option(  # noqa: B008
        ...,
        "--manifest",
        exists=True,
        dir_okay=False,
        readable=True,
        help="Paired-backup manifest to validate and restore",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Verify the pair and perform a disposable restore smoke only",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Create a safety backup and atomically switch to the verified pair",
    ),
    confirm: str | None = typer.Option(
        None,
        "--confirm",
        help="Required manifest timestamp for --apply",
    ),
    backup_dir: Path | None = typer.Option(  # noqa: B008
        None,
        "--backup-dir",
        help="Directory for the mandatory pre-restore safety backup",
    ),
) -> None:
    """Verify or apply a manifest-selected DB/raw restoration."""
    from opentrainer.commands.backup_restore import db_restore as run_db_restore

    run_db_restore(
        _config(),
        console,
        manifest=manifest,
        dry_run=dry_run,
        apply=apply,
        confirm=confirm,
        backup_dir=backup_dir,
    )


@db_app.command("repair-cadence")
def db_repair_cadence(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Report raw-backed and heuristic candidates without changing data",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Create a paired backup and apply raw-backed cadence-only changes",
    ),
    confirm: str | None = typer.Option(
        None,
        "--confirm",
        help="Required acknowledgement token for --apply",
    ),
    backup_dir: Path | None = typer.Option(  # noqa: B008
        None,
        "--backup-dir",
        help="Private paired-backup directory (default: configured backup directory)",
    ),
) -> None:
    """Repair verified Garmin running cadence projections; heuristics stay report-only."""
    from opentrainer.commands.cadence import repair_cadence

    repair_cadence(
        _config(),
        console,
        dry_run=dry_run,
        apply=apply,
        confirm=confirm,
        backup_dir=backup_dir,
        require_schema=_require_schema_or_exit,
        maintenance_action=_run_maintenance_action,
    )


@archive_app.command("reindex")
def archive_reindex(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Plan content-addressed migration without changing DB or raw files",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Materialize canonical blobs and update the compatibility ledger",
    ),
    legacy_root: list[Path] | None = typer.Option(  # noqa: B008
        None,
        "--legacy-root",
        help=(
            "Explicit trusted root for absolute legacy raw paths; "
            "repeat for multiple roots"
        ),
    ),
) -> None:
    """Migrate legacy raw paths into the content-addressed Archive v2 layout."""
    from opentrainer.commands.archive import archive_reindex as run_archive_reindex

    run_archive_reindex(
        _config(),
        console,
        dry_run=dry_run,
        apply=apply,
        require_schema=_require_schema_or_exit,
        maintenance_action=_run_maintenance_action,
        legacy_roots=tuple(legacy_root or ()),
    )


@archive_app.command("verify")
def archive_verify(
    domain: str | None = typer.Option(
        None,
        "--domain",
        help="Verify only captures in one archive domain",
    ),
) -> None:
    """Verify blob hashes, safe paths, parse state, provenance, and coverage."""
    from opentrainer.commands.archive import archive_verify as run_archive_verify

    run_archive_verify(
        _config(),
        console,
        domain=domain,
        require_schema=_require_schema_or_exit,
    )


@archive_app.command("seed-legacy")
def archive_seed_legacy(
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Required acknowledgement to append a canonical legacy DB seed",
    ),
) -> None:
    """Capture the one-time canonical seed for rows lacking original payloads."""
    from opentrainer.commands.archive import (
        archive_seed_legacy as run_archive_seed_legacy,
    )

    run_archive_seed_legacy(
        _config(),
        console,
        apply=apply,
        require_schema=_require_schema_or_exit,
        maintenance_action=_run_maintenance_action,
    )


@archive_app.command("replay")
def archive_replay(
    target_db: Path = typer.Option(  # noqa: B008
        ...,
        "--target-db",
        dir_okay=False,
        help="New or empty SQLite target; the configured DB is never overwritten",
    ),
    as_of: str | None = typer.Option(
        None,
        "--as-of",
        help="Local analysis horizon (ISO date; default: today)",
    ),
) -> None:
    """Rebuild an empty DB and reconcile rows, keys, coverage, and aggregates."""
    from opentrainer.commands.archive import archive_replay as run_archive_replay

    run_archive_replay(
        _config(),
        console,
        target_db=target_db,
        as_of=as_of,
        require_schema=_require_schema_or_exit,
        secure_sqlite_files=_secure_sqlite_files,
    )


def _run_durable_sync_cli(
    operation: Literal["daily", "streams", "zones", "lt", "rr"],
    *,
    limit: int = 50,
    since: date | None = None,
    through: date | None = None,
    sleep_seconds: float = 0.5,
    detach: bool = False,
) -> None:
    """Submit first, then follow the shared durable orchestrator to a terminal state."""
    from opentrainer.commands.sync import run_durable_sync

    run_durable_sync(
        _config(),
        console,
        operation,
        require_schema=_require_schema_or_exit,
        notifier=notify,
        ensure_private_dir=_ensure_private_dir,
        set_private_mode=_set_private_mode,
        limit=limit,
        since=since,
        through=through,
        sleep_seconds=sleep_seconds,
        detach=detach,
    )


@sync_app.command("run-job", hidden=True)
def sync_run_job(
    job_id: int = typer.Argument(..., min=1, help="Queued durable sync job ID"),
) -> None:
    """Execute one already-submitted durable job (used by detached workers)."""
    from opentrainer.commands.sync import run_submitted_job

    run_submitted_job(
        _config(),
        console,
        job_id=job_id,
        require_schema=_require_schema_or_exit,
    )


@sync_app.command("daily")
def sync_daily(
    since: str = typer.Option(None, help="ISO date; default = last sync - overlap"),
    through: str = typer.Option(None, help="ISO date; default = today"),
    detach: bool = typer.Option(
        False,
        "--detach",
        help="Persist the queued job and return its ID without executing it",
    ),
) -> None:
    """Submit and follow a durable activities + daily-metrics sync job."""

    try:
        resolved_since = date.fromisoformat(since) if since else None
        resolved_through = date.fromisoformat(through) if through else None
    except ValueError as exc:
        raise typer.BadParameter("since/through must be ISO dates (YYYY-MM-DD)") from exc
    _run_durable_sync_cli(
        "daily",
        since=resolved_since,
        through=resolved_through,
        detach=detach,
    )


@sync_app.command("fit")
def sync_fit() -> None:
    """Import FIT files from USB-connected watch."""
    from opentrainer.commands.sync import sync_fit as run_sync_fit

    run_sync_fit(
        _config(),
        console,
        require_schema=_require_schema_or_exit,
        maintenance_action=_run_maintenance_action,
    )


@sync_app.command("backfill-streams")
def sync_backfill_streams(
    limit: int = typer.Option(
        50,
        "--limit",
        "-n",
        min=1,
        max=500,
        help="Max activities this run",
    ),
    sleep: float = typer.Option(
        2.0,
        "--sleep",
        min=0,
        max=60,
        help="Seconds between activities",
    ),
    detach: bool = typer.Option(False, "--detach", help="Queue and return the job ID"),
) -> None:
    """Fetch per-second streams/laps/zones for activities missing them.

    Idempotent + chunkable: only activities without stream data are fetched, so
    re-run to resume. Grows the DB substantially (~150-400 MB for full history).
    """
    _run_durable_sync_cli(
        "streams",
        limit=limit,
        sleep_seconds=sleep,
        detach=detach,
    )


@sync_app.command("backfill-zones")
def sync_backfill_zones(
    limit: int = typer.Option(
        50,
        "--limit",
        "-n",
        min=1,
        max=500,
        help="Max activities this run",
    ),
    sleep: float = typer.Option(
        2.0,
        "--sleep",
        min=0,
        max=60,
        help="Seconds between activities",
    ),
    since: str = typer.Option(None, "--since", help="ISO date; default = 12 months ago"),
    detach: bool = typer.Option(False, "--detach", help="Queue and return the job ID"),
) -> None:
    """Fetch HR time-in-zone data for activities missing it.

    Tiny payloads (one ~5-row JSON per activity), newest first, default window
    last 12 months (--since overrides, e.g. for full history). Idempotent +
    chunkable: re-run to resume; already-fetched activities are skipped.
    """
    try:
        resolved_since = date.fromisoformat(since) if since else None
    except ValueError as exc:
        raise typer.BadParameter("--since must be an ISO date (YYYY-MM-DD)") from exc
    _run_durable_sync_cli(
        "zones",
        limit=limit,
        since=resolved_since,
        sleep_seconds=sleep,
        detach=detach,
    )


@sync_app.command("backfill-rr")
def sync_backfill_rr(
    limit: int = typer.Option(
        50,
        "--limit",
        "-n",
        min=1,
        max=500,
        help="Max activities this run",
    ),
    sleep: float = typer.Option(
        2.0,
        "--sleep",
        min=0,
        max=60,
        help="Seconds between activities",
    ),
    detach: bool = typer.Option(False, "--detach", help="Queue and return the job ID"),
) -> None:
    """Download original FITs, extract R-R, compute DFA-α1 for runs missing it.

    Only running activities with no activity_rr rows are fetched, so re-run to
    resume. Activities recorded without an R-R Connect IQ field are skipped.
    """
    _run_durable_sync_cli(
        "rr",
        limit=limit,
        sleep_seconds=sleep,
        detach=detach,
    )


@sync_app.command("backfill-lt")
def sync_backfill_lt(
    detach: bool = typer.Option(False, "--detach", help="Queue and return the job ID"),
) -> None:
    """Backfill Garmin lactate-threshold history (LT-speed trend + latest LTHR/FTP).

    Pulls from `backfill_since` to today in <=366-day chunks. Idempotent: re-run anytime.
    """
    _run_durable_sync_cli("lt", detach=detach)


@sync_app.command("backfill-ftp")
def sync_backfill_ftp() -> None:
    """Compute cycling FTP from ride power and recompute power-based TSS.

    Local-only (no Garmin call): scans cycling rides with per-second power,
    derives each ride's FTP-proxy, and stores it so the dashboard's current FTP
    comes from your actual rides — not Garmin's running power threshold.
    Idempotent: re-run anytime.
    """
    from opentrainer.commands.sync import sync_backfill_ftp as run_sync_backfill_ftp

    run_sync_backfill_ftp(
        _config(),
        console,
        require_schema=_require_schema_or_exit,
        maintenance_action=_run_maintenance_action,
        notifier=notify,
    )


@app.command()
def demo(
    apply: bool = typer.Option(
        False, "--apply", help="Required acknowledgement to write synthetic data"
    ),
    days: int = typer.Option(540, "--days", min=14, max=1825, help="Days of history to generate"),
    seed: int = typer.Option(
        DEMO_SEED, "--seed", help="PRNG seed; the same seed always yields the same dataset"
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Replace an existing non-demo database (destructive; requires --apply)",
    ),
) -> None:
    """Fill the configured database with a synthetic athlete for demos and development.

    Refuses to overwrite a database that holds real activities unless --force is
    given, because the generator deletes existing projections before writing.
    """
    from opentrainer.db.migrate import apply_migrations
    from opentrainer.demo import existing_activity_count, generate, is_demo_database

    cfg = _config()
    if not cfg.db_path.exists():
        console.print(f"[yellow]...[/] creating a new database at {cfg.db_path}")
        cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
        apply_migrations(cfg.db_path)
    else:
        _require_schema_or_exit(cfg)
        existing = existing_activity_count(cfg.db_path)
        if existing and not is_demo_database(cfg.db_path) and not force:
            console.print(
                f"[red]x[/] {cfg.db_path} already holds {existing} real activities. "
                "Point --config at a disposable database, or pass --force to replace it."
            )
            raise typer.Exit(code=1)

    if not apply:
        console.print(
            "[yellow]dry run[/] would generate "
            f"{days} days of synthetic data into {cfg.db_path}. Re-run with --apply."
        )
        raise typer.Exit(code=0)

    summary = generate(cfg.db_path, days=days, seed=seed)
    console.print(
        f"[green]ok[/] generated {summary.activities} activities and "
        f"{summary.wellness_days} wellness days "
        f"({summary.from_date} → {summary.to_date}, seed={seed})"
    )

    from opentrainer.analysis.rebuild import ensure_analysis_current
    from opentrainer.demo import create_training_plan

    result = ensure_analysis_current(cfg)
    console.print(
        f"[green]ok[/] analysis {result.freshness['status']} through {result.as_of}"
    )

    # After the rebuild: the plan generator reads CTL and VDOT from the snapshots.
    try:
        plan_id = create_training_plan(cfg)
    except Exception as exc:  # noqa: BLE001 - a demo plan is a nice-to-have
        console.print(f"[yellow]...[/] skipped the demo training plan: {exc}")
    else:
        console.print(f"[green]ok[/] created and activated training plan {plan_id}")

    console.print("Launch it with: opentrainer dashboard")


@app.command()
def status() -> None:
    """Show last sync, data coverage, DB size."""
    from opentrainer.db.migrate import readonly_connection

    cfg = _config()
    if not cfg.db_path.exists():
        console.print("[red]No DB. Run `opentrainer init`.[/]")
        raise typer.Exit(code=1)

    t = Table(title=f"Status - {cfg.db_path}")
    t.add_column("Metric")
    t.add_column("Value")

    size_mb = cfg.db_path.stat().st_size / 1024 / 1024
    t.add_row("DB size", f"{size_mb:.1f} MB")
    t.add_row("Schema version", str(current_version(cfg.db_path)))

    with readonly_connection(cfg.db_path) as conn:
        last = conn.execute(
            "SELECT started_at, mode, status, items_synced FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if last:
            t.add_row("Last sync", f"{last[0]} ({last[1]}/{last[2]}, {last[3]} items)")
        n_act = conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
        n_well = conn.execute("SELECT COUNT(*) FROM daily_wellness").fetchone()[0]
        cov = conn.execute("SELECT MIN(date), MAX(date) FROM daily_wellness").fetchone()
        t.add_row("Activities", str(n_act))
        t.add_row("Wellness days", str(n_well))
        if cov and cov[0]:
            t.add_row("Coverage", f"{cov[0]} -> {cov[1]}")

    console.print(t)


@app.command()
def exclude(
    activity_id: int = typer.Argument(
        ..., help="Activity id as shown in the dashboard URL (/activities/<id>)"
    ),
    undo: bool = typer.Option(False, "--undo", help="Re-include the activity"),
) -> None:
    """Exclude an activity from all analysis (raw row + raw_json kept).

    Takes the internal activity id rather than a provider id: it is the one
    identifier every source shares, and it is what the dashboard already links to.
    """
    import sqlite3

    cfg = _config()
    _require_schema_or_exit(cfg)
    from opentrainer.db.analysis_snapshots import mark_invalidated

    flag = 0 if undo else 1
    def update_activity() -> tuple[Any, ...]:
        with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
            existing = conn.execute(
                "SELECT excluded FROM activities WHERE id = ?",
                (activity_id,),
            ).fetchone()
            if existing is None:
                console.print(
                    f"[red]x[/] No activity with id {activity_id}"
                )
                raise typer.Exit(1)
            if int(existing[0] or 0) != flag:
                conn.execute(
                    "UPDATE activities SET excluded = ? WHERE id = ?",
                    (flag, activity_id),
                )
                mark_invalidated(
                    conn,
                    scope="all",
                    reason="activity_reincluded" if undo else "activity_excluded",
                )
            row = conn.execute(
                "SELECT sport, start_time, ROUND(distance_m / 1000.0, 1), "
                "ROUND(duration_s / 3600.0, 1) "
                "FROM activities WHERE id = ?",
                (activity_id,),
            ).fetchone()
        assert row is not None
        return tuple(row)

    # Exclusion is an explicit metadata edit. Persist its invalidation under the
    # maintenance lock, but leave the subsequent rebuild as a visible operator
    # action instead of hiding a potentially long calculation in this command.
    row = _run_maintenance_action(cfg, update_activity, ensure_analysis=False)
    verb = "re-included in" if undo else "excluded from"
    console.print(
        f"[green]ok[/] {row[0]} {str(row[1])[:10]} ({row[2]} km, {row[3]} h) {verb} analysis"
    )


def _is_protected_launchd_path(path: Path) -> bool:
    """Return whether macOS privacy controls commonly block a launch agent."""
    from opentrainer.commands.doctor import is_protected_launchd_path

    return is_protected_launchd_path(path)


def _launchd_job_status(label: str) -> tuple[bool, int | None, str]:
    """Return launch-agent loaded state and parsed last exit without mutation."""
    from opentrainer.commands.doctor import launchd_job_status

    return launchd_job_status(label)


@app.command()
def doctor(
    launchd: bool = typer.Option(
        False,
        "--launchd",
        help="Also verify launch-agent-safe runtime/config/data paths",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Emit one structured JSON report for automation",
    ),
) -> None:
    """Read-only health check for credentials, schema, analysis, and install paths."""
    from opentrainer.commands.doctor import doctor as run_doctor

    run_doctor(_config(), console, launchd=launchd, json_output=json_output)


def _rotate_backups(out_dir: Path, keep: int) -> list[Path]:
    """Delete complete DB/raw/manifest sets beyond the newest ``keep``.

    Rotation is deliberately set-based: an incomplete or manually retained
    file never shifts one artifact class independently and cannot leave a
    manifest pointing at a deleted partner.
    """
    from opentrainer.commands.backup_restore import rotate_backups

    return rotate_backups(out_dir, keep)


@app.command()
def backup(
    out_dir: Path | None = typer.Option(  # noqa: B008
        None,
        "--out",
        "-o",
        help="Override the configured backup directory for this run",
    ),
    keep: int | None = typer.Option(
        None, "--keep", min=1, help="Keep only the newest N complete backup sets"
    ),
) -> None:
    """Snapshot DB + raw dir to the configured backup directory (WAL-safe)."""
    from opentrainer.commands.backup_restore import backup as run_backup

    run_backup(
        _config(),
        console,
        out_dir=out_dir,
        keep=keep,
        ensure_private_dir=_ensure_private_dir,
    )


@app.command("backup-verify")
def backup_verify(
    out_dir: Path = typer.Option(  # noqa: B008
        Path.home() / "Backups",  # noqa: B008
        "--out",
        "-o",
        exists=True,
        file_okay=False,
        readable=True,
        help="Directory containing paired backup manifests",
    ),
    latest: bool = typer.Option(False, "--latest", help="Verify only the newest pair"),
    all_backups: bool = typer.Option(
        False,
        "--all",
        help="Verify every complete pair in the directory",
    ),
    restore_smoke: bool = typer.Option(
        False,
        "--restore-smoke",
        help="Also restore every selected pair into a disposable directory",
    ),
) -> None:
    """Verify manifest checksums, SQLite/FKs/counts, and raw tar safety."""
    from opentrainer.commands.backup_restore import backup_verify as run_backup_verify

    run_backup_verify(
        console,
        out_dir=out_dir,
        latest=latest,
        all_backups=all_backups,
        restore_smoke=restore_smoke,
    )


@app.command()
def reparse() -> None:
    """Re-parse raw/ into DB (use after schema migration)."""
    from opentrainer.sync.reparse import reparse_api_dir

    cfg = _config()
    _require_schema_or_exit(cfg)
    n = _run_maintenance_action(
        cfg,
        lambda: reparse_api_dir(db_path=cfg.db_path, raw_dir=cfg.raw_dir),
    )
    console.print(f"[green]ok[/] reparsed {n} raw files")


@analysis_app.command("rebuild")
def analysis_rebuild(
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Report changes without writing snapshots"
    ),
    from_date: str = typer.Option(None, "--from", help="ISO date; rebuild this date onward"),
    force: bool = typer.Option(
        False, "--force", help="Write even when inputs/version already match"
    ),
) -> None:
    """Rebuild versioned activity_analysis and daily_analysis snapshots."""
    import sqlite3

    from opentrainer.analysis.rebuild import run_rebuild

    cfg = _config()
    _require_schema_or_exit(cfg)
    parsed_from = date.fromisoformat(from_date) if from_date else None
    try:
        report = run_rebuild(cfg, dry_run=dry_run, from_date=parsed_from, force=force)
    except (ValueError, sqlite3.Error) as exc:
        console.print(f"[red]x[/] analysis rebuild failed: {exc}")
        raise typer.Exit(code=1) from exc
    mode = "dry-run" if report.dry_run else ("skipped" if report.skipped else "written")
    console.print(
        f"[green]ok[/] analysis rebuild {mode}: "
        f"{report.activity_count} activities, {report.daily_count} daily rows, "
        f"{report.duration_s:.2f}s"
    )
    console.print(f"algorithm_version: {report.algorithm_version}")
    if report.method_counts:
        console.print(f"trimp_methods: {report.method_counts}")
    console.print(
        "differences: "
        f"activity changed={report.changed_activity_count} new={report.new_activity_count} "
        f"removed={report.removed_activity_count}; "
        f"daily changed={report.changed_daily_count} new={report.new_daily_count} "
        f"removed={report.removed_daily_count}"
    )
    for warning in report.warnings:
        console.print(f"[yellow]warning[/] {warning}")


def _react_index_path() -> Path:
    """Packaged SPA entry point; a seam so tests do not depend on a build."""
    return Path(__file__).parent / "web_dist" / "index.html"


def _build_react_cmd(port: int, address: str = "127.0.0.1") -> list[str]:
    import sys

    return [
        sys.executable,
        "-m",
        "uvicorn",
        "opentrainer.api.app:create_app",
        "--factory",
        "--host",
        address,
        "--port",
        str(port),
    ]


@app.command()
def dashboard(
    port: int = typer.Option(8000, "--port", "-p", help="React/FastAPI port"),
    address: str = typer.Option(
        "127.0.0.1",
        "--address",
        help="Bind address; defaults to localhost for privacy",
    ),
) -> None:
    """Launch the local analytics dashboard."""
    import os
    import subprocess

    from opentrainer.api.security import is_loopback_bind_address

    if not is_loopback_bind_address(address):
        console.print(
            "[red]x[/] --address must be one of 127.0.0.1, localhost, or ::1; "
            "unauthenticated LAN/external binding is not supported."
        )
        raise typer.Exit(code=2)

    cfg = _config()
    env = dict(os.environ)
    env["OPENTRAINER_CONFIG"] = str(cfg.config_path)

    if not _react_index_path().is_file():
        # Two different situations with two different fixes: a source checkout
        # has simply never built the SPA, while an installed runtime missing it
        # means the wheel is broken and should be rebuilt from a committed ref.
        in_checkout = (Path(__file__).resolve().parents[2] / "web" / "package.json").is_file()
        console.print("[red]x[/] The web interface has not been built.")
        if in_checkout:
            console.print(
                "    Run: [bold]npm ci --prefix web && npm run build:local --prefix web[/]"
            )
        else:
            console.print(
                "    This installation is incomplete. Rebuild it with "
                "`scripts/build_release.py`."
            )
        raise typer.Exit(code=1)
    if not cfg.db_path.exists():
        console.print("[red]x[/] No DB. Run `opentrainer init` and sync first.")
        raise typer.Exit(code=1)
    cmd = _build_react_cmd(port, address=address)
    console.print(f"[green]Launching dashboard[/] on http://{address}:{port}")
    raise typer.Exit(subprocess.call(cmd, env=env))
