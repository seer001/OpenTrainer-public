"""Every prescription the scheduler can emit has to survive the transport DTO.

`PlanningWorkoutPrescription` forbids extra keys on purpose, so the workout
library and the DTO are one contract in two files. When the scheduler learned to
deliver a sub-session dose of intensity as strides, the library grew two keys
and the DTO did not — every planning endpoint serving a week that contained
strides returned 500, and no test noticed because the synthetic plans in the
suite never owed a stride-sized amount of z3.
"""
from __future__ import annotations

import inspect
from datetime import date

import pytest

from opentrainer.analysis.planning import library, schedule
from opentrainer.api.schemas.planning import PlanningWorkoutPrescription


def _dto_fields() -> set[str]:
    return set(PlanningWorkoutPrescription.model_fields)


def test_the_dto_accepts_a_prescription_carrying_strides() -> None:
    base = {"type": "easy", "structure": "40 min @E", "warmup_min": 0.0}
    with_strides = library.add_strides(base, 4.5, reps=6)
    assert "strides_min" in with_strides
    PlanningWorkoutPrescription.model_validate(with_strides)


def test_every_key_the_library_writes_is_declared_by_the_dto() -> None:
    # A structural check rather than a sample: the next key someone adds to a
    # prescription fails here instead of at the first real plan that produces it.
    source = inspect.getsource(library)
    written = {
        line.split('out["')[1].split('"]')[0]
        for line in source.splitlines()
        if 'out["' in line and "] =" in line
    }
    assert written, "expected to find prescription keys assigned in library.py"
    assert written <= _dto_fields(), f"undeclared in the DTO: {sorted(written - _dto_fields())}"


@pytest.mark.parametrize("owed", [2.0, 4.5, 9.0])
def test_a_week_that_owes_a_stride_sized_dose_serialises(owed: float) -> None:
    # The condition that produced the bug: a phase owing less z3
    # than a standalone quality session needs.
    sessions = schedule._attach_strides(
        (
            schedule.ScheduledSession(
                date=date(2026, 9, 4),
                sport="running",
                workout_type="easy",
                prescription={"type": "easy", "structure": "40 min @E"},
                target_load=20.0,
                target_duration_s=2400.0,
            ),
        ),
        owed,
    )
    for session in sessions:
        PlanningWorkoutPrescription.model_validate(session.prescription)
