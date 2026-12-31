from __future__ import annotations

from opentrainer.analysis.planning import library


def test_trail_vert_scales_with_duration():
    a = library.prescribe("long", 53.0, 3600, sport="trail_running")["target_vert_m"]
    b = library.prescribe("long", 53.0, 7200, sport="trail_running")["target_vert_m"]
    assert a > 0
    assert b == 2 * a


def test_climb_has_more_vert_than_easy():
    c = library.prescribe("climb", 53.0, 3600, sport="trail_running")["target_vert_m"]
    e = library.prescribe("easy", 53.0, 3600, sport="trail_running")["target_vert_m"]
    assert c > e


def test_running_prescription_has_no_vert():
    assert "target_vert_m" not in library.prescribe("tempo", 53.0, 1200)


def test_trail_rest_zero_vert():
    assert library.prescribe("rest", 53.0, 0, sport="trail_running")["target_vert_m"] == 0
