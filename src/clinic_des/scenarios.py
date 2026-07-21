"""Config-driven scenario sweep for the clinic DES (M6).

Turns the single-config replication runner into a **scenario comparison**: run
``reps`` independent replications for each of the `PLAN.md §8` scenarios (reusing
``run_replication`` + the M5 ``SeedSequence.spawn`` seeding + ``compute_kpis`` /
``aggregate_kpis`` unchanged) and assemble a ``ComparisonResult`` mapping each
scenario to its ``AggregatedKPIs`` (mean + 95% CI per KPI) alongside the raw
per-replication run dicts that ``report.py`` needs for plots.

This module is deliberately **IO-free and free of any plotting backend**: file
loading is injected via a ``loader`` callable (so there is no ``scenarios → main``
circular import), and plotting/disk writing live entirely in ``report.py``. The
sweep and its aggregation are therefore pure and unit-testable without touching
disk or a plotting backend.

**Common random numbers.** ``run_scenario`` rebuilds ``SeedSequence(seed).spawn(
reps)`` identically for every scenario and passes ``seed`` in *explicitly* (never
read from config), so replication ``i`` of every scenario starts from the same
child seed. This is the common-random-numbers idea for variance reduction; the
honest caveat is that it shares *seed streams*, not perfectly synchronised draws,
because different configs consume the RNG stream at different points.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from clinic_des.clinic import run_replication
from clinic_des.metrics import AggregatedKPIs, aggregate_kpis, compute_kpis

# The five `PLAN.md §8` scenarios in comparison order: baseline (reference) then
# the four interventions. Each entry is (name, path-to-full-baseline-schema YAML).
DEFAULT_SCENARIO_SPECS: tuple[tuple[str, str], ...] = (
    ("baseline", "config/baseline.yaml"),
    ("add_psychiatrist", "config/scenario_add_psychiatrist.yaml"),
    ("low_noshow", "config/scenario_low_noshow.yaml"),
    ("overbooking", "config/scenario_overbooking.yaml"),
    ("staggered", "config/scenario_staggered.yaml"),
)


@dataclass(frozen=True)
class Scenario:
    """A named scenario: a display name and its fully-loaded config dict."""

    name: str
    config: dict


@dataclass(frozen=True)
class ScenarioResult:
    """One scenario's swept result.

    Holds the aggregated KPIs (mean + 95% CI over replications) plus the raw
    per-replication run dicts (``run_replication`` output) that ``report.py``
    reuses to derive plots.
    """

    name: str
    config: dict
    aggregated: AggregatedKPIs
    rep_results: tuple[dict, ...]


@dataclass(frozen=True)
class ComparisonResult:
    """The full sweep: one ``ScenarioResult`` per scenario, plus run params."""

    scenarios: tuple[ScenarioResult, ...]
    reps: int
    seed: int


def load_scenarios(
    specs: tuple[tuple[str, str], ...],
    loader: Callable[[str], dict],
) -> list[Scenario]:
    """Load each ``(name, path)`` spec into a ``Scenario`` via ``loader``.

    ``loader`` is injected (in production it is ``main.load_config``) so this
    module never imports the IO/validation layer, avoiding a circular import and
    keeping the sweep pure. Order is preserved.
    """
    return [Scenario(name=name, config=loader(path)) for name, path in specs]


def run_scenario(scenario: Scenario, reps: int, seed: int) -> ScenarioResult:
    """Run ``reps`` replications of one scenario and aggregate their KPIs.

    Rebuilds ``SeedSequence(seed).spawn(reps)`` here (seed passed explicitly, not
    read from config) so every scenario shares the same per-rep seed streams —
    common random numbers. Each replication runs on its own ``default_rng`` child
    and its KPIs are aggregated into means + 95% CIs.
    """
    children = np.random.SeedSequence(seed).spawn(reps)
    rep_results = [
        run_replication(scenario.config, np.random.default_rng(child))
        for child in children
    ]
    aggregated = aggregate_kpis(
        [compute_kpis(result, scenario.config) for result in rep_results]
    )
    return ScenarioResult(
        name=scenario.name,
        config=scenario.config,
        aggregated=aggregated,
        rep_results=tuple(rep_results),
    )


def run_scenarios(
    scenarios: list[Scenario], reps: int, seed: int
) -> ComparisonResult:
    """Run every scenario at ``reps`` replications under a shared ``seed``.

    Pure: no plotting and no disk IO (both live in ``report.py``). Returns a
    ``ComparisonResult`` preserving scenario order.
    """
    results = tuple(run_scenario(scenario, reps, seed) for scenario in scenarios)
    return ComparisonResult(scenarios=results, reps=reps, seed=seed)
