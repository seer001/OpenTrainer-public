"""Re-parse raw/ JSON into the DB. Use after schema migration."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from opentrainer.db.analysis_snapshots import mark_source_data_changed
from opentrainer.parsers.activity import parse_api_activity, summarise_api_streams
from opentrainer.parsers.hrv import parse_hrv_nightly
from opentrainer.parsers.training_status import (
    is_empty_training_status_row,
    parse_training_status,
)
from opentrainer.parsers.wellness import parse_api_sleep, parse_daily_wellness
from opentrainer.sources.garmin_api import (
    extract_hr_values,
    extract_spo2_values,
    extract_stress_values,
)
from opentrainer.sources.identity import activity_conflict_keys
from opentrainer.sync.upsert import Source, upsert_row

# activity-<id>-<date>.json is an activity. activity-zones-, activity-streams-
# and activity-typed-splits- are different domains that happen to share the
# prefix, and two of them are JSON arrays — a plain startswith("activity-")
# handed those to the activity parser, which died on the first one it met and
# took the whole reparse down with it.
_ACTIVITY_PAYLOAD = re.compile(r"^activity-\d")


def reparse_api_dir(*, db_path: Path, raw_dir: Path) -> int:
    api_dir = raw_dir / "api"
    if not api_dir.exists():
        return 0
    count = 0
    with closing(sqlite3.connect(db_path)) as conn, conn:
        for path in api_dir.rglob("*.json"):
            name = path.stem
            payload = json.loads(path.read_text(encoding="utf-8"))
            if name.startswith("daily_wellness"):
                upsert_row(conn, "daily_wellness",
                           parse_daily_wellness(payload),
                           ["date"], source=Source.API)
            elif name.startswith("sleep-"):
                # The sleep domain was never reparsed, so raw payloads already
                # on disk could not repopulate a column the projection had
                # stopped writing. source=API keeps this fill-only, which is
                # also what makes it safe to run over history that FIT owns.
                upsert_row(conn, "daily_wellness",
                           parse_api_sleep(payload),
                           ["date"], source=Source.API)
            elif name.startswith("hrv"):
                upsert_row(conn, "hrv_nightly",
                           parse_hrv_nightly(payload),
                           ["date"], source=Source.API)
            elif name.startswith("training_status"):
                row = parse_training_status(payload)
                if not is_empty_training_status_row(row):
                    upsert_row(conn, "training_status_daily",
                               row, ["date"], source=Source.API)
            elif _ACTIVITY_PAYLOAD.match(name):
                row = parse_api_activity(payload)
                upsert_row(conn, "activities", row,
                           activity_conflict_keys(row), source=Source.API)
            elif name.startswith("intraday_hr"):
                for ts_iso, hr in extract_hr_values(payload):
                    conn.execute(
                        "INSERT OR REPLACE INTO intraday_hr (timestamp, hr) "
                        "VALUES (?, ?)",
                        (ts_iso, hr),
                    )
            elif name.startswith("intraday_stress"):
                for ts_iso, v in extract_stress_values(payload):
                    conn.execute(
                        "INSERT OR REPLACE INTO intraday_stress "
                        "(timestamp, stress_score) VALUES (?, ?)",
                        (ts_iso, v),
                    )
            elif name.startswith("activity-streams-"):
                # The stream is the only source of performance condition, and
                # a reparse is how an existing capture reaches a column added
                # after it was written. Records themselves are left to the
                # archive replay, which owns coverage bookkeeping.
                summary = summarise_api_streams(payload)
                if summary:
                    row = conn.execute(
                        "SELECT id FROM activities WHERE source = 'garmin' "
                        "AND source_activity_id = ?",
                        (name.split("-")[2],),
                    ).fetchone()
                    if row is not None:
                        assignments = ", ".join(
                            f"{column} = COALESCE({column}, ?)" for column in summary
                        )
                        conn.execute(
                            f"UPDATE activities SET {assignments} WHERE id = ?",  # noqa: S608
                            (*summary.values(), row[0]),
                        )
            elif name.startswith("intraday_spo2"):
                for ts_iso, v in extract_spo2_values(payload):
                    conn.execute(
                        "INSERT OR REPLACE INTO intraday_spo2 "
                        "(timestamp, spo2_pct) VALUES (?, ?)",
                        (ts_iso, v),
                    )
            count += 1
        if count:
            mark_source_data_changed(conn)
    return count
