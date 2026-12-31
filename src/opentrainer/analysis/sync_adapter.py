"""UI-agnostic adapter that runs Garmin syncs for the dashboard Sync workflow.

`login_or_reason` returns a reason CODE ('mfa' / 'no_password' / raw error) so the
caller owns the user-facing text. `run_action` dispatches to the existing sync
functions and never raises — it returns a SyncResult.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from opentrainer.analysis.rebuild import ensure_analysis_current
from opentrainer.db.coordination import maintenance_lock
from opentrainer.db.migrate import require_current_schema


class MfaRequired(Exception):
    """Raised by the prompt_mfa callback when cached tokens are no longer valid."""


@dataclass
class SyncResult:
    ok: bool
    items: int
    error: str | None = None
    status: str = "success"
    errors: list[dict[str, Any]] | None = None
    summary: str | None = None


def login_or_reason(cfg: Any) -> tuple[Any | None, str | None]:
    """Try a silent login. Returns (api, None) or (None, reason_code).

    reason_code is 'mfa' (tokens expired / interactive MFA / rejected auth — remedy
    is a CLI re-login), 'no_password' (no keychain password), or the raw error
    string for anything else (e.g. network / rate-limit).
    """
    from garminconnect import GarminConnectAuthenticationError

    from opentrainer.sources.garmin_api import GarminAPI

    def _prompt_mfa() -> str:
        raise MfaRequired()

    try:
        api = GarminAPI.login(cfg.garmin_email, prompt_mfa=_prompt_mfa)
        return api, None
    except MfaRequired:
        return None, "mfa"
    except GarminConnectAuthenticationError:
        # expired/invalid tokens or rejected credentials — same remedy as MFA: re-login via CLI
        return None, "mfa"
    except RuntimeError as e:
        msg = str(e)
        if "Keychain" in msg or "password" in msg.lower():
            return None, "no_password"
        return None, msg
    except Exception as e:
        return None, str(e)


def _run_action_locked(
    api: Any,
    cfg: Any,
    key: str,
    *,
    limit: int = 50,
    since: date | None = None,
    through: date | None = None,
    sleep_s: float = 0.5,
) -> SyncResult:
    """Dispatch one action while the caller owns the maintenance lock."""
    from opentrainer.sync.backfill_streams import run_backfill
    from opentrainer.sync.backfill_zones import run_backfill_zones
    from opentrainer.sync.daily import (
        default_daily_sync_since,
        get_latest_api_sync_run,
        run_daily_sync,
    )
    from opentrainer.sync.lactate_threshold import sync_lactate_threshold
    from opentrainer.sync.rr_import import run_rr_import

    today = through or date.today()
    analysis_as_of = date.today()
    n: int
    try:
        if key == "daily":
            resolved_since = since or default_daily_sync_since(
                cfg.db_path,
                backfill_since=cfg.backfill_since,
                overlap_days=cfg.daily_overlap_days,
                today=today,
            )
            daily_result = run_daily_sync(
                db_path=cfg.db_path, raw_dir=cfg.raw_dir, api=api,
                since=resolved_since, through=today,
            )
            n = int(daily_result)
            outcome = get_latest_api_sync_run(cfg.db_path)
            status = str(outcome["status"]) if outcome else "success"
            summary = outcome.get("error") if outcome else None
            errors = (
                [
                    note
                    for note in outcome["notes"]
                    if note.get("type") == "error"
                ]
                if outcome
                else []
            )
            if status in {"success", "partial"}:
                try:
                    ensure_analysis_current(cfg, as_of=analysis_as_of)
                except Exception as exc:
                    rebuild_error = f"analysis rebuild failed: {exc}"
                    return SyncResult(
                        ok=False,
                        items=int(n),
                        error=rebuild_error,
                        status="failure",
                        errors=errors or None,
                        summary=rebuild_error,
                    )
            return SyncResult(
                ok=status != "failure",
                items=int(n),
                error=summary if status != "success" else None,
                status=status,
                errors=errors or None,
                summary=summary,
            )
        elif key == "streams":
            n = run_backfill(
                db_path=cfg.db_path,
                raw_dir=cfg.raw_dir,
                api=api,
                limit=limit,
                sleep_s=sleep_s,
            )
        elif key == "zones":
            n = run_backfill_zones(
                db_path=cfg.db_path,
                raw_dir=cfg.raw_dir,
                api=api,
                limit=limit,
                since=since or today - timedelta(days=365),
                sleep_s=sleep_s,
            )
        elif key == "lt":
            with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
                conn.execute("PRAGMA foreign_keys = ON")
                n = sync_lactate_threshold(
                    conn,
                    api,
                    raw_dir=cfg.raw_dir,
                    since=cfg.backfill_since,
                    through=today,
                )
                conn.commit()
        elif key == "rr":
            n = run_rr_import(
                db_path=cfg.db_path,
                raw_dir=cfg.raw_dir,
                api=api,
                limit=limit,
                sleep_s=sleep_s,
            )
        else:
            message = f"unknown action: {key}"
            return SyncResult(
                False,
                0,
                message,
                status="failure",
                summary=message,
            )
        ensure_analysis_current(cfg, as_of=analysis_as_of)
        return SyncResult(True, int(n), status="success")
    except Exception as e:
        message = str(e)
        return SyncResult(
            False,
            0,
            message,
            status="failure",
            summary=message,
        )


def run_action(api: Any, cfg: Any, key: str, *, limit: int = 50) -> SyncResult:
    """Run one coordinated sync action and never raise to the dashboard."""

    if key not in {"daily", "streams", "zones", "lt", "rr"}:
        message = f"unknown action: {key}"
        return SyncResult(False, 0, message, status="failure", summary=message)
    try:
        require_current_schema(cfg.db_path)
        with maintenance_lock(cfg.db_path):
            # An upgrade may have won the gate after the first check.
            require_current_schema(cfg.db_path)
            return _run_action_locked(api, cfg, key, limit=limit)
    except Exception as exc:
        message = str(exc)
        return SyncResult(False, 0, message, status="failure", summary=message)
