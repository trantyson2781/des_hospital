"""Pure-layer tests for the M8 steady-state ward KPIs (``ward_metrics.py``).

These are the SimPy-free, load-bearing checks: the occupancy interval-overlap
integral is verified against a HAND-BUILT ``AdmissionRecord`` list whose expected
value is computed by hand (straddler admitted before warm-up, resident past the
horizon, a turned-away and a censored record), the bookkeeping invariant and the
delay split are asserted on the same construction, and the cross-replication
aggregator is exercised on hand-built ``WardKPIs`` lists. Also guards the module's
purity contract (no SimPy, no global NumPy RNG). Maps to §10 rows 7, 9, 10 and the
``ward_metrics`` purity note. No SimPy is run here, so every test is sub-millisecond.
"""

from __future__ import annotations

import math
import re
import statistics
from pathlib import Path

import numpy as np
import pytest

import clinic_des.ward as ward_mod
import clinic_des.ward_metrics as wm_mod
from clinic_des.metrics import MEAN_EMPTY
from clinic_des.ward import AdmissionRecord
from clinic_des.ward_metrics import (
    WARD_AGGREGATED_FIELDS,
    WardKPIs,
    aggregate_ward_kpis,
    compute_ward_kpis,
)


# --------------------------------------------------------------------------- #
# Row 9 + 7: occupancy interval-overlap integral + bookkeeping + delay split,
# on a HAND-BUILT record list whose expected KPIs are computed by hand.
# --------------------------------------------------------------------------- #
#
# Window: warmup W=10, horizon H=20, N=3 beds  ->  observation_days = 10, N*obs=30.
#
#   (a) straddler   arrival=4  bed[5,15]    admitted BEFORE warm-up, resident IN
#                                            -> overlap [max(5,10), min(15,20)] = 5
#   (b) past-horizon arrival=12 bed[12,25]  resident PAST the horizon
#                                            -> overlap [12, min(25,20)]        = 8
#   (c) turned away  arrival=13  (no bed)    contributes 0 to occupancy
#   (d) censored     arrival=14  (no bed)    contributes 0 to occupancy
#   (e) immediate    arrival=11  bed[11,16]  delay 0 -> overlap                 = 5
#   (f) delayed      arrival=12  bed[14,18]  delay 2 -> overlap                 = 4
#
# occupied bed-days = 5 + 8 + 5 + 4 = 22  ->  occupancy = 22 / 30.
# window arrivals (arrival >= 10): b, c, d, e, f = 5   (the straddler is excluded)
#   admitted = {b, e, f} = 3 ; turned_away = {c} = 1 ; censored = {d} = 1
#   delays   = [0 (b), 0 (e), 2 (f)]  (immediate included, censored excluded)


def _hand_built_run_result() -> dict:
    records = [
        AdmissionRecord(
            id=1, arrival_time=4.0, bed_start=5.0, discharge_time=15.0, los_days=10.0
        ),  # (a) straddler admitted before warm-up
        AdmissionRecord(
            id=2, arrival_time=12.0, bed_start=12.0, discharge_time=25.0, los_days=13.0
        ),  # (b) resident past horizon
        AdmissionRecord(id=3, arrival_time=13.0, turned_away=True),  # (c)
        AdmissionRecord(id=4, arrival_time=14.0),  # (d) censored (waiting at horizon)
        AdmissionRecord(
            id=5, arrival_time=11.0, bed_start=11.0, discharge_time=16.0, los_days=5.0
        ),  # (e) immediate
        AdmissionRecord(
            id=6, arrival_time=12.0, bed_start=14.0, discharge_time=18.0, los_days=4.0
        ),  # (f) delayed by 2 days
    ]
    return {
        "records": records,
        "num_beds": 3,
        "horizon_days": 20.0,
        "warmup_days": 10.0,
    }


