"""CLI presentation for the explicit cadence-repair workflow."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from opentrainer.config import Config
from opentrainer.db.restore import resolve_backup_directory
from opentrainer.db.upgrade import BackupPair, create_paired_backup
from opentrainer.sync.repair_cadence import (
    CadenceRepairReport,
    apply_cadence_repair,
    plan_cadence_repair,
)

CADENCE_REPAIR_CONFIRMATION = "NORMALIZE-CADENCE-V2"


def _render(console: Console, report: CadenceRepairReport) -> None:
    summary = Table(title="Cadence repair summary")
    summary.add_column("Action")
    summary.add_column("Activities", justify="right")
    for action, count in report.action_counts.items():
        summary.add_row(action, str(count))
    console.print(summary)

    candidates = [
        item
        for item in report.items
        if item.action not in {"unchanged", "unsupported_sport"}
    ]
    if candidates:
        details = Table(title="Cadence repair candidates")
        details.add_column("Activity")
        details.add_column("Sport")
        details.add_column("Action")
        details.add_column("Records", justify="right")
        details.add_column("Median before→after", justify="right")
        details.add_column("Reason")
        for item in candidates:
            before = "—" if item.current_median_spm is None else f"{item.current_median_spm:.1f}"
            after = "—" if item.proposed_median_spm is None else f"{item.proposed_median_spm:.1f}"
            details.add_row(
                str(item.activity_id),
                item.sport,
                item.action,
                str(item.changed_record_count),
                f"{before}→{after}",
                item.reason,
            )
        console.print(details)

    if report.dry_run:
        console.print(
            "[yellow]dry-run[/]: no database or archive files were changed; "
            "inferred candidates remain report-only"
        )
    else:
        console.print(
            f"[green]ok[/] changed {report.changed_records} cadence rows "
            f"across {report.changed_activities} activities"
        )


def repair_cadence(
    config: Config,
    console: Console,
    *,
    dry_run: bool,
    apply: bool,
    confirm: str | None,
    backup_dir: Path | None,
    require_schema: Callable[[Config], None],
    maintenance_action: Callable[..., Any],
) -> None:
    """Plan or apply cadence-only repair with a mandatory paired backup."""

    if dry_run and apply:
        raise typer.BadParameter("--dry-run and --apply are mutually exclusive")
    require_schema(config)
    if dry_run or not apply:
        _render(
            console,
            plan_cadence_repair(db_path=config.db_path, raw_dir=config.raw_dir),
        )
        return
    if confirm != CADENCE_REPAIR_CONFIRMATION:
        raise typer.BadParameter(
            f"--apply requires --confirm {CADENCE_REPAIR_CONFIRMATION}"
        )

    destination = backup_dir or resolve_backup_directory(config)[0]

    def action() -> tuple[CadenceRepairReport, BackupPair]:
        backup = create_paired_backup(config, destination)
        report = apply_cadence_repair(db_path=config.db_path, raw_dir=config.raw_dir)
        return report, backup

    report, backup = maintenance_action(config, action)
    console.print(f"[green]ok[/] safety backup: {backup.manifest_path}")
    _render(console, report)
    if any(item.action == "failed" for item in report.items):
        raise typer.Exit(code=1)
