"""Download original activity FITs, extract R-R, compute DFA-α1 -> lt_estimates.

Targets running activities that have no activity_rr rows yet (idempotent,
resumable).  The exact original download (ZIP or FIT) is captured under the
content-addressed Archive v2 root before extraction.  We then extract R-R +
per-second HR/pace, store the R-R, and run the DFA-α1 estimate. Activities whose
FIT carries no R-R are marked ``not provided`` through the existing
``insufficient`` estimate sentinel (no Connect IQ recorder was running).
"""

from __future__ import annotations

import io
import sqlite3
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from opentrainer.analysis.dfa import compute_dfa_estimate, correct_artifacts
from opentrainer.archive.repository import ArchiveCapture, ArchiveRepository
from opentrainer.parsers.activity import parse_fit_records
from opentrainer.parsers.fit_rr import parse_fit_rr
from opentrainer.sync.raw_store import capture_api_bytes
from opentrainer.sync.retry import with_backoff
from opentrainer.sync.rr_store import write_activity_rr
from opentrainer.sync.upsert import replace_lt_estimate

_MAX_FIT_BYTES = 512 * 1024 * 1024


def _activities_missing_rr(conn: sqlite3.Connection) -> list[tuple[int, int]]:
    rows = conn.execute(
        """
        SELECT a.id, CAST(a.source_activity_id AS INTEGER)
        FROM activities a
        LEFT JOIN activity_rr r ON r.activity_id = a.id
        LEFT JOIN lt_estimates e ON e.activity_id = a.id AND e.method = 'dfa_a1'
        WHERE r.activity_id IS NULL AND e.activity_id IS NULL
              AND a.source = 'garmin' AND a.source_activity_id IS NOT NULL
              AND a.sport = 'running'
        ORDER BY a.start_time
        """
    ).fetchall()
    return [(int(i), int(g)) for i, g in rows]


def _unzip_fit(blob: bytes) -> bytes | None:
    if len(blob) > _MAX_FIT_BYTES:
        raise ValueError("original activity download exceeds the 512 MiB safety limit")
    try:
        archive = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        return blob  # already a raw .fit
    with archive:
        entries = [
            info
            for info in archive.infolist()
            if info.filename.lower().endswith(".fit")
        ]
        if not entries:
            return None
        if entries[0].file_size > _MAX_FIT_BYTES:
            raise ValueError("contained FIT exceeds the 512 MiB safety limit")
        return archive.read(entries[0])


def _records_to_series(records) -> tuple[list[float], list[float], list[float], list[float]]:
    """Per-second FIT records -> (hr_time_s, hr_bpm, pace_time_s, pace_s_per_km)."""
    hr_t, hr_v, pace_t, pace_v = [], [], [], []
    t0 = None
    for r in records:
        ts = r.get("timestamp")
        if not ts:
            continue
        dt = datetime.fromisoformat(ts)
        if t0 is None:
            t0 = dt
        elapsed = (dt - t0).total_seconds()
        if r.get("hr") is not None:
            hr_t.append(elapsed)
            hr_v.append(float(r["hr"]))
        if r.get("pace_s_per_km") is not None:
            pace_t.append(elapsed)
            pace_v.append(float(r["pace_s_per_km"]))
    return hr_t, hr_v, pace_t, pace_v


@dataclass(frozen=True)
class RRProjectionResult:
    beats: int
    quality: str
    provided: bool


