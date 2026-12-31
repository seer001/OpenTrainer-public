from opentrainer.analysis import constants as C


def test_sport_group_mapping():
    assert C.sport_group("running") == "run"
    assert C.sport_group("trail_running") == "run"
    assert C.sport_group("treadmill_running") == "run"
    assert C.sport_group("indoor_cycling") == "cycle"
    assert C.sport_group("road_biking") == "cycle"
    assert C.sport_group("virtual_ride") == "cycle"
    assert C.sport_group("hiking") == "hike"
    assert C.sport_group("walking") == "hike"


def test_unknown_and_none_fall_to_other():
    assert C.sport_group("breathwork") == C.OTHER_GROUP
    assert C.sport_group("brand_new_garmin_type") == C.OTHER_GROUP
    assert C.sport_group(None) == C.OTHER_GROUP


def test_groups_are_disjoint():
    members = [s for g in C.SPORT_GROUPS.values() for s in g]
    assert len(members) == len(set(members))


def test_pace_sports_excludes_exactly_trail():
    assert C.PACE_SPORTS == C.RUN_SPORTS - C.TRAIL_SPORTS
    assert "trail_running" not in C.PACE_SPORTS
    assert "running" in C.PACE_SPORTS


def test_group_order_covers_groups_plus_other():
    assert set(C.GROUP_ORDER) == set(C.SPORT_GROUPS) | {C.OTHER_GROUP}


def test_known_other_overlaps_no_group():
    grouped = frozenset().union(*C.SPORT_GROUPS.values())
    assert not (C.KNOWN_OTHER_SPORTS & grouped)
