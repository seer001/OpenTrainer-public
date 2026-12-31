from pathlib import Path

import pytest

from opentrainer.config import AthleteConfig, Config, load_config

_BASE_SECTIONS = """
[paths]
data_dir = "data"
db_path = "data/tracker.db"
raw_dir = "data/raw"
log_dir = "data/logs"

[garmin]
email = "user@example.com"

[sync]
backfill_since = "2020-01-01"
daily_overlap_days = 3

[fit]
mount_candidates = ["/Volumes/GARMIN"]
"""


def write_config(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "config.toml"
    p.write_text(body)
    return p


def test_load_resolves_relative_paths_against_config_file(tmp_path: Path):
    cfg_path = write_config(
        tmp_path,
        """
[paths]
data_dir = "data"
db_path = "data/tracker.db"
raw_dir = "data/raw"
log_dir = "data/logs"

[garmin]
email = "user@example.com"

[sync]
backfill_since = "2020-01-01"
daily_overlap_days = 3

[fit]
mount_candidates = ["/Volumes/GARMIN"]
""",
    )
    cfg = load_config(cfg_path)
    assert isinstance(cfg, Config)
    assert cfg.db_path == tmp_path / "data" / "tracker.db"
    assert cfg.raw_dir == tmp_path / "data" / "raw"
    assert cfg.garmin_email == "user@example.com"
    assert cfg.backfill_since.isoformat() == "2020-01-01"
    assert cfg.daily_overlap_days == 3
    assert cfg.fit_mount_candidates == [Path("/Volumes/GARMIN")]


def test_load_keeps_absolute_paths(tmp_path: Path):
    abs_db = (tmp_path / "abs.db").resolve()
    cfg_path = write_config(
        tmp_path,
        f"""
[paths]
data_dir = "data"
db_path = "{abs_db.as_posix()}"
raw_dir = "data/raw"
log_dir = "data/logs"

[garmin]
email = "u@e.com"

[sync]
backfill_since = "2020-01-01"
daily_overlap_days = 3

[fit]
mount_candidates = []
""",
    )
    cfg = load_config(cfg_path)
    assert cfg.db_path == abs_db


def test_backup_directory_supports_config_and_environment_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = _BASE_SECTIONS.replace(
        'log_dir = "data/logs"',
        'log_dir = "data/logs"\nbackup_dir = "configured-backups"',
    )
    cfg_path = write_config(tmp_path, body)

    assert load_config(cfg_path).backup_dir == tmp_path / "configured-backups"

    external = tmp_path / "external-backups"
    monkeypatch.setenv("OPENTRAINER_BACKUP_DIR", str(external))
    assert load_config(cfg_path).backup_dir == external


def test_missing_required_section_raises(tmp_path: Path):
    cfg_path = write_config(tmp_path, "[paths]\n")
    with pytest.raises(ValueError, match="garmin"):
        load_config(cfg_path)


def test_athlete_section_absent_yields_empty_defaults(tmp_path: Path):
    # [athlete] is optional — absence must not raise, and gives an all-None profile.
    cfg = load_config(write_config(tmp_path, _BASE_SECTIONS))
    assert isinstance(cfg.athlete, AthleteConfig)
    assert cfg.athlete.max_hr is None
    assert cfg.athlete.gender is None
    assert cfg.athlete.birth_year is None
    assert cfg.athlete.resting_hr is None
    assert cfg.athlete.hr_zones is None


def test_athlete_section_parsed(tmp_path: Path):
    body = _BASE_SECTIONS + """
[athlete]
max_hr = 190
gender = "male"
birth_year = 1990
resting_hr = 48
hr_zones = [120, 145, 160, 175, 190]
"""
    cfg = load_config(write_config(tmp_path, body))
    assert cfg.athlete.max_hr == 190
    assert cfg.athlete.gender == "male"
    assert cfg.athlete.birth_year == 1990
    assert cfg.athlete.resting_hr == 48
    assert cfg.athlete.hr_zones == (120, 145, 160, 175, 190)


def test_athlete_cycling_zones_parsed(tmp_path: Path):
    body = _BASE_SECTIONS + """
[athlete]
hr_zones_cycling = [110, 135, 150, 165]
"""
    cfg = load_config(write_config(tmp_path, body))
    assert cfg.athlete.hr_zones_cycling == (110, 135, 150, 165)


def test_athlete_cycling_zones_absent_is_none(tmp_path: Path):
    cfg = load_config(write_config(tmp_path, _BASE_SECTIONS))
    assert cfg.athlete.hr_zones_cycling is None


def test_a_windows_style_path_reports_the_escaping_problem(tmp_path):
    """`"C:\\Users\\..."` is a TOML escape sequence, not a path.

    A Windows user pasting their own path into config.toml gets
    "Invalid hex value" from tomllib, which says nothing about paths. The error
    has to name the actual problem and the two ways out.
    """
    config = tmp_path / "config.toml"
    config.write_text(
        '[paths]\ndata_dir = "C:\\Users\\me\\opentrainer"\n', encoding="utf-8"
    )

    with pytest.raises(ValueError) as raised:
        load_config(config)

    message = str(raised.value)
    assert "forward slashes" in message
    assert "single-quoted TOML literal" in message


def test_forward_slashes_are_accepted_for_a_windows_path(tmp_path):
    """The fix the error message recommends has to actually work."""
    config = tmp_path / "config.toml"
    config.write_text(
        _BASE_SECTIONS.replace('data_dir = "data"', 'data_dir = "C:/Users/you/opentrainer"'),
        encoding="utf-8",
    )

    loaded = load_config(config)

    assert loaded.data_dir.as_posix().endswith("C:/Users/you/opentrainer")


def test_a_toml_literal_string_is_accepted_for_a_windows_path(tmp_path):
    """The other recommended fix: single quotes do not process escapes."""
    config = tmp_path / "config.toml"
    config.write_text(
        _BASE_SECTIONS.replace(
            'data_dir = "data"', r"data_dir = 'C:\Users\me\opentrainer'"
        ),
        encoding="utf-8",
    )

    loaded = load_config(config)

    assert "opentrainer" in str(loaded.data_dir)
