from __future__ import annotations

from scripts.verify_adaptation import run_scenarios


def test_all_scenarios_preserve_macro():
    results = run_scenarios()
    assert len(results) == 6
    for r in results:
        assert r["macro_preserved"] is True
    by = {r["name"]: r for r in results}
    assert by["suppression"]["had_cut"] is True
    assert by["overshoot"]["had_progress"] is True
    assert by["healthy"]["mostly_keep"] is True


def test_todays_state_fades_across_the_horizon():
    # The old engine ignored its own horizon argument and rewrote every session
    # it was handed, however far out.
    by = {r["name"]: r for r in run_scenarios()}
    assert by["suppression"]["scale_today"] < 0.85
    assert by["suppression"]["scale_d7"] > 0.97


def test_a_supported_marker_calls_a_recovery_week_and_says_so():
    by = {r["name"]: r for r in run_scenarios()}
    assert by["overreaching"]["week_verdict"] == "recovery_week"
    assert by["overreaching"]["week_confidence"] == "supported"


def test_a_scenario_without_markers_reports_what_it_could_not_measure():
    by = {r["name"]: r for r in run_scenarios()}
    assert by["healthy"]["week_confidence"] == "unavailable"
    assert "rpe" in by["healthy"]["missing_markers"]
