"""Config-validation tests for the M8 ward path (``main.load_ward_config``).

Covers §10's config row: the shipped ``ward_baseline.yaml`` loads; each numeric
field-set rejects the wrong type/sign (bool for ``beds.count``, negative rate/LOS);
the ``warmup_days < horizon_days`` cross-field check fires; and the deliberately
legal edge values (``waiting_list.capacity == 0`` pure loss, ``warmup_days == 0``)
are accepted. The happy path exercises the real file loader; the failure cases call
``_validate_ward_config`` on mutated dict copies to stay fast (no temp files).
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from main import _validate_ward_config, load_ward_config

_REPO_ROOT = Path(__file__).resolve().parent.parent
_WARD_BASELINE = str(_REPO_ROOT / "config" / "ward_baseline.yaml")


def _baseline_dict() -> dict:
    """A fresh, valid ward config dict (loaded once from the shipped baseline)."""
    return copy.deepcopy(load_ward_config(_WARD_BASELINE))


def test_baseline_ward_config_loads_and_validates():
    config = load_ward_config(_WARD_BASELINE)

    assert config["beds"]["count"] == 20
    assert config["waiting_list"]["capacity"] == 5
    assert config["run"]["warmup_days"] < config["run"]["horizon_days"]


def test_missing_section_raises_value_error():
    config = _baseline_dict()
    del config["beds"]

    with pytest.raises(ValueError, match="beds"):
        _validate_ward_config(config)


def test_missing_field_raises_value_error():
    config = _baseline_dict()
    del config["length_of_stay"]["sd_days"]

    with pytest.raises(ValueError, match="length_of_stay.sd_days"):
        _validate_ward_config(config)


def test_warmup_not_less_than_horizon_raises_value_error():
    config = _baseline_dict()
    config["run"]["warmup_days"] = 425
    config["run"]["horizon_days"] = 425  # equal -> window is empty

    with pytest.raises(ValueError, match="warmup_days < run.horizon_days"):
        _validate_ward_config(config)


def test_bool_rejected_for_beds_count():
    # bool is an int subclass; it must be rejected explicitly for a Resource size.
    config = _baseline_dict()
    config["beds"]["count"] = True

    with pytest.raises(ValueError, match="beds.count"):
        _validate_ward_config(config)


def test_negative_admission_rate_rejected():
    config = _baseline_dict()
    config["admissions"]["rate_per_day"] = -1.0

    with pytest.raises(ValueError, match="admissions.rate_per_day"):
        _validate_ward_config(config)


def test_negative_length_of_stay_rejected():
    config = _baseline_dict()
    config["length_of_stay"]["mean_days"] = -7.0

    with pytest.raises(ValueError, match="length_of_stay.mean_days"):
        _validate_ward_config(config)


def test_zero_waiting_list_capacity_accepted():
    # K = 0 is the legal pure-loss (Erlang-B) configuration.
    config = _baseline_dict()
    config["waiting_list"]["capacity"] = 0

    _validate_ward_config(config)  # must not raise


def test_zero_warmup_accepted():
    # warmup_days = 0 (no deletion period) is legal as long as it is < horizon.
    config = _baseline_dict()
    config["run"]["warmup_days"] = 0

    _validate_ward_config(config)  # must not raise
