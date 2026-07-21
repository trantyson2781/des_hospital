"""SimPy model for one realistic operating day (M3).

Builds on the M2 four-stage journey (registration clerk → triage nurse →
psychiatrist consult → pharmacy branch) and adds the ``PLAN.md §3/§4/§6`` realism:

- **Two patient types** (``"new"`` 25% / ``"follow-up"`` 75%) with type-split
  lognormal consult durations.
- **96 scheduled slots** built up front with per-arrival punctuality noise
  (``Normal(0, sd)``) clamped to door-open.
- **Walk-ins** as a Poisson process that *yield to* scheduled patients at the
  psychiatrist via a non-preemptive priority queue.
- **20% no-shows** decided at schedule-build time — a no-show is never spawned
  and never becomes a ``Patient`` record; it is only counted from the schedule.
- **Triage branching**: new patients are always triaged, follow-ups only with
  probability ``triage.followup_probability``.

Terminating run: the arrival processes stop spawning at the horizon (doors
close), then ``env.run()`` drains all in-flight patients so the day ends empty.
All simulation-stateful logic is confined to this module; randomness is threaded
in explicitly via a NumPy ``Generator`` and never touches global ``np.random``.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Callable, Generator, Iterator

import numpy as np
import simpy

from clinic_des.distributions import (
    sample_bernoulli,
    sample_exponential,
    sample_lognormal,
    sample_normal,
    sample_triangular,
)
from clinic_des.entities import Patient

# Priority ordering for the psychiatrist PriorityResource: lower value == higher
# priority. Scheduled patients outrank walk-ins, so walk-ins yield (PLAN.md §9).
SCHEDULED_PRIORITY = 0
WALK_IN_PRIORITY = 1

# Simulation clock 0.0 == 08:30 (doors open). A punctuality draw that would place
# an arrival before this is clamped up to it.
DOOR_OPEN = 0.0


@dataclass(frozen=True)
class ScheduledSlot:
    """One booked appointment slot, resolved at schedule-build time.

    Attributes:
        slot_time: The nominal appointment time (minutes from door-open).
        arrival_time: When the patient actually arrives = ``slot_time`` plus
            punctuality noise, clamped to ``DOOR_OPEN``.
        patient_type: ``"new"`` or ``"follow-up"``.
        is_no_show: ``True`` when the booked patient never arrives.
    """

    slot_time: float
    arrival_time: float
    patient_type: str
    is_no_show: bool


@dataclass(frozen=True)
class Resources:
    """Immutable container for the clinic's four resource pools.

    The psychiatrist is a ``PriorityResource`` so scheduled patients preempt the
    *queue order* of walk-ins (non-preemptive: no consult is interrupted). The
    other three pools are lightly loaded plain resources.
    """

    registration: simpy.Resource
    triage: simpy.Resource
    psychiatrist: simpy.PriorityResource
    pharmacy: simpy.Resource


def build_schedule(
    rng: np.random.Generator, config: dict
) -> list[ScheduledSlot]:
    """Build the day's appointment schedule up front (pure in ``rng``).

    Built before the run because the slot count is known synchronously and the
    resulting arrivals must be sortable. Per slot ``k`` the draws happen in a
    FIXED order so reproducibility is stable: (1) type via
    ``bernoulli(new_patient_probability)``, (2) no-show via
    ``bernoulli(no_show_probability)``, (3) punctuality noise via
    ``normal(0, punctuality_sd_minutes)``. Slots are grouped ``slots_per_round``
    per round spaced ``slot_cadence_minutes`` apart.
    """
    schedule_cfg = config["schedule"]
    num_slots = schedule_cfg["num_slots"]
    slots_per_round = schedule_cfg["slots_per_round"]
    cadence = schedule_cfg["slot_cadence_minutes"]
    punctuality_sd = schedule_cfg["punctuality_sd_minutes"]
    new_probability = schedule_cfg["new_patient_probability"]
    no_show_probability = schedule_cfg["no_show_probability"]

    slots: list[ScheduledSlot] = []
    for slot_index in range(num_slots):
        patient_type = "new" if sample_bernoulli(rng, new_probability) else "follow-up"
        is_no_show = sample_bernoulli(rng, no_show_probability)
        noise = sample_normal(rng, 0.0, punctuality_sd)
        round_index = slot_index // slots_per_round
        slot_time = round_index * cadence
        arrival_time = max(DOOR_OPEN, slot_time + noise)
        slots.append(
            ScheduledSlot(
                slot_time=slot_time,
                arrival_time=arrival_time,
                patient_type=patient_type,
                is_no_show=is_no_show,
            )
        )
    return slots


def _visit(
    env: simpy.Environment,
    resource: simpy.Resource,
    rng: np.random.Generator,
    sampler: Callable[[np.random.Generator], float],
    priority: int | None = None,
) -> "Generator[simpy.events.Event, None, tuple[float, float]]":
    """Queue for ``resource``, seize it, hold for a sampled service time, release.

    The service time is drawn from ``sampler(rng)`` at *service start* (after the
    resource is seized), so a queued patient does not "reserve" a duration. When
    ``priority`` is given the request is a priority request (for the psychiatrist
    ``PriorityResource``); otherwise a plain request. The request context manager
    releases the resource on every path. Returns ``(start, end)``.
    """
    request = (
        resource.request(priority=priority)
        if priority is not None
        else resource.request()
    )
    with request as req:
        yield req
        start = env.now
        service_minutes = sampler(rng)
        yield env.timeout(service_minutes)
        end = env.now
        return start, end


def _consult_key(patient_type: str) -> str:
    """Map a patient type to its ``psychiatrist.consult`` config key."""
    return "new" if patient_type == "new" else "followup"


def _is_triaged(
    rng: np.random.Generator, config: dict, patient_type: str
) -> bool:
    """Decide whether a patient is triaged.

    New patients are always triaged (no RNG draw — short-circuits). Follow-ups
    are triaged with probability ``triage.followup_probability`` (one draw).
    """
    if patient_type == "new":
        return True
    return sample_bernoulli(rng, config["triage"]["followup_probability"])


def patient(
    env: simpy.Environment,
    patient_id: int,
    resources: Resources,
    rng: np.random.Generator,
    config: dict,
    records: list[Patient],
    *,
    patient_type: str,
    is_walk_in: bool,
    scheduled_time: float | None = None,
) -> "Generator[simpy.events.Event, None, None]":
    """Thread one patient through the journey, stamping timestamps.

    Registration → (triage, branched) → psychiatrist consult (priority by
    scheduled/walk-in, distribution by type) → pharmacy (Bernoulli branch). A
    skipped triage leaves ``triage_*`` as ``None``; a skipped pharmacy leaves
    ``pharmacy_*`` as ``None``. On departure the record is appended to ``records``.
    """
    record = Patient(
        id=patient_id,
        arrival_time=env.now,
        type=patient_type,
        scheduled_time=scheduled_time,
        is_walk_in=is_walk_in,
    )

    reg = config["registration"]["service_minutes"]
    record.reg_start, record.reg_end = yield from _visit(
        env,
        resources.registration,
        rng,
        lambda r: sample_triangular(r, reg["min"], reg["mode"], reg["max"]),
    )

    if _is_triaged(rng, config, patient_type):
        triage = config["triage"]["service_minutes"]
        record.triage_start, record.triage_end = yield from _visit(
            env,
            resources.triage,
            rng,
            lambda r: sample_triangular(
                r, triage["min"], triage["mode"], triage["max"]
            ),
        )

    consult = config["psychiatrist"]["consult"][_consult_key(patient_type)]
    priority = WALK_IN_PRIORITY if is_walk_in else SCHEDULED_PRIORITY
    record.consult_start, record.consult_end = yield from _visit(
        env,
        resources.psychiatrist,
        rng,
        lambda r: sample_lognormal(r, consult["mean"], consult["sd"]),
        priority=priority,
    )

    if sample_bernoulli(rng, config["pharmacy"]["needs_pharmacy_probability"]):
        pharm = config["pharmacy"]["service_minutes"]
        record.pharmacy_start, record.pharmacy_end = yield from _visit(
            env,
            resources.pharmacy,
            rng,
            lambda r: sample_triangular(r, pharm["min"], pharm["mode"], pharm["max"]),
        )

    record.depart_time = env.now
    records.append(record)


def scheduled_arrival_process(
    env: simpy.Environment,
    resources: Resources,
    rng: np.random.Generator,
    config: dict,
    records: list[Patient],
    ids: Iterator[int],
    admit_slots: list[ScheduledSlot],
) -> "Generator[simpy.events.Event, None, None]":
    """Spawn a scheduled ``patient`` at each admitted slot's arrival time.

    ``admit_slots`` is pre-filtered (no-shows and after-close arrivals removed)
    and sorted by ``arrival_time``, so this walks it in order, waiting until each
    arrival before spawning. Ids come from the shared ``ids`` counter.
    """
    for slot in admit_slots:
        delay = slot.arrival_time - env.now
        if delay > 0:
            yield env.timeout(delay)
        env.process(
            patient(
                env,
                next(ids),
                resources,
                rng,
                config,
                records,
                patient_type=slot.patient_type,
                is_walk_in=False,
                scheduled_time=slot.slot_time,
            )
        )


def walk_in_generator(
    env: simpy.Environment,
    resources: Resources,
    rng: np.random.Generator,
    config: dict,
    records: list[Patient],
    ids: Iterator[int],
) -> "Generator[simpy.events.Event, None, None]":
    """Poisson walk-in source; ``rate_per_day == 0`` disables it entirely.

    Mean inter-arrival = ``horizon / rate_per_day``. Walk-ins draw a type from
    ``new_patient_probability`` and are spawned with ``is_walk_in=True`` (lower
    psychiatrist priority) until doors close. Ids come from the shared counter.
    """
    rate_per_day = config["walk_ins"]["rate_per_day"]
    if rate_per_day == 0:
        return

    horizon = config["run"]["horizon_minutes"]
    new_probability = config["schedule"]["new_patient_probability"]
    mean_interarrival = horizon / rate_per_day

    while env.now < horizon:
        yield env.timeout(sample_exponential(rng, mean_interarrival))
        if env.now >= horizon:
            break
        patient_type = "new" if sample_bernoulli(rng, new_probability) else "follow-up"
        env.process(
            patient(
                env,
                next(ids),
                resources,
                rng,
                config,
                records,
                patient_type=patient_type,
                is_walk_in=True,
            )
        )


def _psychiatrist_waits(records: list[Patient]) -> list[float]:
    """Psychiatrist wait per patient who reached the consult.

    Wait is ``consult_start`` minus the end of the last pre-consult stage: triage
    if the patient was triaged, otherwise registration (triage-skippers have
    ``triage_end is None``, so a naive ``consult_start - triage_end`` would crash).
    """
    waits: list[float] = []
    for p in records:
        if p.consult_start is None:
            continue
        pre_consult_end = p.triage_end if p.triage_end is not None else p.reg_end
        waits.append(p.consult_start - pre_consult_end)
    return waits


def run_replication(config: dict, rng: np.random.Generator) -> dict:
    """Run one terminating simulated day and return summary metrics + counts.

    Builds the schedule up front, then runs both arrival processes (scheduled +
    walk-in) sharing one ``itertools.count()`` for patient ids over a fresh
    ``Environment``. The psychiatrist is a ``PriorityResource``; the run drains
    all in-flight patients (no ``until``).

    Returns a 9-key dict. The four M2 keys are unchanged (``mean_wait`` is the
    psychiatrist wait, redefined to handle triage-skippers; ``num_seen`` and
    ``seen`` count patients who reached the consult; ``patients`` holds admitted
    records only — no-shows are never spawned). The counts satisfy the accounting
    invariant ``scheduled == no_shows + arrived_after_close + (seen - walk_ins)``.
    """
    schedule = build_schedule(rng, config)
    horizon = config["run"]["horizon_minutes"]

    env = simpy.Environment()
    resources = Resources(
        registration=simpy.Resource(env, capacity=config["registration"]["count"]),
        triage=simpy.Resource(env, capacity=config["triage"]["count"]),
        psychiatrist=simpy.PriorityResource(
            env, capacity=config["psychiatrist"]["count"]
        ),
        pharmacy=simpy.Resource(env, capacity=config["pharmacy"]["count"]),
    )
    records: list[Patient] = []
    ids = itertools.count()

    admit_slots = sorted(
        (s for s in schedule if not s.is_no_show and s.arrival_time < horizon),
        key=lambda s: s.arrival_time,
    )
    env.process(
        scheduled_arrival_process(
            env, resources, rng, config, records, ids, admit_slots
        )
    )
    env.process(walk_in_generator(env, resources, rng, config, records, ids))
    env.run()

    waits = _psychiatrist_waits(records)
    mean_wait = float(np.mean(waits)) if waits else 0.0
    num_seen = len(waits)
    no_shows = sum(1 for s in schedule if s.is_no_show)
    arrived_after_close = sum(
        1 for s in schedule if not s.is_no_show and s.arrival_time >= horizon
    )
    walk_ins = sum(1 for p in records if p.is_walk_in)
    return {
        "mean_wait": mean_wait,
        "num_seen": num_seen,
        "waits": waits,
        "patients": records,
        "scheduled": len(schedule),
        "no_shows": no_shows,
        "arrived_after_close": arrived_after_close,
        "walk_ins": walk_ins,
        "seen": num_seen,
    }