def _capture_activity_id(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> tuple[int, str]:
    prefix = "activity:"
    if not capture.source_key.startswith(prefix):
        raise ValueError("original FIT capture has no Garmin activity source key")
    try:
        gid = int(capture.source_key.removeprefix(prefix))
    except ValueError as exc:
        raise ValueError("original FIT capture has an invalid activity id") from exc
    row = conn.execute(
        "SELECT id, substr(start_time, 1, 10) FROM activities "
        "WHERE source = 'garmin' AND source_activity_id = ?",
        (gid,),
    ).fetchone()
    if row is None or row[1] is None:
        raise ValueError(f"original FIT references unknown activity {gid}")
    return int(row[0]), str(row[1])


def project_original_fit_capture(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
    *,
    activity_id: int | None = None,
    activity_day: str | None = None,
) -> RRProjectionResult:
    """Replay one exact original-download response into R-R and DFA projections."""

    if activity_id is None or activity_day is None:
        activity_id, activity_day = _capture_activity_id(conn, capture)
    fit_bytes = _unzip_fit(capture.path.read_bytes())
    if not fit_bytes:
        raise ValueError("original activity download contains no FIT file")

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".fit", delete=False) as handle:
            handle.write(fit_bytes)
            temporary_path = Path(handle.name)
        rr = parse_fit_rr(temporary_path)
        if not rr:
            marker = compute_dfa_estimate(
                [],
                [],
                [],
                [],
                [],
                activity_id=activity_id,
            )
            marker["date"] = activity_day
            replace_lt_estimate(conn, marker)
            return RRProjectionResult(0, "insufficient", False)

        hr_t, hr_v, pace_t, pace_v = _records_to_series(
            parse_fit_records(temporary_path)
        )
        row = compute_dfa_estimate(
            rr,
            hr_t,
            hr_v,
            pace_t,
            pace_v,
            activity_id=activity_id,
        )
        row["date"] = activity_day
        corrected, _ = correct_artifacts(rr)
        beats = write_activity_rr(
            conn,
            activity_id,
            [float(value) for value in corrected],
        )
        replace_lt_estimate(conn, row)
        return RRProjectionResult(beats, str(row["quality"]), True)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def run_rr_import(
    *,
    db_path: Path,
    raw_dir: Path,
    api: Any,
    limit: int | None = None,
    sleep_s: float = 2.0,
    sleeper: Callable[[float], None] = time.sleep,
) -> int:
    """Import R-R + compute DFA for running activities missing it. Returns #done."""
    done = 0
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        targets = _activities_missing_rr(conn)
        if limit is not None:
            targets = targets[:limit]
        total = len(targets)
        for n, (db_id, gid) in enumerate(targets, 1):
            try:
                day_row = conn.execute(
                    "SELECT substr(start_time,1,10) FROM activities WHERE id=?", (db_id,)
                ).fetchone()
                if day_row is None or day_row[0] is None:
                    raise ValueError(f"activity {gid} has no start date")
                day = str(day_row[0])
                blob = with_backoff(partial(api.get_activity_original_fit, gid))
                if not isinstance(blob, bytes):
                    raise TypeError("original activity download must return bytes")
                capture = capture_api_bytes(
                    conn,
                    raw_dir,
                    domain="activity_original_fit",
                    source_key=f"activity:{gid}",
                    payload=blob,
                    parser_name="fit_rr",
                    parser_version="1",
                    coverage_start=day,
                    coverage_end=day,
                    media_type=(
                        "application/zip"
                        if blob.startswith(b"PK")
                        else "application/vnd.ant.fit"
                    ),
                    metadata={"source": "garmin", "source_activity_id": str(gid)},
                )

                def project_fit(
                    current: ArchiveCapture,
                    selected_id: int = db_id,
                    selected_day: str = day,
                ) -> RRProjectionResult:
                    return project_original_fit_capture(
                        conn,
                        current,
                        activity_id=selected_id,
                        activity_day=selected_day,
                    )

                outcome = ArchiveRepository(conn, raw_dir).project_capture(
                    capture,
                    project_fit,
                    raise_on_error=True,
                )
                assert outcome.value is not None
                projection = outcome.value
                conn.commit()
                if not projection.provided:
                    print(f"[{n}/{total}] {gid}: no R-R in FIT (marked)", file=sys.stderr)
                    sleeper(sleep_s)
                    continue
                done += 1
                print(
                    f"[{n}/{total}] {gid}: {projection.beats} beats, "
                    f"quality={projection.quality}",
                    file=sys.stderr,
                )
            except Exception as e:
                # Parser failures are evidence too.  The capture and its failed
                # status must survive this activity's isolated failure.
                conn.commit()
                print(f"[{n}/{total}] skip {gid}: {e}", file=sys.stderr)
            sleeper(sleep_s)
    return done
