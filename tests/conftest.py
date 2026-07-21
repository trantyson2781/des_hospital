"""Shared pytest configuration for the clinic-des suite.

Inserts the repo's ``src/`` directory onto ``sys.path`` so ``import clinic_des``
resolves without installing the package or setting ``PYTHONPATH``. Also exposes a
few small fixtures (a baseline config dict and the config file path) used across
the M1 tests.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
for _path in (str(_SRC_DIR), str(_REPO_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)


@pytest.fixture()
def baseline_config() -> dict:
    """A valid full-M3 config (realistic operating day) for fast tests.

    Mirrors ``config/baseline.yaml`` exactly: two patient types with type-split
    lognormal consults, 96 scheduled slots + punctuality noise, Poisson walk-ins,
    20% no-shows, and triage branching. Fields are duplicated (not loaded from the
    YAML) so a test can freely mutate a copy without touching the shipped config.
    """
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


@pytest.fixture()
def baseline_config_path() -> str:
    """Absolute path to the shipped baseline.yaml."""
    return str(_REPO_ROOT / "config" / "baseline.yaml")


# --------------------------------------------------------------------------- #
# M6 scenario-sweep fixtures (shared by test_scenarios.py + test_report.py).
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="session")
def scenario_loader():
    """A ``load_config`` loader that resolves repo-root-relative spec paths.

    ``DEFAULT_SCENARIO_SPECS`` holds paths relative to the repo root; wrapping
    ``main.load_config`` so it always resolves against ``_REPO_ROOT`` makes the
    sweep tests independent of the working directory.
    """
    from main import load_config

    def _loader(path: str) -> dict:
        return load_config(str(_REPO_ROOT / path))

    return _loader


@pytest.fixture(scope="session")
def scenario_comparison(scenario_loader):
    """The real 5-scenario `PLAN.md §8` sweep at reps=2 (built once per session).

    Session-scoped so the ~10 replications run once and are reused (read-only) by
    every report/plot test; small reps keep it fast and headless.
    """
    from clinic_des.scenarios import (
        DEFAULT_SCENARIO_SPECS,
        load_scenarios,
        run_scenarios,
    )

    scenarios = load_scenarios(DEFAULT_SCENARIO_SPECS, scenario_loader)
    return run_scenarios(scenarios, reps=2, seed=42)