def test_compute_ward_kpis_rejects_non_positive_observation_window():
    # The pure layer self-enforces warmup < horizon (main's CLI validator normally
    # guarantees it) so a degenerate window fails fast instead of dividing by <= 0.
    run_result = _hand_built_run_result()
    run_result["warmup_days"] = run_result["horizon_days"]  # obs == 0

    with pytest.raises(ValueError, match="observation window must be positive"):
        compute_ward_kpis(run_result)


def test_occupancy_equals_hand_computed_overlap_integral():
    # Arrange
    run_result = _hand_built_run_result()

    # Act
    kpis = compute_ward_kpis(run_result)

    # Assert — 22 occupied bed-days over N*obs = 3*10 = 30.
    assert kpis.occupancy_rate == pytest.approx(22.0 / 30.0)
    assert 0.0 <= kpis.occupancy_rate <= 1.0
    assert kpis.observation_days == pytest.approx(10.0)


def test_straddler_and_past_horizon_records_are_clamped_to_window():
    # A straddler contributes only its POST-warm-up bed-days; a past-horizon
    # resident only up to the horizon. If either were counted whole, occupancy
    # would be (10 + 13 + 5 + 4)/30 = 32/30 > 1.
    kpis = compute_ward_kpis(_hand_built_run_result())
    assert kpis.occupancy_rate < 1.0
    assert kpis.occupancy_rate == pytest.approx(22.0 / 30.0)


def test_bookkeeping_invariant_holds_on_hand_built_records():
    # Arrange / Act
    kpis = compute_ward_kpis(_hand_built_run_result())

    # Assert — the straddler (arrival before warm-up) is NOT a window arrival.
    assert kpis.num_arrivals == 5
    assert kpis.num_admitted == 3
    assert kpis.num_turned_away == 1
    assert kpis.num_censored == 1
    assert (
        kpis.num_arrivals
        == kpis.num_admitted + kpis.num_turned_away + kpis.num_censored
    )


def test_delay_split_includes_immediates_excludes_censored():
    # delays are [0, 0, 2]: immediate admits (0) counted, delayed (2) counted,
    # censored + turned-away excluded, straddler (pre-warm-up) excluded.
    kpis = compute_ward_kpis(_hand_built_run_result())

    assert kpis.mean_admission_delay_days == pytest.approx(2.0 / 3.0)
    assert kpis.p90_admission_delay_days == pytest.approx(
        float(np.percentile([0.0, 0.0, 2.0], 90))
    )
    assert kpis.turn_away_rate == pytest.approx(1.0 / 5.0)
    assert kpis.throughput_admitted_per_day == pytest.approx(3.0 / 10.0)


def test_empty_window_yields_nan_delay_and_turn_away():
    # No window arrivals -> delay/turn-away are NaN (MEAN_EMPTY); occupancy real.
    run_result = {
        "records": [
            # single resident from before the window, still holding a bed inside it
            AdmissionRecord(
                id=1, arrival_time=1.0, bed_start=1.0, discharge_time=30.0, los_days=29.0
            )
        ],
        "num_beds": 2,
        "horizon_days": 20.0,
        "warmup_days": 10.0,
    }
    kpis = compute_ward_kpis(run_result)

    assert kpis.num_arrivals == 0
    assert math.isnan(kpis.mean_admission_delay_days)
    assert math.isnan(kpis.p90_admission_delay_days)
    assert math.isnan(kpis.turn_away_rate)
    # one bed busy for the whole 10-day window over 2 beds -> 10 / (2*10) = 0.5
    assert kpis.occupancy_rate == pytest.approx(0.5)


def test_turned_away_and_censored_records_add_zero_occupancy():
    # A window of only non-bed-occupying records -> occupancy exactly 0.
    run_result = {
        "records": [
            AdmissionRecord(id=1, arrival_time=12.0, turned_away=True),
            AdmissionRecord(id=2, arrival_time=13.0),  # censored
        ],
        "num_beds": 4,
        "horizon_days": 20.0,
        "warmup_days": 10.0,
    }
    kpis = compute_ward_kpis(run_result)

    assert kpis.occupancy_rate == 0.0
    assert kpis.num_turned_away == 1
    assert kpis.num_censored == 1
    assert kpis.turn_away_rate == pytest.approx(0.5)


