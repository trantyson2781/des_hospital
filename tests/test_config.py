"""M3 config-validation tests for ``main.load_config``.

Covers PLAN.md §10 "config validation: malformed/missing config fields fail fast
with clear errors" against the migrated M3 schema (patient-type consults,
scheduled slots, walk-ins, no-shows, triage branching). A missing file raises
``FileNotFoundError``; a non-mapping / missing / out-of-range field raises
``ValueError`` with a descriptive message.

The inline configs are built from one valid base dict and mutated per test, so
each probe changes exactly the field under test and every *other* now-required
M3 field stays valid — the probed field is therefore the first (and only) one to
fail validation.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from main import load_config


def _base_config() -> dict:
    """A fresh, fully valid M3 config dict (matches ``config/baseline.yaml``)."""
    return {
        "psychiatrist": {
            "count": 3,
            "consult": {
                "new": {"mean": 50, "sd": 15},
                "followup": {"mean": 20, "sd": 7},
            },
        },
        "registration": {
            "count": 2,
            "service_minutes": {"min": 2, "mode": 4, "max": 7},
        },
        "triage": {
            "count": 2,
            "followup_probability": 0.40,
            "service_minutes": {"min": 4, "mode": 7, "max": 12},
        },
        "pharmacy": {
            "count": 1,
            "needs_pharmacy_probability": 0.70,
            "service_minutes": {"min": 5, "mode": 10, "max": 20},
        },
        "schedule": {
            "num_slots": 96,
            "slots_per_round": 3,
            "slot_cadence_minutes": 16,
            "punctuality_sd_minutes": 8,
            "new_patient_probability": 0.25,
            "no_show_probability": 0.20,
        },
        "walk_ins": {"rate_per_day": 6},
        "run": {"horizon_minutes": 510, "num_replications": 1, "seed": 42},
    }


def _write_config(tmp_path: Path, config: dict) -> str:
    """Dump a config dict to a YAML file and return its path."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return str(config_path)


def _write_yaml(tmp_path: Path, text: str) -> str:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(text, encoding="utf-8")
    return str(config_path)


def test_load_config_accepts_baseline_yaml(baseline_config_path):
    # Act
    config = load_config(baseline_config_path)

    # Assert — the shipped M3 baseline loads and exposes the migrated schema.
    assert config["psychiatrist"]["count"] == 3
    assert config["psychiatrist"]["consult"]["new"]["mean"] == 50
    assert config["psychiatrist"]["consult"]["followup"]["mean"] == 20
    assert config["schedule"]["num_slots"] == 96
    assert config["schedule"]["no_show_probability"] == 0.20
    assert config["walk_ins"]["rate_per_day"] == 6
    assert config["triage"]["followup_probability"] == 0.40
    assert config["run"]["seed"] == 42
    # The M2 scalars and the arrivals section are gone after the migration.
    assert "mean_consult_minutes" not in config["psychiatrist"]
    assert "arrivals" not in config


def test_load_config_raises_file_not_found_for_missing_path(tmp_path):
    # Arrange
    missing = str(tmp_path / "does_not_exist.yaml")

    # Act / Assert
    with pytest.raises(FileNotFoundError):
        load_config(missing)


def test_load_config_raises_value_error_when_not_a_mapping(tmp_path):
    # Arrange — a YAML list, not a mapping.
    config_path = _write_yaml(tmp_path, "- just\n- a\n- list\n")

    # Act / Assert
    with pytest.raises(ValueError, match="mapping"):
        load_config(config_path)


def test_load_config_raises_value_error_for_missing_section(tmp_path):
    # Arrange — every required section/field present EXCEPT 'walk_ins' (the M2
    # 'arrivals' section is gone), so the missing-section check fires on walk_ins.
    config = _base_config()
    del config["walk_ins"]
    config_path = _write_config(tmp_path, config)

    # Act / Assert
    with pytest.raises(ValueError, match="walk_ins"):
        load_config(config_path)


def test_load_config_raises_value_error_for_missing_field(tmp_path):
    # Arrange — the M3-new 'triage.followup_probability' field is absent.
    config = _base_config()
    del config["triage"]["followup_probability"]
    config_path = _write_config(tmp_path, config)

    # Act / Assert
    with pytest.raises(ValueError, match="followup_probability"):
        load_config(config_path)


