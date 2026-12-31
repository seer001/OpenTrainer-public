import json
import sqlite3
from contextlib import contextmanager
from datetime import date

import pytest

from opentrainer.analysis import sync_adapter as _sync
from opentrainer.db.migrate import apply_migrations


class _FakeAPI:
    """Covers every method the dispatched sync functions may call."""
    def get_activities_since(self, since):
        return iter([])

    def _none(self, *a, **k):
        return None

    get_daily_wellness = get_hrv = get_training_status = _none
    get_intraday_hr = get_intraday_stress = get_intraday_spo2 = _none

    def get_personal_records(self):
        return []

    def get_badges(self):
        return []

    def get_activity_streams(self, gid, *a, **k):
        return {}

    def get_activity_typed_splits(self, gid):
        return {}

    def get_activity_hr_zones(self, gid):
        return {}

    def get_activity_original_fit(self, gid):
        return b""

    def get_lactate_threshold_range(self, start, end):
        return {"speed": [{"updatedDate": "2026-03-02", "value": 0.35, "series": "running"}]}

    def get_lactate_threshold_latest(self):
        return {
            "speed_and_heart_rate": {
                "calendarDate": "2026-03-02",
                "speed": 0.35,
                "heartRate": 170,
            }
        }


class _Cfg:
    def __init__(self, db, raw):
        self.db_path = db
        self.raw_dir = raw
        self.garmin_email = "x@example.com"
        self.daily_overlap_days = 3
        self.backfill_since = date(2026, 1, 1)