# --------------------------------------------------------------------------- #
# Row 10: aggregation across replications (means + 95% CIs).
# --------------------------------------------------------------------------- #


def _make_kpi(**overrides) -> WardKPIs:
    """A WardKPIs with sensible defaults; override any field for a test."""
    base = dict(
        occupancy_rate=0.85,
        mean_admission_delay_days=0.28,
        p90_admission_delay_days=0.9,
        turn_away_rate=0.03,
        throughput_admitted_per_day=2.4,
        num_arrivals=1000,
        num_admitted=960,
        num_turned_away=40,
        num_censored=5,
        num_beds=20,
        observation_days=365.0,
    )
    base.update(overrides)
    return WardKPIs(**base)


def test_aggregate_mean_matches_statistics_mean():
    # Arrange
    occupancies = [0.80, 0.90, 0.85]
    kpis_list = [_make_kpi(occupancy_rate=o) for o in occupancies]

    # Act
    agg = aggregate_ward_kpis(kpis_list)

    # Assert
    assert agg.num_replications == 3
    assert agg.occupancy_rate.mean == pytest.approx(statistics.mean(occupancies))
    assert set(WARD_AGGREGATED_FIELDS) <= set(vars(agg))


def test_ci_half_width_narrows_with_more_replications():
    # Same spread, more reps -> smaller t-CI half-width (t*std/sqrt(n)).
    small = [_make_kpi(occupancy_rate=o) for o in (0.80, 0.90)]
    large = [_make_kpi(occupancy_rate=o) for o in (0.80, 0.90) * 6]

    agg_small = aggregate_ward_kpis(small)
    agg_large = aggregate_ward_kpis(large)

    assert agg_large.occupancy_rate.half_width < agg_small.occupancy_rate.half_width


def test_single_replication_has_nan_half_width():
    agg = aggregate_ward_kpis([_make_kpi(occupancy_rate=0.85)])

    assert agg.num_replications == 1
    assert agg.occupancy_rate.mean == pytest.approx(0.85)
    assert math.isnan(agg.occupancy_rate.half_width)


def test_aggregate_empty_list_raises_value_error():
    with pytest.raises(ValueError):
        aggregate_ward_kpis([])


def test_aggregate_drops_nan_reps_per_field():
    # A degenerate rep (NaN turn-away) is dropped for that field only.
    kpis_list = [
        _make_kpi(turn_away_rate=0.02),
        _make_kpi(turn_away_rate=MEAN_EMPTY),
        _make_kpi(turn_away_rate=0.04),
    ]
    agg = aggregate_ward_kpis(kpis_list)

    assert agg.turn_away_rate.n == 2
    assert agg.turn_away_rate.mean == pytest.approx(0.03)
    # occupancy had no NaNs, so all three reps contribute.
    assert agg.occupancy_rate.n == 3


# --------------------------------------------------------------------------- #
# Purity contract: ward_metrics is SimPy-free and never touches a global RNG;
# ward.py threads randomness explicitly (only the type annotation references
# np.random). Maps to the row-5 "no global np.random in ward*.py" clause.
# --------------------------------------------------------------------------- #


def test_ward_metrics_module_is_simpy_and_numpy_free():
    src = Path(wm_mod.__file__).read_text(encoding="utf-8")
    assert "simpy" not in src
    assert "np.random" not in src
    assert "import numpy" not in src


def test_ward_module_uses_no_global_numpy_rng():
    src = Path(ward_mod.__file__).read_text(encoding="utf-8")
    # The only ``np.random.X`` reference allowed is the ``Generator`` type hint;
    # any global-RNG call (rand/normal/seed/exponential/...) would appear here.
    referenced = set(re.findall(r"np\.random\.(\w+)", src))
    assert referenced <= {"Generator"}, f"unexpected np.random usage: {referenced}"
