"""Unit + integration tests for the M5 replication aggregation layer.

Covers ``aggregate_kpis`` / ``MetricCI`` / ``AggregatedKPIs`` (`build_plan.md`
"M5 design notes" + `PLAN.md §10` "run at least 30 independent days; report means
with 95% CIs"). The load-bearing checks: the reported mean is over
REPLICATIONS (each rep = one value), the CI half-width is the exact
``t(0.975, n-1) · s/√n`` with the sample std (ddof=1), the interval narrows as
reps grow, aggregation is deterministic under a fixed top-level seed, and NaN
(degenerate empty-day) reps are dropped rather than counted as zero.

All statistical expectations are recomputed independently (``statistics`` +
``scipy.stats.t``) so a ddof/quantile/df regression in ``metrics.py`` fails here.
"""

from __future__ import annotations

import math
import statistics

import numpy as np
import pytest
from scipy.stats import t as t_dist

from clinic_des.clinic import run_replication
from clinic_des.metrics import (
    AGGREGATED_FIELDS,
    CI_UPPER_QUANTILE,
    AggregatedKPIs,
    KPIs,
    MetricCI,
    aggregate_kpis,
    compute_kpis,
)


# ---------------------------------------------------------------------------
# Builders — hand-made KPIs records (no SimPy), and real per-rep pipelines.
# ---------------------------------------------------------------------------


def _kpis(**overrides: float) -> KPIs:
    """A full ``KPIs`` record with sane defaults; override any field by name.

    Every field is required by the frozen dataclass, so this fills them all and
    lets a test vary only the field under test (e.g. ``mean_wait_psychiatrist``).
    """
    defaults: dict[str, float] = {
        "mean_wait_psychiatrist": 100.0,
        "p90_wait_psychiatrist": 150.0,
        "mean_time_in_clinic": 120.0,
        "util_psychiatrist": 0.9,
        "util_registration": 0.5,
        "util_triage": 0.4,
        "util_pharmacy": 0.3,
        "num_scheduled": 96,
        "num_seen": 80,
        "num_no_shows": 16,
        "num_walk_ins": 6,
        "num_arrived_after_close": 1,
        "service_level_within_30min": 0.7,
        "horizon_minutes": 510.0,
        "operating_span_minutes": 540.0,
    }
    defaults.update(overrides)
    return KPIs(**defaults)


def _kpis_list_from_seed(config: dict, seed: int, reps: int) -> list[KPIs]:
    """Per-rep ``KPIs`` from ``reps`` independent seeded replications.

    Reuses the exact ``SeedSequence(seed).spawn`` seam ``main._run_replications``
    uses, so the per-rep seeds (and thus the aggregate) are reproducible.
    """
    children = np.random.SeedSequence(seed).spawn(reps)
    return [
        compute_kpis(run_replication(config, np.random.default_rng(child)), config)
        for child in children
    ]


def _expected_half_width(values: list[float]) -> float:
    """Independent reference: ``t(0.975, n-1) · s/√n`` with ``s`` = std ddof=1."""
    n = len(values)
    std = statistics.stdev(values)  # sample std, ddof=1
    return float(t_dist.ppf(CI_UPPER_QUANTILE, n - 1)) * std / math.sqrt(n)


# ===========================================================================
# 1. The mean is over REPLICATIONS, not patients (load-bearing correctness).
# ===========================================================================


def test_mean_is_over_replications_not_pooled_per_patient() -> None:
    # Arrange — four hand-made reps with known per-rep mean psychiatrist waits.
    per_rep_waits = [120.0, 90.0, 150.0, 108.0]
    kpis_list = [_kpis(mean_wait_psychiatrist=w) for w in per_rep_waits]

    # Act
    agg = aggregate_kpis(kpis_list)

    # Assert — exactly statistics.mean of the FOUR per-rep values (n == reps).
    assert agg.mean_wait_psychiatrist.mean == pytest.approx(
        statistics.mean(per_rep_waits)
    )
    assert agg.mean_wait_psychiatrist.n == len(per_rep_waits)
    assert agg.num_replications == len(per_rep_waits)


