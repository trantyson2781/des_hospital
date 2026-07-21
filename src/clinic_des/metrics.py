"""Pure KPI aggregation for one operating day (M4).

Turns the per-patient records and counts that ``run_replication`` already
produces (`PLAN.md §5.3`) into the full `§7` primary KPI set for a **single
replication**: mean and 90th-percentile psychiatrist wait, mean time in clinic,
utilisation of every resource, throughput counts, and service level (share of
seen patients consulting within 30 minutes of arrival).

This module is deliberately **pure and SimPy-free**: every function is a plain
aggregation over the data structures ``clinic.py`` hands back, so the KPI layer
is unit-testable in isolation and reusable by M5 (replications + CIs). It never
imports ``simpy`` and never touches global ``np.random``; NumPy is used only for
``percentile`` and ``mean``.

Empty-day semantics (e.g. no-show probability 1.0): averages, p90, and service
level return ``MEAN_EMPTY`` (``nan``, rendered ``n/a`` by the CLI); utilisations
return ``0.0`` — the honest measurement of a resource that was never used. This
NaN convention deliberately differs from the run dict's ``0.0`` ``mean_wait``
sentinel, which is kept only for M3 back-compat.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.stats import t as t_dist

from clinic_des.entities import Patient

# Service-level threshold: a patient is "seen promptly" if the consult starts
# within this many minutes of arrival (PLAN.md §7).
WITHIN_MINUTES_THRESHOLD = 30.0

# Sentinel returned when an average / percentile / service level is undefined
# because the sample is empty (rendered "n/a" by the CLI).
MEAN_EMPTY = float("nan")


@dataclass(frozen=True)
class KPIs:
    """Primary KPIs for one operating day (single replication, `PLAN.md §7`).

    Averages, ``p90_wait_psychiatrist`` and ``service_level_within_30min`` are
    ``MEAN_EMPTY`` (NaN) when their underlying sample is empty. Utilisations are
    always real numbers in ``[0, 1]`` (``0.0`` for an unused resource).
    """

    mean_wait_psychiatrist: float
    p90_wait_psychiatrist: float
    mean_time_in_clinic: float
    util_psychiatrist: float
    util_registration: float
    util_triage: float
    util_pharmacy: float
    num_scheduled: int
    num_seen: int
    num_no_shows: int
    num_walk_ins: int
    num_arrived_after_close: int
    service_level_within_30min: float
    horizon_minutes: float
    operating_span_minutes: float


def percentile(values: list[float], q: float) -> float:
    """The ``q``-th percentile of ``values`` (NumPy linear interpolation).

    Returns ``MEAN_EMPTY`` for an empty sample so callers never crash on a
    degenerate day.
    """
    if not values:
        return MEAN_EMPTY
    return float(np.percentile(values, q, method="linear"))


def _busy_minutes(records: list[Patient], start_attr: str, end_attr: str) -> float:
    """Total busy server-minutes for one resource over ``records``.

    Sums ``end − start`` for every record whose START attribute is not ``None``.
    The None guard excludes patients who skipped the stage (triage-skippers,
    pharmacy-skippers), so their absent timestamps never enter the busy total.
    Because a resource is busy exactly while it is held (service == busy, no
    seized-idle state), this sum is the resource's exact busy-time.
    """
    busy = 0.0
    for record in records:
        start = getattr(record, start_attr)
        if start is None:
            continue
        busy += getattr(record, end_attr) - start
    return busy


def _utilisation(busy: float, capacity: int, span: float) -> float:
    """Utilisation = ``busy / (capacity × span)`` clamped to ``[0, 1]``.

    Returns ``0.0`` when ``span`` or ``capacity`` is 0 (no work was possible), so
    there is never a division by zero. The clamp is defensive only: with
    ``span = max(horizon, makespan)`` the raw ratio is already ``≤ 1`` by
    construction.
    """
    if span <= 0 or capacity <= 0:
        return 0.0
    return min(1.0, max(0.0, busy / (capacity * span)))


def _operating_span(records: list[Patient], horizon: float) -> float:
    """The denominator time base ``T`` shared by every utilisation.

    ``T = max(horizon, makespan)`` where ``makespan`` is the latest departure.
    Bounding total per-server service by ``T`` guarantees ``util ∈ [0, 1]`` for
    any config (including the over-capacity baseline), while ``max(horizon, ·)``
    still measures under-loaded resources against the full scheduled day. Returns
    ``horizon`` when there are no records.
    """
    departures = [r.depart_time for r in records if r.depart_time is not None]
    if not departures:
        return horizon
    return max(horizon, max(departures))


def _times_in_clinic(records: list[Patient]) -> list[float]:
    """Time in clinic (``depart − arrival``) for every record that departed."""
    return [
        r.depart_time - r.arrival_time
        for r in records
        if r.depart_time is not None
    ]


def _service_level(records: list[Patient], threshold: float) -> float:
    """Fraction of *seen* patients whose consult started within ``threshold``.

    Denominator is ``len(records)`` — every record reached the consult, so this
    equals ``num_seen``. Returns ``MEAN_EMPTY`` when nobody was seen.
    """
    seen = [r for r in records if r.consult_start is not None]
    if not seen:
        return MEAN_EMPTY
    within = sum(
        1 for r in seen if (r.consult_start - r.arrival_time) <= threshold
    )
    return within / len(seen)


def compute_kpis(run_result: dict, config: dict) -> KPIs:
    """Aggregate one replication's run result into the `§7` KPI set (pure).

    Reads the per-patient records, the psychiatrist wait series, and the count
    keys from ``run_result``; reads resource capacities and the horizon from
    ``config``. The operating span is computed once and reused as the denominator
    time base for every utilisation, guaranteeing each is in ``[0, 1]``.
    """
    records: list[Patient] = run_result["patients"]
    waits: list[float] = run_result["waits"]
    horizon = float(config["run"]["horizon_minutes"])
    span = _operating_span(records, horizon)

    mean_wait = float(np.mean(waits)) if waits else MEAN_EMPTY
    times = _times_in_clinic(records)
    mean_time = float(np.mean(times)) if times else MEAN_EMPTY

    return KPIs(
        mean_wait_psychiatrist=mean_wait,
        p90_wait_psychiatrist=percentile(waits, 90),
        mean_time_in_clinic=mean_time,
        util_psychiatrist=_utilisation(
            _busy_minutes(records, "consult_start", "consult_end"),
            config["psychiatrist"]["count"],
            span,
        ),
        util_registration=_utilisation(
            _busy_minutes(records, "reg_start", "reg_end"),
            config["registration"]["count"],
            span,
        ),
        util_triage=_utilisation(
            _busy_minutes(records, "triage_start", "triage_end"),
            config["triage"]["count"],
            span,
        ),
        util_pharmacy=_utilisation(
            _busy_minutes(records, "pharmacy_start", "pharmacy_end"),
            config["pharmacy"]["count"],
            span,
        ),
        num_scheduled=run_result["scheduled"],
        num_seen=run_result["num_seen"],
        num_no_shows=run_result["no_shows"],
        num_walk_ins=run_result["walk_ins"],
        num_arrived_after_close=run_result["arrived_after_close"],
        service_level_within_30min=_service_level(
            records, WITHIN_MINUTES_THRESHOLD
        ),
        horizon_minutes=horizon,
        operating_span_minutes=span,
    )


# --------------------------------------------------------------------------- #
# M5: aggregation across replications (means + 95% confidence intervals).
#
# Each replication contributes ONE value per metric (its per-rep KPI — NOT a
# per-patient value); ``aggregate_kpis`` averages those per-rep values and puts a
# 95% CI around the mean. This is the whole point of replications: the sample is
# the set of independent days, so the CI reflects day-to-day variability, not
# within-day patient spread.
# --------------------------------------------------------------------------- #

# Two-sided confidence level for the reported interval, and the upper-tail
# quantile it implies (0.975 for 95%). Derived so the level is the single knob.
CONFIDENCE_LEVEL = 0.95
CI_UPPER_QUANTILE = 1.0 - (1.0 - CONFIDENCE_LEVEL) / 2.0

# KPI fields aggregated across replications. Continuous headline metrics plus the
# throughput counts (reported as per-day means). ``horizon_minutes`` (a constant)
# and ``operating_span_minutes`` (a run diagnostic) are intentionally excluded
# from the CI set — they are not reportable per-scenario KPIs.
AGGREGATED_FIELDS = (
    "mean_wait_psychiatrist",
    "p90_wait_psychiatrist",
    "mean_time_in_clinic",
    "util_psychiatrist",
    "util_registration",
    "util_triage",
    "util_pharmacy",
    "service_level_within_30min",
    "num_scheduled",
    "num_seen",
    "num_no_shows",
    "num_walk_ins",
    "num_arrived_after_close",
)


@dataclass(frozen=True)
class MetricCI:
    """One KPI aggregated over replications: mean and its 95% CI.

    ``n`` is the number of replications that contributed a non-NaN value.
    ``half_width`` (and hence a real ``low``/``high``) is ``MEAN_EMPTY`` (NaN)
    when the CI is undefined — either ``n == 1`` (a CI needs ≥ 2 points) or
    ``n == 0`` (no valid data). For ``n == 1`` ``low``/``high`` collapse to the
    single mean; for ``n == 0`` every field is NaN.
    """

    mean: float
    half_width: float
    low: float
    high: float
    n: int


@dataclass(frozen=True)
class AggregatedKPIs:
    """Per-KPI ``MetricCI`` aggregation across ``num_replications`` days.

    Holds one ``MetricCI`` for each field in ``AGGREGATED_FIELDS`` (the headline
    continuous KPIs plus the throughput counts as per-day means).
    """

    mean_wait_psychiatrist: MetricCI
    p90_wait_psychiatrist: MetricCI
    mean_time_in_clinic: MetricCI
    util_psychiatrist: MetricCI
    util_registration: MetricCI
    util_triage: MetricCI
    util_pharmacy: MetricCI
    service_level_within_30min: MetricCI
    num_scheduled: MetricCI
    num_seen: MetricCI
    num_no_shows: MetricCI
    num_walk_ins: MetricCI
    num_arrived_after_close: MetricCI
    num_replications: int


def _t_critical(df: int) -> float:
    """Student-t critical value at ``CI_UPPER_QUANTILE`` for ``df`` d.o.f.

    Uses ``scipy.stats.t.ppf`` for an exact quantile (chosen over a hand-rolled
    table for honesty on a project whose selling point is statistical rigour).
    """
    return float(t_dist.ppf(CI_UPPER_QUANTILE, df))


def _aggregate_field(values: list[float]) -> MetricCI:
    """Mean + 95% t-CI over ``values``, ignoring NaN entries.

    Drops NaN reps (e.g. a degenerate empty day) and sets ``n`` to the count of
    valid values. With ``n == 0`` everything is NaN; with ``n == 1`` the CI is
    undefined (``half_width`` NaN, interval collapsed to the mean). Otherwise the
    half-width is ``t(0.975, n-1) · s / √n`` with ``s`` the sample std (ddof=1).
    """
    valid = [float(v) for v in values if not math.isnan(float(v))]
    n = len(valid)
    if n == 0:
        return MetricCI(MEAN_EMPTY, MEAN_EMPTY, MEAN_EMPTY, MEAN_EMPTY, 0)
    mean = float(np.mean(valid))
    if n == 1:
        return MetricCI(mean, MEAN_EMPTY, mean, mean, 1)
    std = float(np.std(valid, ddof=1))
    half_width = float(_t_critical(n - 1) * std / math.sqrt(n))
    return MetricCI(mean, half_width, mean - half_width, mean + half_width, n)


def aggregate_kpis(kpis_list: list[KPIs]) -> AggregatedKPIs:
    """Aggregate per-replication ``KPIs`` into means with 95% CIs (pure).

    For every field in ``AGGREGATED_FIELDS`` this takes the mean OVER
    REPLICATIONS — each ``KPIs`` in ``kpis_list`` contributes exactly one value —
    and wraps it in a ``MetricCI``. NaN reps are dropped per-field (see
    ``_aggregate_field``). Raises ``ValueError`` on an empty list.
    """
    if not kpis_list:
        raise ValueError("aggregate_kpis requires at least one KPIs record")
    aggregated = {
        name: _aggregate_field([getattr(kpis, name) for kpis in kpis_list])
        for name in AGGREGATED_FIELDS
    }
    return AggregatedKPIs(num_replications=len(kpis_list), **aggregated)