@pytest.mark.parametrize("bad_value", [0, -3, "not_a_number"])
def test_load_config_raises_value_error_for_non_positive_field(tmp_path, bad_value):
    # Arrange — slot_cadence_minutes must be a positive number (float allowed);
    # arrivals.rate_per_hour is gone, so this now probes a schedule field.
    config = _base_config()
    config["schedule"]["slot_cadence_minutes"] = bad_value
    config_path = _write_config(tmp_path, config)

    # Act / Assert
    with pytest.raises(ValueError, match="positive number"):
        load_config(config_path)


@pytest.mark.parametrize(
    "section,key",
    [
        ("psychiatrist", "count"),
        ("registration", "count"),
        ("triage", "count"),
        ("pharmacy", "count"),
        ("schedule", "num_slots"),
        ("schedule", "slots_per_round"),
        ("run", "num_replications"),
    ],
)
@pytest.mark.parametrize("bad_value", [3.5, 30.0, True])
def test_load_config_rejects_non_integer_count_fields(tmp_path, section, key, bad_value):
    # Arrange — count/num_replications AND the new schedule.num_slots /
    # schedule.slots_per_round are used as integer counts downstream (Resource
    # capacity, SeedSequence.spawn, schedule construction); a float or bool must
    # fail fast rather than crash numpy/simpy or silently size a pool fractionally.
    config = _base_config()
    config[section][key] = bad_value
    config_path = _write_config(tmp_path, config)

    # Act / Assert
    with pytest.raises(ValueError, match="positive integer"):
        load_config(config_path)


@pytest.mark.parametrize(
    "section,key",
    [
        ("triage", "followup_probability"),
        ("pharmacy", "needs_pharmacy_probability"),
        ("schedule", "new_patient_probability"),
        ("schedule", "no_show_probability"),
    ],
)
@pytest.mark.parametrize("bad_value", [-0.1, 1.5, True])
def test_load_config_rejects_out_of_range_probability_fields(
    tmp_path, section, key, bad_value
):
    # Arrange — probability fields must be a real number in [0, 1] and reject
    # bool (an int subclass). 0 and 1 are legal, so out-of-range/typed values
    # are the failure surface here.
    config = _base_config()
    config[section][key] = bad_value
    config_path = _write_config(tmp_path, config)

    # Act / Assert
    with pytest.raises(ValueError, match=r"number in \[0, 1\]"):
        load_config(config_path)


@pytest.mark.parametrize("bad_value", [-1, -0.5, True])
def test_load_config_rejects_negative_or_bool_walk_in_rate(tmp_path, bad_value):
    # Arrange — walk_ins.rate_per_day is a non-negative number (0 disables
    # walk-ins); negatives and bool must fail fast.
    config = _base_config()
    config["walk_ins"]["rate_per_day"] = bad_value
    config_path = _write_config(tmp_path, config)

    # Act / Assert
    with pytest.raises(ValueError, match=r"number >= 0"):
        load_config(config_path)


def test_load_config_accepts_zero_walk_in_rate(tmp_path):
    # Arrange — rate_per_day: 0 is legal and disables walk-ins entirely.
    config = _base_config()
    config["walk_ins"]["rate_per_day"] = 0
    config_path = _write_config(tmp_path, config)

    # Act
    loaded = load_config(config_path)

    # Assert
    assert loaded["walk_ins"]["rate_per_day"] == 0


def test_load_config_accepts_float_for_rate_and_time_fields(tmp_path):
    # Arrange — schedule.slot_cadence_minutes / walk_ins.rate_per_day /
    # run.horizon_minutes are legitimately fractional; floats must be accepted.
    config = _base_config()
    config["schedule"]["slot_cadence_minutes"] = 16.0
    config["walk_ins"]["rate_per_day"] = 6.5
    config["run"]["horizon_minutes"] = 510.0
    config_path = _write_config(tmp_path, config)

    # Act
    loaded = load_config(config_path)

    # Assert
    assert loaded["schedule"]["slot_cadence_minutes"] == 16.0
    assert loaded["walk_ins"]["rate_per_day"] == 6.5
    assert loaded["run"]["horizon_minutes"] == 510.0


def test_base_config_is_isolated_between_tests():
    # Arrange / Act — mutating a returned base config must not leak into the next.
    first = _base_config()
    first["psychiatrist"]["count"] = 99

    # Assert
    assert _base_config()["psychiatrist"]["count"] == 3
    assert copy.deepcopy(first) is not first
