from opentrainer.parsers.activity import (
    parse_fit_activity,
    parse_fit_laps,
    parse_fit_records,
)


def test_parse_fit_activity_returns_core_fields(synthetic_fit_file):
    row = parse_fit_activity(synthetic_fit_file)
    assert row.get("start_time")
    assert row.get("sport")
    assert row.get("duration_s") is not None
    assert row.get("fit_file_path") == str(synthetic_fit_file)


def test_parse_fit_records_yields_per_point(synthetic_fit_file):
    records = list(parse_fit_records(synthetic_fit_file))
    assert len(records) > 0
    first = records[0]
    assert "timestamp" in first
    assert any(first.get(k) is not None for k in ("hr", "altitude_m", "cadence_spm", "lat", "lon"))
    # FIT cadence is a separate source contract. Garmin API's running-only
    # directRunCadence normalization must not silently multiply FIT values.
    assert [record["cadence_spm"] for record in records] == [82, 84]


def test_parse_fit_laps_returns_list(synthetic_fit_file):
    laps = parse_fit_laps(synthetic_fit_file)
    assert isinstance(laps, list)
    for lap in laps:
        assert "lap_index" in lap
