"""Behavioural tests for the M8 steady-state ward simulation (``ward.py``).

Runs the real ``run_ward_replication`` pipeline (SimPy) and asserts the §10
validation rows that need an actual run: occupancy bounded (row 1), beds→∞ ⇒ no
turn-away/delay (row 2), heavy load ⇒ turn-aways + saturation (row 3), the
**Erlang-B analytic** blocking check at ``K=0`` (row 4), determinism (row 5), the
**warm-up-matters** transient-vs-steady contrast (row 6), and the carried-load /
Little's-Law-for-beds identity (row 8).

Speed: the baseline horizon is 425 days; every test here uses a SHORT horizon
(120–200 days) except the Erlang-B check, which needs a long window for a
few-percent match and is deliberately the one slow test (still ~1-2 s). Fixed
seeds throughout so nothing is flaky.
"""

from __future__ import annotations

import copy

import numpy as np
import pytest

from clinic_des.ward import run_ward_replication
from clinic_des.ward_metrics import compute_ward_kpis

# A baseline-shaped ward config with a SHORT horizon for fast unit tests. Deep-copy
# and mutate a fresh dict per test so no shared mutable state leaks between tests.
_BASE_WARD_CONFIG = {
    "beds": {"count": 20},
    "admissions": {"rate_per_day": 2.5},
    "length_of_stay": {"mean_days": 7.0, "sd_days": 4.0},
    "waiting_list": {"capacity": 5},
    "run": {
        "horizon_days": 150.0,
        "warmup_days": 30.0,
        "num_replications": 1,
        "seed": 42,
    },
}


def _ward_config(**run_overrides):
    """Fresh deep copy of the base config with ``run`` / section overrides applied.

    Keys with a dot (``"beds.count"``) target a nested section; bare ``run`` keys
    (``horizon_days=...``) patch the ``run`` block.
    """
    config = copy.deepcopy(_BASE_WARD_CONFIG)
    for key, value in run_overrides.items():
        if "." in key:
            section, field = key.split(".", 1)
            config[section][field] = value
        else:
            config["run"][key] = value
    return config


def _run(config, seed=42):
    rng = np.random.default_rng(seed)
    return compute_ward_kpis(run_ward_replication(config, rng))


# --------------------------------------------------------------------------- #
# Row 1: occupancy is always in [0, 1] — baseline and extremes.
# --------------------------------------------------------------------------- #


def test_occupancy_is_bounded_on_baseline_run():
    kpis = _run(_ward_config(horizon_days=200.0, warmup_days=40.0))

    assert 0.0 <= kpis.occupancy_rate <= 1.0
    # Baseline offered load a/N = 17.5/20 -> occupancy lands in the target band.
    assert 0.7 <= kpis.occupancy_rate <= 0.95


def test_occupancy_is_bounded_under_extreme_configs():
    heavy = _run(_ward_config(**{"beds.count": 2, "admissions.rate_per_day": 3.0}))
    light = _run(_ward_config(**{"beds.count": 1000}))

    assert 0.0 <= heavy.occupancy_rate <= 1.0
    assert 0.0 <= light.occupancy_rate <= 1.0


# --------------------------------------------------------------------------- #
# Row 2: beds -> infinity ⇒ never blocked, never delayed.
# --------------------------------------------------------------------------- #


def test_unlimited_beds_have_no_turn_away_and_no_delay():
    # Act
    kpis = _run(_ward_config(**{"beds.count": 1000}))

    # Assert — every arrival is admitted immediately.
    assert kpis.num_admitted > 0
    assert kpis.turn_away_rate == 0.0
    assert kpis.num_turned_away == 0
    assert kpis.mean_admission_delay_days < 1e-9
    assert kpis.p90_admission_delay_days < 1e-9


# --------------------------------------------------------------------------- #
# Row 3: heavy load ⇒ turn-aways appear and occupancy saturates.
# --------------------------------------------------------------------------- #


def test_heavy_load_produces_turn_aways_and_high_occupancy():
    # N=3 beds, a = 2.0*7 = 14 Erlang ⇒ a/N ~ 4.7: grossly overloaded.
    kpis = _run(
        _ward_config(**{"beds.count": 3, "admissions.rate_per_day": 2.0})
    )

    assert kpis.turn_away_rate > 0.1
    assert kpis.num_turned_away > 0
    assert kpis.occupancy_rate > 0.9
    assert kpis.occupancy_rate <= 1.0


# --------------------------------------------------------------------------- #
# Row 4: Erlang-B analytic blocking. K=0 ⇒ pure loss (M/G/N/N); the blocking
# probability is ErlangB(N, a) with a = rate*mean_LOS, INSENSITIVE to LOS shape.
# --------------------------------------------------------------------------- #


def _erlang_b(num_servers: int, offered_load: float) -> float:
    """Erlang-B blocking probability via the numerically stable recursion.

    B(0) = 1 ; B(k) = a*B(k-1) / (k + a*B(k-1)).
    """
    blocking = 1.0
    for k in range(1, num_servers + 1):
        blocking = offered_load * blocking / (k + offered_load * blocking)
    return blocking


