"""Unit + integration tests for the M4 pure KPI layer (``metrics.py``).

Covers the `PLAN.md §7` KPI set and the `§10` validation checks that prove the
model "is not lying": every pure helper is exercised against hand-built
``Patient`` lists (no SimPy), ``compute_kpis`` is checked field-by-field on a
synthetic run dict, and the real ``run_replication`` pipeline feeds the
integration checks (utilisation bounds, huge-capacity wait collapse, empty-day
edge, determinism). Maps to the M4 board rows in ``build_plan.md``.
"""

from __future__ import annotations

import copy
import math

import numpy as np
import pytest

from clinic_des.clinic import run_replication
from clinic_des.entities import Patient
from clinic_des.metrics import (
    MEAN_EMPTY,
    WITHIN_MINUTES_THRESHOLD,
    KPIs,
    _busy_minutes,
    _operating_span,
    _service_level,
    _times_in_clinic,
    _utilisation,
    compute_kpis,
    percentile,
)


# ---------------------------------------------------------------------------
# Small builders — hand-crafted Patient records, no SimPy involved.
# ---------------------------------------------------------------------------


def _patient(patient_id: int, arrival: float, **stamps) -> Patient:
    """A ``Patient`` with an id + arrival, plus any explicit stage timestamps."""
    return Patient(id=patient_id, arrival_time=arrival, **stamps)


# ===========================================================================
# 1. percentile
# ===========================================================================


def test_percentile_matches_numpy_linear_on_known_list() -> None:
    # Arrange
    values = [10.0, 20.0, 30.0, 40.0]

    # Act
    result = percentile(values, 90)

    # Assert — numpy linear interpolation gives 37.0 for this list.
    assert result == pytest.approx(np.percentile(values, 90, method="linear"))
    assert result == pytest.approx(37.0)


def test_percentile_returns_nan_on_empty_list() -> None:
    result = percentile([], 90)

    assert math.isnan(result)


def test_percentile_of_single_element_returns_that_element() -> None:
    result = percentile([42.0], 90)

    assert result == pytest.approx(42.0)


# ===========================================================================
# 2. _busy_minutes
# ===========================================================================


def test_busy_minutes_sums_end_minus_start_over_present_records() -> None:
    # Arrange — three registration visits with known durations.
    records = [
        _patient(0, 0.0, reg_start=0.0, reg_end=4.0),   # 4
        _patient(1, 5.0, reg_start=5.0, reg_end=9.0),   # 4
        _patient(2, 10.0, reg_start=10.0, reg_end=15.0),  # 5
    ]

    # Act
    busy = _busy_minutes(records, "reg_start", "reg_end")

    # Assert — hand-verified 4 + 4 + 5.
    assert busy == pytest.approx(13.0)


def test_busy_minutes_excludes_stage_skippers_not_counts_them_as_zero() -> None:
    # Arrange — a triage-skipper (triage_start=None) and a pharmacy-skipper
    # (pharmacy_start=None) must be EXCLUDED, contributing nothing.
    records = [
        _patient(
            0, 0.0,
            triage_start=4.0, triage_end=11.0,       # triage 7
            pharmacy_start=61.0, pharmacy_end=71.0,  # pharmacy 10
        ),
        _patient(
            1, 10.0,
            triage_start=None, triage_end=None,       # triage-skipper
            pharmacy_start=None, pharmacy_end=None,   # pharmacy-skipper
        ),
        _patient(
            2, 20.0,
            triage_start=25.0, triage_end=35.0,        # triage 10
            pharmacy_start=140.0, pharmacy_end=150.0,  # pharmacy 10
        ),
    ]

    # Act
    triage_busy = _busy_minutes(records, "triage_start", "triage_end")
    pharmacy_busy = _busy_minutes(records, "pharmacy_start", "pharmacy_end")

    # Assert — skipper contributes 0 (excluded), not a 0-length interval.
    assert triage_busy == pytest.approx(17.0)     # 7 + 10
    assert pharmacy_busy == pytest.approx(20.0)   # 10 + 10


def test_busy_minutes_empty_records_is_zero() -> None:
    assert _busy_minutes([], "reg_start", "reg_end") == pytest.approx(0.0)


# ===========================================================================
# 3. _utilisation
# ===========================================================================