# ===========================================================================
# 2. CI half-width formula: t(0.975, n-1) · s/√n; low/high = mean ∓ half_width.
# ===========================================================================


def test_ci_half_width_matches_t_distribution_formula() -> None:
    # Arrange — a field with known values across five reps.
    values = [40.0, 55.0, 52.0, 47.0, 61.0]
    kpis_list = [_kpis(mean_wait_psychiatrist=v) for v in values]

    # Act
    metric = aggregate_kpis(kpis_list).mean_wait_psychiatrist

    # Assert — half-width equals the independently computed t-CI half-width, and
    # the interval is symmetric about the mean.
    expected_mean = statistics.mean(values)
    expected_hw = _expected_half_width(values)
    assert metric.mean == pytest.approx(expected_mean)
    assert metric.half_width == pytest.approx(expected_hw)
    assert metric.low == pytest.approx(expected_mean - expected_hw)
    assert metric.high == pytest.approx(expected_mean + expected_hw)
    assert metric.n == len(values)


def test_ci_uses_0975_upper_quantile_for_95_percent_two_sided() -> None:
    # Guards against a 0.95-instead-of-0.975 regression: for n=2 the half-width
    # is t(0.975, 1)·s/√2, NOT t(0.95, 1)·s/√2.
    values = [10.0, 20.0]
    metric = aggregate_kpis(
        [_kpis(mean_wait_psychiatrist=v) for v in values]
    ).mean_wait_psychiatrist

    std = statistics.stdev(values)
    correct = float(t_dist.ppf(0.975, 1)) * std / math.sqrt(2)
    wrong = float(t_dist.ppf(0.95, 1)) * std / math.sqrt(2)

    assert metric.half_width == pytest.approx(correct)
    assert metric.half_width != pytest.approx(wrong)


def test_ci_uses_sample_std_ddof_one_not_population_std() -> None:
    # A ddof=0 (population) std understates the CI. Prove the code uses ddof=1 by
    # showing the half-width matches the ddof=1 form and NOT the ddof=0 form.
    values = [30.0, 42.0, 36.0, 48.0]
    metric = aggregate_kpis(
        [_kpis(mean_wait_psychiatrist=v) for v in values]
    ).mean_wait_psychiatrist

    n = len(values)
    tcrit = float(t_dist.ppf(0.975, n - 1))
    hw_sample = tcrit * statistics.stdev(values) / math.sqrt(n)   # ddof=1
    hw_pop = tcrit * statistics.pstdev(values) / math.sqrt(n)     # ddof=0

    assert metric.half_width == pytest.approx(hw_sample)
    assert metric.half_width != pytest.approx(hw_pop)


# ===========================================================================
# 3. CI narrows as replications increase (real seeded pipeline).
# ===========================================================================


def test_ci_narrows_as_replications_increase(baseline_config: dict) -> None:
    # Arrange — same fixed top-level seed, 10 vs 80 real replications.
    kpis_10 = _kpis_list_from_seed(baseline_config, seed=42, reps=10)
    kpis_80 = _kpis_list_from_seed(baseline_config, seed=42, reps=80)

    # Act
    hw_10 = aggregate_kpis(kpis_10).mean_wait_psychiatrist.half_width
    hw_80 = aggregate_kpis(kpis_80).mean_wait_psychiatrist.half_width

    # Assert — more reps ⇒ tighter interval.
    assert hw_80 < hw_10


# ===========================================================================
# 4. Determinism — same top-level seed ⇒ identical aggregate.
# ===========================================================================


def test_same_top_level_seed_yields_identical_aggregate(
    baseline_config: dict,
) -> None:
    # Arrange — build the per-rep KPIs twice from the same seed/spawn seam.
    first = aggregate_kpis(_kpis_list_from_seed(baseline_config, seed=7, reps=12))
    second = aggregate_kpis(_kpis_list_from_seed(baseline_config, seed=7, reps=12))

    # Assert — frozen-dataclass equality (deep, MetricCI by MetricCI).
    assert first == second


