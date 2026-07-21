"""Tests for the M6 config-driven scenario sweep (``scenarios.py``).

Covers the M6 board rows for the pure sweep layer: every `PLAN.md §8` scenario
config loads and runs, ``run_scenarios`` returns the ordered comparison shape,
the sweep is deterministic under a fixed seed, ``run_scenario`` drives the RNG
off its explicit ``seed`` argument (common random numbers), and the module pulls
in no plotting backend. All fast (reps 2) and headless.
"""

from __future__ import annotations

import numpy as np
import pytest

from clinic_des.clinic import run_replication
from clinic_des.metrics import AggregatedKPIs
from clinic_des.scenarios import (
    DEFAULT_SCENARIO_SPECS,
    ComparisonResult,
    Scenario,
    ScenarioResult,
    load_scenarios,
    run_scenario,
    run_scenarios,
)

# The exact 9-key contract ``run_replication`` returns (clinic.py, unchanged).
_RUN_RESULT_KEYS = {
    "mean_wait",
    "num_seen",
    "waits",
    "patients",
    "scheduled",
    "no_shows",
    "arrived_after_close",
    "walk_ins",
    "seen",
}


@pytest.mark.parametrize(
    "name,path",
    DEFAULT_SCENARIO_SPECS,
    ids=[spec[0] for spec in DEFAULT_SCENARIO_SPECS],
)
def test_each_scenario_config_loads_and_runs(name, path, scenario_loader):
    # Arrange
    config = scenario_loader(path)

    # Act
    result = run_replication(config, np.random.default_rng(0))

    # Assert
    assert set(result.keys()) == _RUN_RESULT_KEYS
    assert result["num_seen"] > 0


def test_run_scenarios_returns_five_ordered_scenario_results(scenario_comparison):
    # Arrange / Act
    comparison = scenario_comparison

    # Assert
    assert isinstance(comparison, ComparisonResult)
    assert comparison.reps == 2
    assert comparison.seed == 42
    assert len(comparison.scenarios) == 5
    assert [s.name for s in comparison.scenarios] == [
        spec[0] for spec in DEFAULT_SCENARIO_SPECS
    ]
    for result in comparison.scenarios:
        assert isinstance(result, ScenarioResult)
        assert isinstance(result.aggregated, AggregatedKPIs)
        assert len(result.rep_results) == 2


def test_run_scenarios_is_deterministic_for_same_seed(scenario_loader):
    # Arrange — a 2-scenario subset keeps the double run fast.
    scenarios = load_scenarios(DEFAULT_SCENARIO_SPECS[:2], scenario_loader)

    # Act
    first = run_scenarios(scenarios, reps=2, seed=7)
    second = run_scenarios(scenarios, reps=2, seed=7)

    # Assert — identical per-scenario aggregates (real-valued headline KPIs).
    for a, b in zip(first.scenarios, second.scenarios):
        agg_a, agg_b = a.aggregated, b.aggregated
        assert a.name == b.name
        assert agg_a.mean_wait_psychiatrist.mean == agg_b.mean_wait_psychiatrist.mean
        assert agg_a.p90_wait_psychiatrist.mean == agg_b.p90_wait_psychiatrist.mean
        assert agg_a.util_psychiatrist.mean == agg_b.util_psychiatrist.mean
        assert agg_a.num_seen.mean == agg_b.num_seen.mean


def test_run_scenario_same_seed_is_reproducible(scenario_loader):
    # Arrange
    scenario = Scenario(name="baseline", config=scenario_loader("config/baseline.yaml"))

    # Act
    first = run_scenario(scenario, reps=2, seed=123)
    second = run_scenario(scenario, reps=2, seed=123)

    # Assert — the explicit seed argument alone fixes the result.
    assert (
        first.aggregated.mean_wait_psychiatrist.mean
        == second.aggregated.mean_wait_psychiatrist.mean
    )


def test_run_scenario_different_seeds_give_different_results(scenario_loader):
    # Arrange — same config object; only the explicit seed differs.
    scenario = Scenario(name="baseline", config=scenario_loader("config/baseline.yaml"))

    # Act
    seed_one = run_scenario(scenario, reps=2, seed=1)
    seed_two = run_scenario(scenario, reps=2, seed=2)

    # Assert — RNG is driven by the seed argument, not the config's seed.
    assert (
        seed_one.aggregated.mean_wait_psychiatrist.mean
        != seed_two.aggregated.mean_wait_psychiatrist.mean
    )


def test_scenarios_module_imports_no_matplotlib():
    # Arrange / Act
    import clinic_des.scenarios as scenarios_module

    # Assert — the sweep layer is plotting-backend free (keeps it pure/fast).
    assert getattr(scenarios_module, "matplotlib", None) is None
    assert getattr(scenarios_module, "plt", None) is None