def test_pure_loss_turn_away_matches_erlang_b(capsys):
    # Arrange — K=0 pure loss, N=20, a = 2.5*7 = 17.5. Long window for a few-%
    # match; average two seeds to knock down Monte-Carlo (and autocorrelation)
    # noise. ~6000 arrivals/rep, so this is the one deliberately slow test (~1-2s).
    num_beds = 20
    offered_load = 2.5 * 7.0
    analytic = _erlang_b(num_beds, offered_load)

    config = _ward_config(
        **{"waiting_list.capacity": 0},
        horizon_days=2500.0,
        warmup_days=100.0,
    )
    rates = [_run(config, seed=s).turn_away_rate for s in (42, 7)]
    simulated = float(np.mean(rates))

    # Assert — MC noise on ~6k arrivals with autocorrelation is a few tenths of a
    # percent; abs 0.02 is a comfortable, non-flaky band around the ~9.7% target.
    print(
        f"\n[Erlang-B] N={num_beds} a={offered_load} "
        f"analytic={analytic:.4f} simulated={simulated:.4f} "
        f"abs_diff={abs(simulated - analytic):.4f}"
    )
    assert analytic == pytest.approx(0.097, abs=0.005)  # sanity on the recursion
    assert simulated == pytest.approx(analytic, abs=0.02)


# --------------------------------------------------------------------------- #
# Row 5: determinism — same seed ⇒ identical KPIs + records; seeds differ.
# --------------------------------------------------------------------------- #


def test_same_seed_gives_identical_kpis_and_records():
    config = _ward_config()

    result_a = run_ward_replication(config, np.random.default_rng(123))
    result_b = run_ward_replication(config, np.random.default_rng(123))

    assert compute_ward_kpis(result_a) == compute_ward_kpis(result_b)
    assert result_a["records"] == result_b["records"]


def test_different_seeds_give_different_runs():
    config = _ward_config()

    kpis_a = _run(config, seed=1)
    kpis_b = _run(config, seed=2)

    assert kpis_a != kpis_b
    # ...but both remain valid, bounded runs.
    for kpis in (kpis_a, kpis_b):
        assert 0.0 <= kpis.occupancy_rate <= 1.0


# --------------------------------------------------------------------------- #
# Row 6: warm-up matters. The ward starts EMPTY, so occupancy over an early
# transient window [0, W] is clearly below the steady window [W, H]. Both windows
# are computed from the SAME run's records by re-pointing the metrics window, so
# the contrast isolates exactly the empty-start downward bias the warm-up deletes.
# --------------------------------------------------------------------------- #


def test_warmup_removes_empty_start_downward_bias(capsys):
    # Arrange — one longer run (400 d) so the steady window is well-sampled.
    config = _ward_config(horizon_days=400.0, warmup_days=60.0)
    run_result = run_ward_replication(config, np.random.default_rng(42))
    records = run_result["records"]
    num_beds = run_result["num_beds"]

    def occupancy(window_start, window_end):
        return compute_ward_kpis(
            {
                "records": records,
                "num_beds": num_beds,
                "horizon_days": window_end,
                "warmup_days": window_start,
            }
        ).occupancy_rate

    # Act — transient [0, 20] (ward filling from empty) vs steady [60, 400]. The
    # early window is kept short so the empty-start ramp dominates and the gap is
    # comfortably separated (not a rounding-level margin).
    transient = occupancy(0.0, 20.0)
    steady = occupancy(60.0, 400.0)

    # Assert — the transient is comfortably lower; deleting warm-up removes a real
    # downward bias, not a rounding-level artefact.
    print(
        f"\n[Warm-up] transient[0,20]={transient:.4f} "
        f"steady[60,400]={steady:.4f} lift={steady - transient:.4f}"
    )
    assert transient < steady - 0.12
    assert 0.0 <= transient <= 1.0
    assert 0.0 <= steady <= 1.0


# --------------------------------------------------------------------------- #
# Row 8: carried load / Little's Law for beds.
# occupancy*N = mean busy beds ≈ throughput_admitted_per_day * mean_LOS.
# --------------------------------------------------------------------------- #


def test_carried_load_matches_little_law_for_beds(capsys):
    # A long-ish steady window keeps the boundary (censoring/straddler) effects
    # small so L ≈ λ_eff · W holds within a modest tolerance.
    config = _ward_config(horizon_days=600.0, warmup_days=60.0)
    kpis = _run(config, seed=42)

    mean_los = config["length_of_stay"]["mean_days"]
    carried = kpis.occupancy_rate * kpis.num_beds
    littles = kpis.throughput_admitted_per_day * mean_los

    print(
        f"\n[Little's law] occupancy*N={carried:.3f} "
        f"throughput*E[LOS]={littles:.3f} "
        f"rel_err={abs(carried - littles) / carried:.4f}"
    )
    assert carried == pytest.approx(littles, rel=0.15)