def test_utilisation_is_busy_over_capacity_times_span() -> None:
    # busy 110 over capacity 2 × span 200 = 400 → 0.275.
    assert _utilisation(110.0, 2, 200.0) == pytest.approx(0.275)


def test_utilisation_returns_zero_when_span_is_zero() -> None:
    assert _utilisation(100.0, 2, 0.0) == 0.0


def test_utilisation_returns_zero_when_capacity_is_zero() -> None:
    assert _utilisation(100.0, 0, 200.0) == 0.0


def test_utilisation_clamps_pathological_overload_to_one() -> None:
    # Defensive clamp: a busy total exceeding capacity × span cannot exceed 1.
    # (In normal use the max(horizon, makespan) span keeps the raw ratio ≤ 1.)
    assert _utilisation(500.0, 1, 200.0) == 1.0


# ===========================================================================
# 4. _operating_span
# ===========================================================================


def test_operating_span_is_horizon_when_records_empty() -> None:
    assert _operating_span([], 510.0) == pytest.approx(510.0)


def test_operating_span_is_horizon_when_makespan_below_horizon() -> None:
    records = [
        _patient(0, 0.0, depart_time=100.0),
        _patient(1, 5.0, depart_time=180.0),
    ]

    assert _operating_span(records, 510.0) == pytest.approx(510.0)


def test_operating_span_is_makespan_when_it_exceeds_horizon() -> None:
    # Drain-tail case: last patient departs after the horizon.
    records = [
        _patient(0, 0.0, depart_time=480.0),
        _patient(1, 5.0, depart_time=560.0),
    ]

    assert _operating_span(records, 510.0) == pytest.approx(560.0)


def test_operating_span_ignores_records_without_depart() -> None:
    records = [
        _patient(0, 0.0, depart_time=None),
        _patient(1, 5.0, depart_time=300.0),
    ]

    # Only the departed record counts; makespan 300 < horizon 510 → horizon.
    assert _operating_span(records, 510.0) == pytest.approx(510.0)


# ===========================================================================
# 5. _times_in_clinic
# ===========================================================================


def test_times_in_clinic_is_depart_minus_arrival_for_departed_records() -> None:
    records = [
        _patient(0, 0.0, depart_time=71.0),    # 71
        _patient(1, 10.0, depart_time=70.0),   # 60
        _patient(2, 20.0, depart_time=None),   # never departed → excluded
    ]

    assert _times_in_clinic(records) == pytest.approx([71.0, 60.0])


def test_times_in_clinic_empty_when_no_departures() -> None:
    assert _times_in_clinic([_patient(0, 0.0, depart_time=None)]) == []


# ===========================================================================
# 6. _service_level
# ===========================================================================


def test_service_level_fraction_across_the_thirty_minute_boundary() -> None:
    # Arrange — consult_start − arrival_time straddling the 30-min threshold.
    records = [
        _patient(0, 0.0, consult_start=30.0),   # exactly 30 → within (<=)
        _patient(1, 0.0, consult_start=45.0),   # 45 → not within
        _patient(2, 5.0, consult_start=25.0),   # 20 → within
        _patient(3, 0.0, consult_start=31.0),   # 31 → not within
    ]

    # Act
    level = _service_level(records, WITHIN_MINUTES_THRESHOLD)

    # Assert — 2 of 4 within threshold.
    assert level == pytest.approx(0.5)


def test_service_level_threshold_constant_is_thirty() -> None:
    assert WITHIN_MINUTES_THRESHOLD == 30.0


def test_service_level_is_nan_when_nobody_seen() -> None:
    records = [_patient(0, 0.0, consult_start=None)]

    assert math.isnan(_service_level(records, WITHIN_MINUTES_THRESHOLD))


# ===========================================================================
# 7 & 8. compute_kpis — the core correctness test on a synthetic run dict.
# ===========================================================================


