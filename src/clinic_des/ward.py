"""SimPy model for the steady-state inpatient ward (M8 — extension A).

A *separate, standalone* non-terminating DES (``PLAN.md §7/§12.8``), deliberately
contrasted with the terminating clinic model:

- **Poisson admissions** at ``admissions.rate_per_day`` (exponential inter-arrival
  times, mean ``1 / rate_per_day`` **days**).
- **Lognormal length of stay** in **days** (real-space ``mean_days``/``sd_days``),
  drawn at bed-seize time — reuses :func:`sample_lognormal`.
- **``N`` beds** as a ``simpy.Resource`` plus a **finite waiting list** of
  capacity ``K`` (``waiting_list.capacity``): a free bed admits immediately
  (delay 0); beds full but list has room ⇒ wait FIFO (delay > 0); beds full AND
  list full ⇒ turned away (never occupies a bed). ``K == 0`` reduces to pure loss
  (M/G/N/N — Erlang-B).

Non-terminating: ``env.run(until=horizon_days)`` **stops** at the horizon and does
NOT drain. Residents still holding a bed at the cutoff are censored (their bed
time is clamped to the horizon by the metrics layer). A warm-up (deletion) period
is applied downstream in ``ward_metrics``, not here.

All simulation-stateful logic is confined to this module; randomness is threaded
in explicitly via a NumPy ``Generator`` and never touches global ``np.random``.
Time unit is **DAYS** throughout.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Generator, Iterator

import numpy as np
import simpy

from clinic_des.distributions import sample_exponential, sample_lognormal


@dataclass  # mutable on purpose: a DES entity stamped progressively as it flows
class AdmissionRecord:
    """One admission request, stamped as it moves through the ward.

    Deliberate exception to the immutability default: mutation is confined to the
    single owning ``admission`` process (never shared). A turned-away request
    keeps ``bed_start``/``discharge_time``/``los_days`` at ``None`` (it never
    occupied a bed); a censored request (still waiting at the horizon) also keeps
    them ``None``. ``discharge_time`` is recorded at bed-seize time even when it
    lands past the horizon, so the metrics layer can clamp it.

    Attributes:
        id: Monotonic admission id (from a shared counter).
        arrival_time: Admission-request time in days (simulation clock).
        turned_away: ``True`` when beds AND the waiting list were both full.
        bed_start: Time (days) a bed was seized; ``None`` if never admitted.
        discharge_time: ``bed_start + los_days``; ``None`` if never admitted.
        los_days: Sampled length of stay in days; ``None`` if never admitted.
    """

    id: int
    arrival_time: float
    turned_away: bool = False
    bed_start: float | None = None
    discharge_time: float | None = None
    los_days: float | None = None


def admission(
    env: simpy.Environment,
    beds: simpy.Resource,
    rng: np.random.Generator,
    config: dict,
    record: AdmissionRecord,
) -> "Generator[simpy.events.Event, None, None]":
    """Wait FIFO for a free bed, occupy it for the sampled LOS, then release.

    The length of stay is drawn at *bed-seize time* (not at arrival), so a queued
    admission does not reserve a duration. ``discharge_time`` is recorded even
    when it falls past the horizon; the run stops there and the resident is
    censored. The request context manager releases the bed on every path.
    """
    los_cfg = config["length_of_stay"]
    with beds.request() as req:
        yield req
        record.bed_start = env.now
        los = sample_lognormal(rng, los_cfg["mean_days"], los_cfg["sd_days"])
        record.los_days = los
        record.discharge_time = record.bed_start + los
        yield env.timeout(los)


def admission_generator(
    env: simpy.Environment,
    beds: simpy.Resource,
    rng: np.random.Generator,
    config: dict,
    records: list[AdmissionRecord],
    ids: Iterator[int],
) -> "Generator[simpy.events.Event, None, None]":
    """Poisson admission source with a race-free finite-waiting-list turn-away.

    Mean inter-arrival = ``1 / rate_per_day`` days. Every arrival becomes an
    ``AdmissionRecord`` appended to ``records`` **once**. The turn-away test is
    evaluated *synchronously* at the arrival instant, before any new request is
    made: ``beds.count`` (beds in use) ``+ len(beds.queue)`` (requests waiting) is
    the number in system; if it is already at ``N + K`` the arrival is turned
    away, otherwise an ``admission`` process is spawned. Because both the test and
    the spawn happen in the same event with no intervening ``yield``, no other
    arrival can interleave — the count is race-free. Loops until the horizon.
    """
    rate_per_day = config["admissions"]["rate_per_day"]
    mean_interarrival = 1.0 / rate_per_day
    num_beds = config["beds"]["count"]
    list_capacity = config["waiting_list"]["capacity"]
    horizon = config["run"]["horizon_days"]
    system_capacity = num_beds + list_capacity

    while True:
        yield env.timeout(sample_exponential(rng, mean_interarrival))
        if env.now >= horizon:
            break
        record = AdmissionRecord(id=next(ids), arrival_time=env.now)
        records.append(record)
        if beds.count + len(beds.queue) >= system_capacity:
            record.turned_away = True
        else:
            env.process(admission(env, beds, rng, config, record))


def run_ward_replication(config: dict, rng: np.random.Generator) -> dict:
    """Run one non-terminating ward replication; return records + run parameters.

    Builds a fresh ``Environment`` with an ``N``-bed ``simpy.Resource``, starts the
    Poisson admission generator sharing one ``itertools.count()`` for ids, and runs
    to ``horizon_days`` with ``env.run(until=…)`` — it **stops** there and does NOT
    drain (residents are censored). Returns the raw material the pure metrics layer
    needs: every ``AdmissionRecord`` plus ``num_beds`` / ``horizon_days`` /
    ``warmup_days``.
    """
    num_beds = config["beds"]["count"]
    horizon = float(config["run"]["horizon_days"])
    warmup = float(config["run"]["warmup_days"])

    env = simpy.Environment()
    beds = simpy.Resource(env, capacity=num_beds)
    records: list[AdmissionRecord] = []
    ids = itertools.count()

    env.process(admission_generator(env, beds, rng, config, records, ids))
    env.run(until=horizon)

    return {
        "records": records,
        "num_beds": num_beds,
        "horizon_days": horizon,
        "warmup_days": warmup,
    }