def test_returns_frozen_aggregated_kpis_and_metric_ci() -> None:
    agg = aggregate_kpis([_kpis(), _kpis(mean_wait_psychiatrist=110.0)])

    assert isinstance(agg, AggregatedKPIs)
    assert isinstance(agg.mean_wait_psychiatrist, MetricCI)
    with pytest.raises(Exception):
        agg.num_replications = 0  # frozen
    with pytest.raises(Exception):
        agg.mean_wait_psychiatrist.mean = 0.0  # frozen


# ===========================================================================
# 5. n == 1 edge — mean defined, CI undefined (half_width NaN).
# ===========================================================================


def test_single_replication_has_defined_mean_but_undefined_ci() -> None:
    # Act — a single rep: a CI needs >= 2 points.
    metric = aggregate_kpis([_kpis(mean_wait_psychiatrist=123.0)]).mean_wait_psychiatrist

    # Assert — mean is the single value; half_width NaN; low == high == mean.
    assert metric.mean == pytest.approx(123.0)
    assert metric.n == 1
    assert math.isnan(metric.half_width)
    assert metric.low == pytest.approx(123.0)
    assert metric.high == pytest.approx(123.0)


# ===========================================================================
# 6. NaN-rep handling — degenerate (empty-day NaN) reps are dropped, not zeroed.
# ===========================================================================


def test_nan_reps_are_dropped_and_do_not_bias_the_mean_toward_zero() -> None:
    # Arrange — three valid reps plus one degenerate empty-day rep (NaN metric).
    valid_values = [80.0, 100.0, 120.0]
    kpis_list = [_kpis(mean_wait_psychiatrist=v) for v in valid_values]
    kpis_list.append(_kpis(mean_wait_psychiatrist=float("nan")))

    # Act
    metric = aggregate_kpis(kpis_list).mean_wait_psychiatrist

    # Assert — n counts only valid reps; mean is over the non-NaN values (NOT
    # dragged toward 0 by treating NaN as a zero sample).
    assert metric.n == len(valid_values)
    assert metric.mean == pytest.approx(statistics.mean(valid_values))
    assert metric.half_width == pytest.approx(_expected_half_width(valid_values))


def test_all_nan_reps_yield_nan_mean_and_nan_half_width() -> None:
    # Arrange — every rep degenerate (all-no-show empty days).
    kpis_list = [_kpis(mean_wait_psychiatrist=float("nan")) for _ in range(4)]

    # Act
    metric = aggregate_kpis(kpis_list).mean_wait_psychiatrist

    # Assert — nothing valid: mean and CI all NaN, n == 0.
    assert metric.n == 0
    assert math.isnan(metric.mean)
    assert math.isnan(metric.half_width)
    assert math.isnan(metric.low)
    assert math.isnan(metric.high)


# ===========================================================================
# 7. Empty list — must fail fast.
# ===========================================================================


def test_aggregate_kpis_raises_value_error_on_empty_list() -> None:
    with pytest.raises(ValueError):
        aggregate_kpis([])


# ===========================================================================
# 8. Throughput counts are aggregated as per-day means.
# ===========================================================================


def test_counts_are_aggregated_as_per_day_means() -> None:
    # Arrange — vary the count fields across three reps.
    seen = [78, 82, 80]
    scheduled = [96, 96, 95]
    no_shows = [18, 14, 15]
    kpis_list = [
        _kpis(num_seen=s, num_scheduled=sc, num_no_shows=ns)
        for s, sc, ns in zip(seen, scheduled, no_shows)
    ]

    # Act
    agg = aggregate_kpis(kpis_list)

    # Assert — each count's mean is statistics.mean of the per-rep counts.
    assert agg.num_seen.mean == pytest.approx(statistics.mean(seen))
    assert agg.num_scheduled.mean == pytest.approx(statistics.mean(scheduled))
    assert agg.num_no_shows.mean == pytest.approx(statistics.mean(no_shows))


def test_every_aggregated_field_is_present_as_a_metric_ci() -> None:
    # Guards the AGGREGATED_FIELDS ⇄ AggregatedKPIs field wiring.
    agg = aggregate_kpis([_kpis(), _kpis(mean_wait_psychiatrist=110.0)])

    for name in AGGREGATED_FIELDS:
        metric = getattr(agg, name)
        assert isinstance(metric, MetricCI)
        assert metric.n == 2