@pytest.fixture()
def synthetic_run_result() -> dict:
    """A hand-built run dict with three records + known counts.

    A: new, triaged, uses pharmacy.  B: follow-up, triage-skipper, no pharmacy.
    C: new, triaged, uses pharmacy (long psychiatrist wait). All timestamps and
    the derived KPIs below are hand-computed in the test.
    """
    patient_a = _patient(
        0, 0.0,
        reg_start=0.0, reg_end=4.0,
        triage_start=4.0, triage_end=11.0,
        consult_start=11.0, consult_end=61.0,
        pharmacy_start=61.0, pharmacy_end=71.0,
        depart_time=71.0,
    )
    patient_b = _patient(
        1, 10.0,
        reg_start=10.0, reg_end=14.0,
        consult_start=50.0, consult_end=70.0,
        depart_time=70.0,
    )
    patient_c = _patient(
        2, 20.0,
        reg_start=20.0, reg_end=25.0,
        triage_start=25.0, triage_end=35.0,
        consult_start=100.0, consult_end=140.0,
        pharmacy_start=140.0, pharmacy_end=150.0,
        depart_time=150.0,
    )
    return {
        "mean_wait": 101.0 / 3.0,
        "num_seen": 3,
        "waits": [0.0, 36.0, 65.0],
        "patients": [patient_a, patient_b, patient_c],
        "scheduled": 5,
        "no_shows": 1,
        "arrived_after_close": 0,
        "walk_ins": 1,
        "seen": 3,
    }


@pytest.fixture()
def synthetic_config() -> dict:
    """A small config matching the synthetic run: capacities + horizon only."""
    return {
        "psychiatrist": {"count": 2},
        "registration": {"count": 2},
        "triage": {"count": 1},
        "pharmacy": {"count": 1},
        "run": {"horizon_minutes": 200},
    }


def test_compute_kpis_every_field_matches_hand_computed_value(
    synthetic_run_result: dict, synthetic_config: dict
) -> None:
    # Act
    kpis = compute_kpis(synthetic_run_result, synthetic_config)

    # Assert — waits [0, 36, 65]: mean 33.666…, p90 linear 59.2.
    assert kpis.mean_wait_psychiatrist == pytest.approx(101.0 / 3.0)
    assert kpis.p90_wait_psychiatrist == pytest.approx(59.2)

    # Time in clinic: (71 + 60 + 130) / 3 = 87.0.
    assert kpis.mean_time_in_clinic == pytest.approx(87.0)

    # span = max(horizon 200, makespan 150) = 200.
    assert kpis.operating_span_minutes == pytest.approx(200.0)
    assert kpis.horizon_minutes == pytest.approx(200.0)

    # Utilisation — busy over capacity × span (200), per-resource timestamps.
    # psychiatrist: (50+20+40)=110 / (2×200) = 0.275
    assert kpis.util_psychiatrist == pytest.approx(0.275)
    # registration: (4+4+5)=13 / (2×200) = 0.0325
    assert kpis.util_registration == pytest.approx(0.0325)
    # triage (only triaged A,C): (7+10)=17 / (1×200) = 0.085
    assert kpis.util_triage == pytest.approx(0.085)
    # pharmacy (only users A,C): (10+10)=20 / (1×200) = 0.10
    assert kpis.util_pharmacy == pytest.approx(0.10)

    # Service level: only A consults within 30 min (11 ≤ 30) → 1/3.
    assert kpis.service_level_within_30min == pytest.approx(1.0 / 3.0)


def test_compute_kpis_counts_pass_through_from_run_result(
    synthetic_run_result: dict, synthetic_config: dict
) -> None:
    # Act
    kpis = compute_kpis(synthetic_run_result, synthetic_config)

    # Assert — the five counts surface the corresponding run_result keys.
    assert kpis.num_scheduled == synthetic_run_result["scheduled"]
    assert kpis.num_seen == synthetic_run_result["num_seen"]
    assert kpis.num_no_shows == synthetic_run_result["no_shows"]
    assert kpis.num_walk_ins == synthetic_run_result["walk_ins"]
    assert (
        kpis.num_arrived_after_close
        == synthetic_run_result["arrived_after_close"]
    )


def test_compute_kpis_returns_frozen_kpis_instance(
    synthetic_run_result: dict, synthetic_config: dict
) -> None:
    kpis = compute_kpis(synthetic_run_result, synthetic_config)

    assert isinstance(kpis, KPIs)
    with pytest.raises(Exception):
        kpis.mean_wait_psychiatrist = 0.0  # frozen dataclass


# ===========================================================================
# 9–13. Integration tests exercising the real run_replication pipeline.
# ===========================================================================


def test_all_utilisations_within_unit_interval_on_baseline(
    baseline_config: dict,
) -> None:
    # Arrange / Act
    rng = np.random.default_rng(42)
    run_result = run_replication(baseline_config, rng)
    kpis = compute_kpis(run_result, baseline_config)

    # Assert — every utilisation ∈ [0, 1].
    for util in (
        kpis.util_psychiatrist,
        kpis.util_registration,
        kpis.util_triage,
        kpis.util_pharmacy,
    ):
        assert 0.0 <= util <= 1.0


