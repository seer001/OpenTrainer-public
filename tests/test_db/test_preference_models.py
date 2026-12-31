"""Validation and canonical JSON tests for local preference documents."""

from __future__ import annotations

import pytest

from opentrainer.db.preferences import (
    ActivitySavedView,
    AnalysisPreferences,
    DashboardLayout,
    DisplayPreferences,
    canonical_json,
    parse_preference_json,
)


def test_preference_models_validate_contract_bounds() -> None:
    display = DisplayPreferences(theme="dark", density="compact", units="metric")
    analysis = AnalysisPreferences(vo2max_correction_factor=1.0)
    layout = DashboardLayout()
    view = ActivitySavedView(page_size=200, sort="load_desc")

    assert display.theme == "dark"
    assert display.allow_osm_tiles is False
    assert analysis.vo2max_correction_factor == 1.0
    assert layout.schema_version == 1
    assert view.page_size == 200
    with pytest.raises(ValueError):
        ActivitySavedView(page_size=201)
    with pytest.raises(ValueError):
        AnalysisPreferences(vo2max_correction_factor=2.0)


def test_canonical_json_is_stable_and_rejects_non_finite_numbers() -> None:
    first = canonical_json(DisplayPreferences(theme="dark", density="compact", units="metric"))
    second = canonical_json(
        DisplayPreferences.model_validate(
            {"units": "metric", "density": "compact", "theme": "dark"}
        )
    )
    assert first == second
    assert first == (
        '{"allow_osm_tiles":false,"density":"compact","schema_version":1,'
        '"theme":"dark","units":"metric","week_start":"monday"}'
    )
    with pytest.raises(ValueError):
        canonical_json({"schema_version": 1, "bad": float("nan")})


def test_invalid_or_old_schema_defaults_with_warning() -> None:
    with pytest.warns(RuntimeWarning, match="schema"):
        old, old_reasons = parse_preference_json(
            '{"schema_version":0,"theme":"dark"}', DisplayPreferences
        )
    assert old == DisplayPreferences()
    assert "unsupported_schema_version" in old_reasons

    with pytest.warns(RuntimeWarning, match="Invalid"):
        invalid, invalid_reasons = parse_preference_json("not-json", DisplayPreferences)
    assert invalid == DisplayPreferences()
    assert "invalid_json" in invalid_reasons


def test_preference_models_declare_analysis_invalidation() -> None:
    from opentrainer.db.preferences import NavigationPreferences

    assert AnalysisPreferences.invalidates_analysis is True
    assert DisplayPreferences.invalidates_analysis is False
    assert NavigationPreferences.invalidates_analysis is False