def _cfg(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    return _Cfg(db, tmp_path / "raw")


@pytest.fixture(autouse=True)
def _analysis_publish_stub(monkeypatch):
    """Dispatcher unit tests isolate sync routing from freshness fixtures."""

    monkeypatch.setattr(
        _sync,
        "ensure_analysis_current",
        lambda *_args, **_kwargs: None,
    )


def test_run_action_daily_returns_ok(tmp_path):
    res = _sync.run_action(_FakeAPI(), _cfg(tmp_path), "daily")
    assert isinstance(res, _sync.SyncResult)
    assert res.ok and res.error is None


def test_run_action_daily_uses_resume_date(tmp_path, monkeypatch):
    expected_since = date(2026, 6, 7)
    captured = {}

    def _run_daily_sync(**kwargs):
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(
        "opentrainer.sync.daily.default_daily_sync_since",
        lambda *_args, **_kwargs: expected_since,
    )
    monkeypatch.setattr(
        "opentrainer.sync.daily.run_daily_sync",
        _run_daily_sync,
    )

    res = _sync.run_action(_FakeAPI(), _cfg(tmp_path), "daily")

    assert res.ok
    assert captured["since"] == expected_since
    assert captured["through"] == date.today()


def test_run_action_daily_rebuilds_after_a_changed_successful_sync(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    rebuilt: list[date] = []

    def _changed_sync(**kwargs):
        del kwargs
        from opentrainer.sync.daily import DailySyncResult

        return DailySyncResult(2, changed=True)

    monkeypatch.setattr("opentrainer.sync.daily.run_daily_sync", _changed_sync)
    monkeypatch.setattr(
        "opentrainer.sync.daily.default_daily_sync_since",
        lambda *_args, **_kwargs: date(2026, 6, 7),
    )
    monkeypatch.setattr(
        "opentrainer.analysis.sync_adapter.ensure_analysis_current",
        lambda _cfg, **kwargs: rebuilt.append(kwargs["as_of"]),
    )

    result = _sync.run_action(_FakeAPI(), cfg, "daily")

    assert result.ok
    assert rebuilt == [date.today()]


def test_run_action_daily_keeps_invalidation_when_rebuild_fails(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)

    def _changed_sync(**kwargs):
        with sqlite3.connect(kwargs["db_path"]) as conn:
            conn.execute(
                "INSERT INTO analysis_invalidations (scope, reason, created_at) "
                "VALUES ('all', 'source_data_changed', '2026-06-03T00:00:00+00:00')"
            )
        from opentrainer.sync.daily import DailySyncResult

        return DailySyncResult(1, changed=True)

    monkeypatch.setattr("opentrainer.sync.daily.run_daily_sync", _changed_sync)
    monkeypatch.setattr(
        "opentrainer.analysis.sync_adapter.ensure_analysis_current",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("rebuild failed")),
    )

    result = _sync.run_action(_FakeAPI(), cfg, "daily")

    assert not result.ok
    assert result.status == "failure"
    assert "rebuild failed" in (result.error or "")
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM analysis_invalidations").fetchone()[0] == 1


def test_run_action_daily_exposes_partial_details(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)

    def _partial_sync(**kwargs):
        with sqlite3.connect(kwargs["db_path"]) as conn:
            conn.execute(
                "INSERT INTO sync_runs "
                "(started_at, ended_at, mode, status, items_synced, error, notes) "
                "VALUES (?, ?, 'api', 'partial', 4, ?, ?)",
                (
                    "2026-06-10T01:00:00",
                    "2026-06-10T01:05:00",
                    "1 recoverable sync error(s): hrv: unavailable",
                    json.dumps([
                        {
                            "type": "error",
                            "endpoint": "hrv",
                            "error": "unavailable",
                        }
                    ]),
                ),
            )
        return 4

    monkeypatch.setattr(
        "opentrainer.sync.daily.default_daily_sync_since",
        lambda *_args, **_kwargs: date(2026, 6, 7),
    )
    monkeypatch.setattr(
        "opentrainer.sync.daily.run_daily_sync",
        _partial_sync,
    )

    res = _sync.run_action(_FakeAPI(), cfg, "daily")

    assert res.ok
    assert res.status == "partial"
    assert res.items == 4
    assert res.error == res.summary
    assert res.errors and res.errors[0]["endpoint"] == "hrv"


def test_run_action_daily_unchanged_but_d_plus_one_still_ensures_current(
    tmp_path, monkeypatch
):
    cfg = _cfg(tmp_path)
    ensured: list[date] = []

    monkeypatch.setattr(
        "opentrainer.sync.daily.default_daily_sync_since",
        lambda *_args, **_kwargs: date(2026, 6, 7),
    )
    monkeypatch.setattr(
        "opentrainer.sync.daily.run_daily_sync",
        lambda **_kwargs: 0,
    )
    monkeypatch.setattr(
        "opentrainer.analysis.sync_adapter.ensure_analysis_current",
        lambda _cfg, **kwargs: ensured.append(kwargs["as_of"]),
    )

    result = _sync.run_action(_FakeAPI(), cfg, "daily")

    assert result.ok
    assert ensured == [date.today()]


def test_run_action_daily_fatal_sync_never_publishes_analysis(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    ensure_calls: list[str] = []

    monkeypatch.setattr(
        "opentrainer.sync.daily.run_daily_sync",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("fatal sync")),
    )
    monkeypatch.setattr(
        "opentrainer.analysis.sync_adapter.ensure_analysis_current",
        lambda *_args, **_kwargs: ensure_calls.append("ensure"),
    )

    result = _sync.run_action(_FakeAPI(), cfg, "daily")

    assert not result.ok
    assert result.status == "failure"
    assert ensure_calls == []


def test_run_action_lt_writes_rows(tmp_path):
    cfg = _cfg(tmp_path)
    res = _sync.run_action(_FakeAPI(), cfg, "lt")
    assert res.ok and res.items >= 1
    with sqlite3.connect(cfg.db_path) as conn:
        n = conn.execute("SELECT COUNT(*) FROM lt_estimates WHERE method='garmin'").fetchone()[0]
    assert n >= 1


def test_run_action_streams_and_rr_noop_when_no_targets(tmp_path):
    cfg = _cfg(tmp_path)
    for key in ("streams", "rr"):
        res = _sync.run_action(_FakeAPI(), cfg, key)
        assert res.ok and res.items == 0


def test_run_action_holds_maintenance_lock_through_rebuild(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    held = False

    @contextmanager
    def fake_lock(_db_path):
        nonlocal held
        held = True
        try:
            yield
        finally:
            held = False

    monkeypatch.setattr(_sync, "maintenance_lock", fake_lock)
    monkeypatch.setattr(
        "opentrainer.sync.backfill_streams.run_backfill",
        lambda **_kwargs: 0 if held else (_ for _ in ()).throw(AssertionError("not locked")),
    )
    monkeypatch.setattr(
        _sync,
        "ensure_analysis_current",
        lambda *_args, **_kwargs: (
            None if held else (_ for _ in ()).throw(AssertionError("publish not locked"))
        ),
    )

    result = _sync.run_action(_FakeAPI(), cfg, "streams")

    assert result.ok
    assert held is False


def test_run_action_unknown_key():
    res = _sync.run_action(_FakeAPI(), object(), "bogus")
    assert not res.ok and res.status == "failure" and "bogus" in res.error


def test_run_action_catches_exceptions(tmp_path):
    class _Boom(_FakeAPI):
        def get_activities_since(self, since):
            raise RuntimeError("network down")
    res = _sync.run_action(_Boom(), _cfg(tmp_path), "daily")
    assert not res.ok and "network down" in res.error


def test_login_or_reason_mfa(tmp_path, monkeypatch):
    def _raise_mfa(email, *, prompt_mfa=None, **k):
        prompt_mfa()
    monkeypatch.setattr(
        "opentrainer.sources.garmin_api.GarminAPI.login", staticmethod(_raise_mfa)
    )
    api, reason = _sync.login_or_reason(_cfg(tmp_path))
    assert api is None and reason == "mfa"


def test_login_or_reason_no_password(tmp_path, monkeypatch):
    def _raise_pw(email, *, prompt_mfa=None, **k):
        raise RuntimeError("No password in Keychain for x. Run `opentrainer init`.")
    monkeypatch.setattr(
        "opentrainer.sources.garmin_api.GarminAPI.login", staticmethod(_raise_pw)
    )
    api, reason = _sync.login_or_reason(_cfg(tmp_path))
    assert api is None and reason == "no_password"


def test_login_or_reason_auth_error_maps_to_mfa(tmp_path, monkeypatch):
    from garminconnect import GarminConnectAuthenticationError

    def _raise_auth(email, *, prompt_mfa=None, **k):
        raise GarminConnectAuthenticationError("auth failed")
    monkeypatch.setattr(
        "opentrainer.sources.garmin_api.GarminAPI.login", staticmethod(_raise_auth)
    )
    api, reason = _sync.login_or_reason(_cfg(tmp_path))
    assert api is None and reason == "mfa"


def test_login_or_reason_success(tmp_path, monkeypatch):
    sentinel = object()
    monkeypatch.setattr(
        "opentrainer.sources.garmin_api.GarminAPI.login",
        staticmethod(lambda email, *, prompt_mfa=None, **k: sentinel),
    )
    api, reason = _sync.login_or_reason(_cfg(tmp_path))
    assert api is sentinel and reason is None
