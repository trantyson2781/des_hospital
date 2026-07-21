"""Pure KPI aggregation for the steady-state inpatient ward (M8 — extension A).

Turns the raw ``AdmissionRecord`` list ``run_ward_replication`` produces into the
ward KPI set: **occupancy** (time-average busy beds), **admission delays** (mean
and 90th percentile), **turn-away rate**, and **throughput**.

This module is deliberately **pure and SimPy-free** — every function is a plain
aggregation over the run-result dict, so the ward KPI layer is unit-testable in
isolation and reusable across replications. It **imports** ``percentile``,
``_aggregate_field``, ``MetricCI`` and ``MEAN_EMPTY`` from ``metrics`` (reusing the
clinic's percentile helper and Student-t CI math) but never modifies that module.

Two load-bearing modelling decisions live here:

- **Warm-up (deletion) period.** The ward is non-terminating: it has a stationary
  distribution but starts empty, so the initial low-occupancy transient biases
  estimates down. Statistics are taken over ``[warmup_days, horizon_days]``; the
  first ``warmup_days`` are discarded. (The terminating clinic needs no warm-up —
  this is the deliberate teaching contrast of ``PLAN.md §7``.)
- **Occupancy is a time-average interval-overlap integral**, NOT a per-patient
  mean: for each record the bed-time overlapping the observation window is
  ``min(discharge, H) − max(bed_start, W)`` (clamped at 0). Summed over ALL
  records — including straddlers admitted during warm-up and residents past the
  horizon — and divided by ``N × (H − W)``. This equals ``∫ B(t) dt / (N·obs)``
  and is guaranteed in ``[0, 1]``.

Time unit is **DAYS** throughout (delays stored in days; the CLI also prints hours).
"""

from __future__ import annotations

from dataclasses import dataclass

from clinic_des.metrics import (
    MEAN_EMPTY,
    MetricCI,
    _aggregate_field,
    percentile,
)

# 90th percentile for the admission-delay tail metric.
DELAY_PERCENTILE = 90.0


@dataclass(frozen=True)
class WardKPIs:
    """Ward KPIs for one steady-state replication (over the post-warm-up window).

    ``mean_admission_delay_days`` and ``p90_admission_delay_days`` are
    ``MEAN_EMPTY`` (NaN) when no window arrival was admitted; ``turn_away_rate`` is
    ``MEAN_EMPTY`` when there were no window arrivals. ``occupancy_rate`` is always
    a real number in ``[0, 1]``.
    """

    occupancy_rate: float
    mean_admission_delay_days: float
    p90_admission_delay_days: float
    turn_away_rate: float
    throughput_admitted_per_day: float
    num_arrivals: int
    num_admitted: int
    num_turned_away: int
    num_censored: int
    num_beds: int
    observation_days: float


def _occupied_bed_days(records: list, warmup: float, horizon: float) -> float:
    """Total bed-days occupied within ``[warmup, horizon]`` (overlap integral).

    Iterates **all** records (straddlers included). A record that never occupied a
    bed (turned away or censored-while-waiting) has ``bed_start is None`` and
    contributes nothing. Otherwise the contribution is the overlap of its
    ``[bed_start, discharge_time]`` interval with the window, clamped at 0.
    """
    total = 0.0
    for record in records:
        if record.bed_start is None:
            continue
        start = max(record.bed_start, warmup)
        end = min(record.discharge_time, horizon)
        total += max(0.0, end - start)
    return total


def _classify_window_arrivals(records: list, warmup: float) -> dict:
    """Split arrivals in ``[warmup, ∞)`` into admitted / turned-away / censored.

    Each window arrival is exactly one of: turned away (``turned_away``); admitted
    (got a bed — ``delay = bed_start − arrival``, immediates contribute 0); or
    censored (never turned away, never got a bed — still waiting at the horizon,
    excluded from delay stats). Returns the delay list plus the four counts.
    """
    delays: list[float] = []
    num_arrivals = num_admitted = num_turned_away = num_censored = 0
    for record in records:
        if record.arrival_time < warmup:
            continue
        num_arrivals += 1
        if record.turned_away:
            num_turned_away += 1
        elif record.bed_start is not None:
            num_admitted += 1
            delays.append(record.bed_start - record.arrival_time)
        else:
            num_censored += 1
    return {
        "delays": delays,
        "num_arrivals": num_arrivals,
        "num_admitted": num_admitted,
        "num_turned_away": num_turned_away,
        "num_censored": num_censored,
    }


