"""M3 invariant tests for ``clinic_des.clinic``.

Covers the PLAN.md §10 checks the M3 realism layer makes testable: the 9-key
return contract, seeded reproducibility (waits AND counts), non-negative
psychiatrist waits, per-patient timestamp monotonicity across triage-skippers and
walk-ins, the no-show extreme, walk-ins yielding to scheduled patients, the
schedule mix proportions, and the accounting invariant.

Draw order changed from M2 (schedule build + priority queue + triage branch), so
these tests assert reproducibility, bounds, and invariants — never frozen
magnitudes.
"""

from __future__ import annotations

import copy
import math

import numpy as np
import pytest
import simpy

from clinic_des.clinic import (
    DOOR_OPEN,
    SCHEDULED_PRIORITY,
    WALK_IN_PRIORITY,
    _psychiatrist_waits,
    build_schedule,
    run_replication,
)
from clinic_des.entities import Patient

_EXPECTED_KEYS = {
    "mean_wait",
    "num_seen",
    "waits",
    "patients",
    "scheduled",
    "no_shows",
    "arrived_after_close",
    "walk_ins",
    "seen",
}


# --------------------------------------------------------------------------- #
# Return contract & basic sanity                                              #
# --------------------------------------------------------------------------- #


def test_run_replication_returns_expected_keys(baseline_config):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)

    # Assert — M3 exposes the full 9-key count contract.
    assert set(result) == _EXPECTED_KEYS


def test_run_replication_baseline_sees_patients_with_finite_non_negative_mean(
    baseline_config,
):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)

    # Assert
    assert result["num_seen"] > 0
    assert math.isfinite(result["mean_wait"])
    assert result["mean_wait"] >= 0.0


def test_run_replication_num_seen_matches_waits_length(baseline_config):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)

    # Assert
    assert result["num_seen"] == len(result["waits"])
    assert result["seen"] == result["num_seen"]


def test_run_replication_mean_wait_equals_mean_of_waits(baseline_config):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)

    # Assert
    assert result["mean_wait"] == float(np.mean(result["waits"]))


def test_run_replication_psychiatrist_waits_are_non_negative(baseline_config):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)

    # Assert — a queueing wait can never be negative (PLAN.md §10).
    assert all(wait >= 0.0 for wait in result["waits"])


def test_run_replication_returns_patients_records(baseline_config):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)

    # Assert — per-patient audit trail; only admitted (non-no-show) patients.
    assert len(result["patients"]) > 0
    assert result["num_seen"] <= len(result["patients"])


# --------------------------------------------------------------------------- #
# Reproducibility (waits AND counts)                                          #
# --------------------------------------------------------------------------- #


def _timestamps(patient) -> tuple:
    """Flatten a Patient's timestamps + M3 attributes into a comparable tuple."""
    return (
        patient.id,
        patient.arrival_time,
        patient.reg_start,
        patient.reg_end,
        patient.triage_start,
        patient.triage_end,
        patient.consult_start,
        patient.consult_end,
        patient.pharmacy_start,
        patient.pharmacy_end,
        patient.depart_time,
        patient.type,
        patient.scheduled_time,
        patient.is_walk_in,
    )


def test_run_replication_is_deterministic_for_same_seed(baseline_config):
    # Arrange / Act
    result_a = run_replication(baseline_config, np.random.default_rng(7))
    result_b = run_replication(baseline_config, np.random.default_rng(7))

    # Assert — identical waits AND identical counts for the same seed.
    assert result_a["waits"] == result_b["waits"]
    assert result_a["mean_wait"] == result_b["mean_wait"]
    for key in ("scheduled", "no_shows", "walk_ins", "seen", "arrived_after_close"):
        assert result_a[key] == result_b[key]
    stamps_a = [_timestamps(p) for p in result_a["patients"]]
    stamps_b = [_timestamps(p) for p in result_b["patients"]]
    assert stamps_a == stamps_b


def test_run_replication_differs_across_seeds(baseline_config):
    # Arrange / Act
    result_a = run_replication(baseline_config, np.random.default_rng(1))
    result_b = run_replication(baseline_config, np.random.default_rng(2))

    # Assert — different seeds give different (but valid) runs.
    assert result_a["waits"] != result_b["waits"]


# --------------------------------------------------------------------------- #
# Timestamp monotonicity across triage-skippers and walk-ins                  #
# --------------------------------------------------------------------------- #


