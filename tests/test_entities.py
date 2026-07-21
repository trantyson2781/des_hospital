"""M2 tests for the ``clinic_des.entities.Patient`` dataclass.

A ``Patient`` is created knowing only its ``id`` and ``arrival_time``; every
stage timestamp defaults to ``None`` and is stamped as the patient advances
(``PLAN.md §4``). Skipped-pharmacy patients keep ``pharmacy_*`` as ``None``.
"""

from __future__ import annotations

from clinic_des.entities import Patient


def test_patient_constructs_with_id_and_arrival_time():
    # Act
    patient = Patient(id=1, arrival_time=8.5)

    # Assert
    assert patient.id == 1
    assert patient.arrival_time == 8.5


def test_patient_stage_timestamps_default_to_none():
    # Act
    patient = Patient(id=0, arrival_time=0.0)

    # Assert — every stage timestamp is unset until the patient reaches it.
    assert patient.reg_start is None
    assert patient.reg_end is None
    assert patient.triage_start is None
    assert patient.triage_end is None
    assert patient.consult_start is None
    assert patient.consult_end is None
    assert patient.pharmacy_start is None
    assert patient.pharmacy_end is None
    assert patient.depart_time is None


def test_patient_is_mutable_for_progressive_stamping():
    # Arrange — a DES entity is stamped progressively (documented mutability).
    patient = Patient(id=3, arrival_time=1.0)

    # Act
    patient.reg_start = 1.0
    patient.reg_end = 5.0

    # Assert
    assert patient.reg_start == 1.0
    assert patient.reg_end == 5.0


# --------------------------------------------------------------------------- #
# M3 — patient-type / scheduled-time / walk-in classification fields          #
# --------------------------------------------------------------------------- #


def test_patient_m3_fields_default_to_scheduled_new():
    # Act — construct with only the mandatory M2 fields.
    patient = Patient(id=5, arrival_time=2.0)

    # Assert — M3 defaults keep the M2 construction path valid: a scheduled,
    # non-walk-in "new" patient.
    assert patient.type == "new"
    assert patient.scheduled_time is None
    assert patient.is_walk_in is False


def test_patient_accepts_explicit_m3_classification():
    # Act — a follow-up walk-in with no booked slot.
    patient = Patient(
        id=6,
        arrival_time=30.0,
        type="follow-up",
        scheduled_time=None,
        is_walk_in=True,
    )

    # Assert
    assert patient.type == "follow-up"
    assert patient.is_walk_in is True
    assert patient.scheduled_time is None


def test_patient_scheduled_time_records_slot_for_scheduled_patient():
    # Act — a scheduled patient carries its slot time.
    patient = Patient(id=7, arrival_time=48.0, type="new", scheduled_time=48.0)

    # Assert
    assert patient.scheduled_time == 48.0
    assert patient.is_walk_in is False