def compute_ward_kpis(run_result: dict) -> WardKPIs:
    """Aggregate one ward replication's records into the ward KPI set (pure).

    Occupancy is the interval-overlap integral over ALL records / ``(N·obs)`` with
    ``obs = horizon − warmup``. Delay/turn-away statistics are computed over
    *window* arrivals only (``arrival_time >= warmup``). Verifies the bookkeeping
    invariant ``num_arrivals == num_admitted + num_turned_away + num_censored``.
    """
    records = run_result["records"]
    num_beds = run_result["num_beds"]
    horizon = run_result["horizon_days"]
    warmup = run_result["warmup_days"]
    observation_days = horizon - warmup
    # Self-enforce the precondition so this reusable pure layer does not divide by a
    # non-positive window if called outside main's validated CLI (which guarantees
    # warmup < horizon). Fail fast rather than emit a garbage/inf KPI.
    if observation_days <= 0:
        raise ValueError(
            f"observation window must be positive: horizon_days ({horizon}) must "
            f"exceed warmup_days ({warmup})"
        )

    occupied = _occupied_bed_days(records, warmup, horizon)
    occupancy_rate = occupied / (num_beds * observation_days)

    split = _classify_window_arrivals(records, warmup)
    num_arrivals = split["num_arrivals"]
    num_admitted = split["num_admitted"]
    if num_arrivals != num_admitted + split["num_turned_away"] + split["num_censored"]:
        raise ValueError(
            "ward bookkeeping invariant violated: "
            f"{num_arrivals} != {num_admitted} + {split['num_turned_away']} "
            f"+ {split['num_censored']}"
        )

    delays = split["delays"]
    mean_delay = (sum(delays) / len(delays)) if delays else MEAN_EMPTY
    turn_away_rate = (
        split["num_turned_away"] / num_arrivals if num_arrivals else MEAN_EMPTY
    )

    return WardKPIs(
        occupancy_rate=occupancy_rate,
        mean_admission_delay_days=mean_delay,
        p90_admission_delay_days=percentile(delays, DELAY_PERCENTILE),
        turn_away_rate=turn_away_rate,
        throughput_admitted_per_day=num_admitted / observation_days,
        num_arrivals=num_arrivals,
        num_admitted=num_admitted,
        num_turned_away=split["num_turned_away"],
        num_censored=split["num_censored"],
        num_beds=num_beds,
        observation_days=observation_days,
    )


# --------------------------------------------------------------------------- #
# Aggregation across replications (means + 95% CIs), reusing the clinic's
# ``_aggregate_field`` (Student-t CI, NaN-dropping). Each replication contributes
# ONE value per field — the CI reflects run-to-run variability.
# --------------------------------------------------------------------------- #

# Ward KPI fields aggregated across replications. The continuous headline metrics
# plus the arrival/admission/turn-away counts (reported as per-rep means).
# ``num_censored`` (a run diagnostic), ``num_beds`` (a constant) and
# ``observation_days`` (a constant) are intentionally excluded.
WARD_AGGREGATED_FIELDS = (
    "occupancy_rate",
    "mean_admission_delay_days",
    "p90_admission_delay_days",
    "turn_away_rate",
    "throughput_admitted_per_day",
    "num_arrivals",
    "num_admitted",
    "num_turned_away",
)


@dataclass(frozen=True)
class AggregatedWardKPIs:
    """Per-KPI ``MetricCI`` aggregation across ``num_replications`` ward runs.

    Holds one ``MetricCI`` for each field in ``WARD_AGGREGATED_FIELDS``.
    """

    occupancy_rate: MetricCI
    mean_admission_delay_days: MetricCI
    p90_admission_delay_days: MetricCI
    turn_away_rate: MetricCI
    throughput_admitted_per_day: MetricCI
    num_arrivals: MetricCI
    num_admitted: MetricCI
    num_turned_away: MetricCI
    num_replications: int


def aggregate_ward_kpis(kpis_list: list[WardKPIs]) -> AggregatedWardKPIs:
    """Aggregate per-replication ``WardKPIs`` into means with 95% CIs (pure).

    For every field in ``WARD_AGGREGATED_FIELDS`` takes the mean OVER REPLICATIONS
    (each ``WardKPIs`` contributes one value) and wraps it in a ``MetricCI`` via
    the shared ``_aggregate_field`` (NaN reps dropped per-field). Raises
    ``ValueError`` on an empty list.
    """
    if not kpis_list:
        raise ValueError("aggregate_ward_kpis requires at least one WardKPIs record")
    aggregated = {
        name: _aggregate_field([getattr(kpis, name) for kpis in kpis_list])
        for name in WARD_AGGREGATED_FIELDS
    }
    return AggregatedWardKPIs(num_replications=len(kpis_list), **aggregated)