def _assert_monotonic(p) -> None:
    """Every stage a patient visits advances forward in sim time (None-safe)."""
    assert p.arrival_time <= p.reg_start
    assert p.reg_start <= p.reg_end
    if p.triage_start is not None:
        # Triaged: reg → triage → consult all ordered.
        assert p.triage_end is not None
        assert p.reg_end <= p.triage_start
        assert p.triage_start <= p.triage_end
        assert p.triage_end <= p.consult_start
    else:
        # Triage skipped (follow-up not flagged): reg feeds straight to consult.
        assert p.triage_end is None
        assert p.reg_end <= p.consult_start
    assert p.consult_start <= p.consult_end
    assert p.consult_end <= p.depart_time


def test_run_replication_patient_timestamps_are_monotonic(baseline_config):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)
    patients = result["patients"]

    # Assert — monotonic for every patient, both triage paths exercised.
    for p in patients:
        _assert_monotonic(p)
    triage_skippers = sum(1 for p in patients if p.triage_start is None)
    triaged = sum(1 for p in patients if p.triage_start is not None)
    assert triage_skippers > 0, "expected some follow-ups to skip triage"
    assert triaged > 0, "expected some patients to be triaged"
    # Walk-in path may or may not have fired this seed, but must be self-consistent.
    assert result["walk_ins"] == sum(1 for p in patients if p.is_walk_in)


def test_run_replication_pharmacy_branch_is_all_or_nothing(baseline_config):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)

    # Assert — pharmacy pair is EITHER both None (skipped) OR both set and
    # bracketed between consult_end and depart_time.
    for p in result["patients"]:
        both_none = p.pharmacy_start is None and p.pharmacy_end is None
        both_set = p.pharmacy_start is not None and p.pharmacy_end is not None
        assert both_none or both_set
        if both_set:
            assert p.consult_end <= p.pharmacy_start
            assert p.pharmacy_start <= p.pharmacy_end
            assert p.pharmacy_end <= p.depart_time


# --------------------------------------------------------------------------- #
# No-show extreme (PLAN.md §10 degenerate check)                              #
# --------------------------------------------------------------------------- #


def test_no_show_probability_of_one_means_nobody_seen(baseline_config):
    # Arrange — every scheduled patient no-shows and walk-ins are disabled, so
    # the clinic sees nobody at all.
    config = copy.deepcopy(baseline_config)
    config["schedule"]["no_show_probability"] = 1.0
    config["walk_ins"]["rate_per_day"] = 0
    num_slots = config["schedule"]["num_slots"]

    # Act
    result = run_replication(config, np.random.default_rng(42))

    # Assert
    assert result["no_shows"] == num_slots
    assert result["scheduled"] == num_slots
    assert result["seen"] == 0
    assert result["num_seen"] == 0
    assert result["patients"] == []
    assert result["walk_ins"] == 0


def test_no_show_of_one_with_walk_ins_sees_only_walk_ins(baseline_config):
    # Arrange — all scheduled patients no-show, but walk-ins still arrive, so
    # everyone seen is a walk-in.
    config = copy.deepcopy(baseline_config)
    config["schedule"]["no_show_probability"] = 1.0
    config["walk_ins"]["rate_per_day"] = 6
    num_slots = config["schedule"]["num_slots"]

    # Act
    result = run_replication(config, np.random.default_rng(42))

    # Assert — no scheduled patient is seen; every seen patient is a walk-in.
    assert result["no_shows"] == num_slots
    assert result["seen"] == result["walk_ins"]
    assert result["walk_ins"] > 0
    assert all(p.is_walk_in for p in result["patients"])


# --------------------------------------------------------------------------- #
# Walk-ins yield to scheduled — deterministic, no RNG (PLAN.md §9)            #
# --------------------------------------------------------------------------- #


