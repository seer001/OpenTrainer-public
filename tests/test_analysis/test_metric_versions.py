"""Calculation-version contract tests for the Runalyze free-core plan."""

from __future__ import annotations

import re

import pytest

from opentrainer.analysis import constants as C

EXPECTED_VERSIONS = {
    "trimp": "trimp:v2-stream",
    "monotony": "monotony:v2-runalyze-2025",
    "vo2shape": "vo2shape:v2-mean30",
    "marathon_shape": "marathon-shape:v2-public-proxy",
    "recovery": "recovery:v2-multicomponent",
    "daily_bundle": "daily-bundle:v2",
    "running_form": "running-form:v1-roll10",
    "thresholds": "thresholds:v1-source-precedence",
    "cycling": "cycling:v1-ftp-precedence",
    "activity_intensity": "activity-intensity:v2-coverage-gated-ratios",
    "run_walk": "run-walk:v2-cadence-provenance",
}


def test_current_algorithm_versions_are_explicit() -> None:
    assert EXPECTED_VERSIONS["daily_bundle"] == C.CURRENT_ALGORITHM_VERSION
    assert C.ALGORITHM_VERSIONS == EXPECTED_VERSIONS
    assert EXPECTED_VERSIONS["trimp"] == C.TRIMP_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["monotony"] == C.MONOTONY_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["vo2shape"] == C.VO2_SHAPE_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["marathon_shape"] == C.MARATHON_SHAPE_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["recovery"] == C.RECOVERY_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["running_form"] == C.RUNNING_FORM_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["thresholds"] == C.THRESHOLDS_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["cycling"] == C.CYCLING_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["activity_intensity"] == C.ACTIVITY_INTENSITY_ALGORITHM_VERSION
    assert EXPECTED_VERSIONS["run_walk"] == C.RUN_WALK_CLASSIFIER_VERSION
    assert all(EXPECTED_VERSIONS.values())


@pytest.mark.parametrize("version", EXPECTED_VERSIONS.values())
def test_algorithm_version_has_metric_and_semver_like_revision(version: str) -> None:
    assert re.fullmatch(r"[a-z][a-z0-9-]*:v[0-9]+[a-z0-9-]*", version)


def test_each_contract_metric_has_a_distinct_version_key() -> None:
    assert set(C.ALGORITHM_VERSIONS) == {
        "trimp",
        "monotony",
        "vo2shape",
        "marathon_shape",
        "recovery",
        "daily_bundle",
        "running_form",
        "thresholds",
        "cycling",
        "activity_intensity",
        "run_walk",
    }