def test_raw_psychiatrist_utilisation_is_bounded_by_span_not_the_clamp(
    baseline_config: dict,
) -> None:
    # Arrange / Act — recompute the raw pre-clamp ratio by hand to prove the
    # span denominator (not min(1.0, .)) is what keeps utilisation ≤ 1.
    rng = np.random.default_rng(7)
    run_result = run_replication(baseline_config, rng)
    kpis = compute_kpis(run_result, baseline_config)

    busy = _busy_minutes(run_result["patients"], "consult_start", "consult_end")
    capacity = baseline_config["psychiatrist"]["count"]
    raw = busy / (capacity * kpis.operating_span_minutes)

    # Assert — raw already ≤ 1, and the clamp did not bind (equal to raw).
    assert raw <= 1.0
    assert kpis.util_psychiatrist == pytest.approx(raw)


def test_utilisations_within_unit_interval_on_under_loaded_config(
    baseline_config: dict,
) -> None:
    # Arrange — a heavily over-provisioned clinic (20 psychiatrists).
    config = copy.deepcopy(baseline_config)
    config["psychiatrist"]["count"] = 20

    # Act
    rng = np.random.default_rng(42)
    kpis = compute_kpis(run_replication(config, rng), config)

    # Assert
    for util in (
        kpis.util_psychiatrist,
        kpis.util_registration,
        kpis.util_triage,
        kpis.util_pharmacy,
    ):
        assert 0.0 <= util <= 1.0


def test_huge_psychiatrist_count_collapses_psychiatrist_wait_to_zero(
    baseline_config: dict,
) -> None:
    # Arrange — with 100 psychiatrists nobody queues for the consult room.
    config = copy.deepcopy(baseline_config)
    config["psychiatrist"]["count"] = 100

    # Act
    rng = np.random.default_rng(42)
    kpis = compute_kpis(run_replication(config, rng), config)

    # Assert — wait → ~0 (the key M4 degenerate check).
    assert kpis.mean_wait_psychiatrist < 1e-6
    assert kpis.p90_wait_psychiatrist < 1e-6


def test_empty_day_yields_nan_averages_and_zero_utilisations(
    baseline_config: dict,
) -> None:
    # Arrange — everybody no-shows and there are no walk-ins.
    config = copy.deepcopy(baseline_config)
    config["schedule"]["no_show_probability"] = 1.0
    config["walk_ins"]["rate_per_day"] = 0

    # Act — must not raise on a degenerate day.
    rng = np.random.default_rng(42)
    kpis = compute_kpis(run_replication(config, rng), config)

    # Assert — nobody seen; averages/service level NaN; utilisations 0.0.
    assert kpis.num_seen == 0
    assert math.isnan(kpis.mean_wait_psychiatrist)
    assert math.isnan(kpis.p90_wait_psychiatrist)
    assert math.isnan(kpis.mean_time_in_clinic)
    assert math.isnan(kpis.service_level_within_30min)
    assert kpis.util_psychiatrist == 0.0
    assert kpis.util_registration == 0.0
    assert kpis.util_triage == 0.0
    assert kpis.util_pharmacy == 0.0


def test_waits_are_non_negative_and_p90_at_least_mean_on_baseline(
    baseline_config: dict,
) -> None:
    # Arrange / Act
    rng = np.random.default_rng(42)
    run_result = run_replication(baseline_config, rng)
    kpis = compute_kpis(run_result, baseline_config)

    # Assert — waits never negative; p90 ≥ mean ≥ 0 on a normal loaded day.
    assert min(run_result["waits"]) >= 0.0
    assert kpis.p90_wait_psychiatrist >= kpis.mean_wait_psychiatrist >= 0.0


def test_compute_kpis_is_deterministic_for_identical_inputs(
    baseline_config: dict,
) -> None:
    # Arrange — one run result, computed twice.
    rng = np.random.default_rng(123)
    run_result = run_replication(baseline_config, rng)

    # Act
    first = compute_kpis(run_result, baseline_config)
    second = compute_kpis(run_result, baseline_config)

    # Assert — pure function → identical dataclass values.
    assert first == second
