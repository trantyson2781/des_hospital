"""Patient entity for the clinic DES.

A ``Patient`` is a discrete-event *entity*: a single object that flows through
the clinic and is stamped with a timestamp as it starts and finishes each stage.
This gives every replication a full per-patient audit trail that the metrics
module (M4) turns into KPIs.

**Deliberate mutability exception.** The project's default coding style is
immutable-by-construction. ``Patient`` is a documented exception: a DES entity
is stamped *progressively* as it advances through stages, so it must be mutable.
The mutation is confined to the single owning ``patient()`` process in
``clinic.py`` and is never shared across processes, so it introduces no hidden
side effects.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Patient:
    """A patient flowing through registration → triage → consult → pharmacy.

    Only ``id`` and ``arrival_time`` are known at creation; every other
    timestamp defaults to ``None`` and is filled in as the patient reaches each
    stage. A skipped pharmacy visit leaves ``pharmacy_start``/``pharmacy_end`` as
    ``None`` — the audit trail of the branch, which metrics must read as "did not
    visit", never as zero.

    Attributes:
        id: Monotonic identifier assigned at arrival.
        arrival_time: Simulation time (minutes) the patient arrived.
        reg_start / reg_end: Registration service start / end.
        triage_start / triage_end: Triage service start / end.
        consult_start / consult_end: Psychiatrist consult start / end.
        pharmacy_start / pharmacy_end: Pharmacy service start / end
            (both ``None`` when the patient skips pharmacy).
        depart_time: Simulation time the patient left the clinic.
        type: Patient type, ``"new"`` or ``"follow-up"`` (M3).
        scheduled_time: Slot time for scheduled patients; ``None`` for walk-ins (M3).
        is_walk_in: ``True`` for walk-in arrivals, ``False`` for scheduled (M3).
    """

    id: int
    arrival_time: float
    reg_start: float | None = None
    reg_end: float | None = None
    triage_start: float | None = None
    triage_end: float | None = None
    consult_start: float | None = None
    consult_end: float | None = None
    pharmacy_start: float | None = None
    pharmacy_end: float | None = None
    depart_time: float | None = None
    type: str = "new"
    scheduled_time: float | None = None
    is_walk_in: bool = False