def test_walk_in_yields_to_scheduled_at_psychiatrist():
    # Arrange — a single-capacity PriorityResource held busy while a walk-in and
    # then a scheduled request queue behind it. Priority (not arrival order) must
    # decide who is served first when the resource frees.
    env = simpy.Environment()
    resource = simpy.PriorityResource(env, capacity=1)
    grant_order: list[str] = []

    def holder():
        with resource.request(priority=SCHEDULED_PRIORITY) as req:
            yield req
            yield env.timeout(5)  # occupy the only unit while others queue

    def contender(label: str, priority: int, start_delay: float):
        yield env.timeout(start_delay)
        with resource.request(priority=priority) as req:
            yield req
            grant_order.append(label)
            yield env.timeout(1)

    env.process(holder())
    # Walk-in queues FIRST (t=1), scheduled queues SECOND (t=2).
    env.process(contender("walk_in", WALK_IN_PRIORITY, start_delay=1))
    env.process(contender("scheduled", SCHEDULED_PRIORITY, start_delay=2))

    # Act
    env.run()

    # Assert — scheduled is granted before the walk-in despite queuing later, and
    # the priority constants order scheduled ahead of walk-ins.
    assert grant_order == ["scheduled", "walk_in"]
    assert SCHEDULED_PRIORITY < WALK_IN_PRIORITY


# --------------------------------------------------------------------------- #
# Schedule mix proportions & clamp (build_schedule is pure in rng)            #
# --------------------------------------------------------------------------- #


def test_build_schedule_mix_proportions_match_config(baseline_config):
    # Arrange — a large schedule so empirical proportions are stable.
    config = copy.deepcopy(baseline_config)
    config["schedule"]["num_slots"] = 20_000
    rng = np.random.default_rng(2024)

    # Act
    slots = build_schedule(rng, config)
    frac_new = sum(1 for s in slots if s.patient_type == "new") / len(slots)
    frac_no_show = sum(1 for s in slots if s.is_no_show) / len(slots)

    # Assert — recover the configured 25% new and 20% no-show within tolerance.
    assert len(slots) == 20_000
    assert frac_new == pytest.approx(0.25, abs=0.02)
    assert frac_no_show == pytest.approx(0.20, abs=0.02)


def test_build_schedule_never_arrives_before_door_open(baseline_config):
    # Arrange — punctuality noise can be strongly negative, but arrivals are
    # clamped to DOOR_OPEN so nobody arrives before the clinic opens.
    config = copy.deepcopy(baseline_config)
    config["schedule"]["num_slots"] = 5_000
    rng = np.random.default_rng(11)

    # Act
    slots = build_schedule(rng, config)

    # Assert
    assert all(s.arrival_time >= DOOR_OPEN for s in slots)


# --------------------------------------------------------------------------- #
# Accounting invariant (PLAN.md M3 design notes)                              #
# --------------------------------------------------------------------------- #


def test_run_replication_accounting_invariant_holds(baseline_config):
    # Arrange
    rng = np.random.default_rng(42)

    # Act
    result = run_replication(baseline_config, rng)

    # Assert — scheduled == no_shows + arrived_after_close + (seen − walk_ins).
    accounted = (
        result["no_shows"]
        + result["arrived_after_close"]
        + (result["seen"] - result["walk_ins"])
    )
    assert result["scheduled"] == accounted


# --------------------------------------------------------------------------- #
# Psychiatrist-wait derivation (triage-skipper anchor + defensive guard)      #
# --------------------------------------------------------------------------- #


def test_psychiatrist_waits_anchors_on_triage_or_registration_and_skips_unseen():
    # Arrange — three records: a triaged patient (anchor on triage_end), a
    # triage-skipper (anchor on reg_end), and one that never reached the consult
    # (consult_start is None) which must be skipped, not crash on a None subtract.
    triaged = Patient(id=0, arrival_time=0.0, type="new")
    triaged.reg_start, triaged.reg_end = 0.0, 4.0
    triaged.triage_start, triaged.triage_end = 4.0, 11.0
    triaged.consult_start, triaged.consult_end = 15.0, 60.0

    skipped_triage = Patient(id=1, arrival_time=0.0, type="follow-up")
    skipped_triage.reg_start, skipped_triage.reg_end = 0.0, 3.0
    skipped_triage.consult_start, skipped_triage.consult_end = 9.0, 29.0

    never_seen = Patient(id=2, arrival_time=0.0, type="new")
    never_seen.reg_start, never_seen.reg_end = 0.0, 5.0  # stuck before consult

    # Act
    waits = _psychiatrist_waits([triaged, skipped_triage, never_seen])

    # Assert — triaged waits from triage_end (15−11=4), the skipper from reg_end
    # (9−3=6), and the never-seen record is excluded entirely.
    assert waits == [4.0, 6.0]
