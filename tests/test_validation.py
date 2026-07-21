"""M7 — PLAN.md §10 validation suite ("how to know it is not lying").

This module is the *explicit, documented* home for the `PLAN.md §10` model-sanity
checks. It CONSOLIDATES checks that grew up scattered across the milestone suites
(utilisation ∈ [0,1] in ``test_metrics``, no-show=1.0 / huge-count in
``test_clinic``/``test_metrics``, CI aggregation in ``test_aggregate``,
determinism in ``test_clinic``, config fail-fast in ``test_config``) and ADDS the
one §10 check that had no home: the **Little's Law (L ≈ λW) spot-check**.

Every test name and comment maps back to a bullet of `PLAN.md §10`:

    §10.1 Utilisation sanity     — every util ∈ [0, 1]
    §10.2 Little's Law           — L ≈ λW, computed two independent ways
    §10.3 Replications + CI      — ≥30 reps → means with finite 95% CIs
    §10.4 Degenerate checks      — no-show=1.0 (nobody seen); huge psychiatrist
                                   count (wait → service time only)
    §10.5 Seed control           — fixed seed ⇒ identical; varied ⇒ different

Statistical checks carry deliberate slack (Little's Law is an approximate,
grid-sampled identity here) but are kept tight enough to catch a real modelling
error — the tolerances are justified inline where they are used.
"""

from __future__ import annotations

import copy

import numpy as np
import pytest

from clinic_des.clinic import run_replication
from clinic_des.metrics import aggregate_kpis, compute_kpis
from clinic_des.report import make_time_grid, sample_in_system

# --------------------------------------------------------------------------- #
# Tolerances (justified where used).
# --------------------------------------------------------------------------- #

# Relative-error band for the Little's Law identity L ≈ λW. Empirically the
# grid-sampled L and the per-patient λW agree to within ~0.006 across seeds when
# both use the operating-span window T; 0.05 gives ~8× slack for the 5-minute
# left-Riemann grid approximation while still failing loudly on a real error
# (e.g. using the horizon window instead of the span pushes the error to 0.24+).
LITTLE_LAW_REL_TOL = 0.05

# A psychiatrist that is idle-fast when massively over-provisioned: waits must
# collapse to (numerical) zero. 1e-6 min is far below any real queueing delay.
NEAR_ZERO_WAIT_MINUTES = 1e-6


# --------------------------------------------------------------------------- #
# Little's Law helper — computes L, λ, W the two independent ways (§10.2).
# --------------------------------------------------------------------------- #


def _littles_law_terms(run_result: dict, config: dict) -> dict:
    """Compute the Little's Law terms two INDEPENDENT ways for one run.

    Returns a dict with ``L_est`` (time-average number in system, measured from
    the queue-length TIME SERIES via grid sampling) and ``lam_W`` (arrival rate ×
    mean time in system, measured from PER-PATIENT durations). The two are
    computed from different data — the whole point of the check.

    Window choice (documented): ``T = operating span = max(horizon, makespan)``,
    read from ``compute_kpis(...).operating_span_minutes``. The span (not the
    horizon) is used for BOTH ``λ`` and the grid so the presence intervals of
    patients still on-site when the doors close — this is a deliberately
    over-capacity clinic (ρ≈1.4, `PLAN.md §3`), so the day drains well past the
    horizon — are fully inside the integration window. With ``T = horizon`` the
    grid truncates those tails and the identity fails (~0.25 rel error); with
    ``T = span`` it holds to grid error (~0.006).
    """
    records = run_result["patients"]
    kpis = compute_kpis(run_result, config)

    # T is the shared observation window for both computations.
    span = kpis.operating_span_minutes

    # W = mean time in system = mean(depart − arrival). Cross-check against the
    # KPI layer's own mean_time_in_clinic (same quantity, computed independently).
    durations = [r.depart_time - r.arrival_time for r in records]
    mean_time = float(np.mean(durations))

    # λ = admitted patients / observation window (per-patient count basis).
    lam = len(records) / span

    # L = (1/T)∫N(t)dt, approximated by the mean of the queue-length time series
    # N(t) = #{p: arrival ≤ t < depart} sampled on a 5-minute grid over [0, span).
    # This uses the SAME sampler the report's queue-length plot uses as an L(t)
    # source (build_plan M6 note), so no bespoke counting logic is introduced.
    grid = make_time_grid(span)
    l_est = float(np.mean(sample_in_system(records, grid)))

    return {
        "L_est": l_est,
        "lam": lam,
        "W": mean_time,
        "W_kpi": kpis.mean_time_in_clinic,
        "lam_W": lam * mean_time,
        "span": span,
        "n": len(records),
    }


# --------------------------------------------------------------------------- #
# §10.2 — Little's Law spot-check (L ≈ λW). The headline NEW check.
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("seed", [42, 7, 123, 2024])
def test_littles_law_system_level_L_approx_lambda_W(baseline_config, seed):
    """§10.2: system-level L ≈ λW across several seeds (not a fluke).

    L is measured from the queue-length time series (grid sampling of N(t));
    λW is measured from per-patient arrival counts and durations. Two entirely
    different computations that must agree — the real content of Little's Law as
    a model-sanity check. Run over 4 seeds so it is demonstrably not a fluke.
    """
    # Arrange
    rng = np.random.default_rng(seed)

    # Act
    run_result = run_replication(baseline_config, rng)
    terms = _littles_law_terms(run_result, baseline_config)
    rel_error = abs(terms["L_est"] - terms["lam_W"]) / terms["lam_W"]

    # Emit the actual numbers so the reviewer can see the identity hold and by
    # how much (visible with `pytest -s` or on failure).
    print(
        f"[Little's Law] seed={seed} N={terms['n']} span={terms['span']:.1f} "
        f"W={terms['W']:.2f} lambda={terms['lam']:.4f} "
        f"lambda*W={terms['lam_W']:.3f} L_est={terms['L_est']:.3f} "
        f"rel_error={rel_error:.4f}"
    )

    # Assert: the two independent estimates agree to within the grid tolerance.
    assert rel_error < LITTLE_LAW_REL_TOL, (
        f"Little's Law violated at seed {seed}: L_est={terms['L_est']:.3f} vs "
        f"lambda*W={terms['lam_W']:.3f} (rel {rel_error:.3f} >= {LITTLE_LAW_REL_TOL})"
    )
    # Sanity: the W used for λW is the same quantity the KPI layer reports.
    assert terms["W"] == pytest.approx(terms["W_kpi"], rel=1e-9)


def test_littles_law_fails_with_wrong_window_but_holds_with_span(baseline_config):
    """§10.2: the window choice is load-bearing — document it with a contrast.

    The identity holds only when λ and the grid share the operating-span window.
    Using the horizon window truncates the drain tail and breaks it. This test
    pins that reasoning so the span choice cannot be silently "simplified" back
    to the horizon.
    """
    # Arrange
    run_result = run_replication(baseline_config, np.random.default_rng(42))
    records = run_result["patients"]
    kpis = compute_kpis(run_result, baseline_config)
    W = float(np.mean([r.depart_time - r.arrival_time for r in records]))
    span = kpis.operating_span_minutes
    horizon = kpis.horizon_minutes

    # Act — span window (correct) vs horizon window (wrong) for BOTH L and λ.
    span_grid = make_time_grid(span)
    l_span = float(np.mean(sample_in_system(records, span_grid)))
    rel_span = abs(l_span - (len(records) / span) * W) / ((len(records) / span) * W)

    horizon_grid = make_time_grid(horizon)
    l_horizon = float(np.mean(sample_in_system(records, horizon_grid)))
    rel_horizon = (
        abs(l_horizon - (len(records) / horizon) * W) / ((len(records) / horizon) * W)
    )

    # Assert — span holds tightly; horizon is materially worse (drain tail lost).
    assert rel_span < LITTLE_LAW_REL_TOL
    assert rel_horizon > 0.15  # the over-capacity day drains well past 510 min
    assert span > horizon  # makespan exceeds the horizon under ρ≈1.4 overload


@pytest.mark.parametrize("seed", [42, 7, 123])
def test_littles_law_single_resource_psychiatrist(baseline_config, seed):
    """§10.2 (optional): Little's Law for the psychiatrist consult subsystem.

    Applied to the "in service" subsystem: L_consult (mean number mid-consult,
    from the timestamp series) ≈ λ_consult · W_consult (throughput × mean consult
    duration). This equals ``util_psychiatrist × capacity`` by construction, so it
    doubles as a cross-check that the utilisation denominator is correct.
    """
    # Arrange
    run_result = run_replication(baseline_config, np.random.default_rng(seed))
    records = run_result["patients"]
    kpis = compute_kpis(run_result, baseline_config)
    span = kpis.operating_span_minutes
    seen = [r for r in records if r.consult_start is not None]

    # Act — L from the consult time series; λW from per-patient consult durations.
    W_consult = float(np.mean([r.consult_end - r.consult_start for r in seen]))
    lam_consult = len(seen) / span
    grid = make_time_grid(span)
    l_consult = float(
        np.mean(
            [
                sum(
                    1
                    for r in seen
                    if r.consult_start <= t < r.consult_end
                )
                for t in grid
            ]
        )
    )
    rel_error = abs(l_consult - lam_consult * W_consult) / (lam_consult * W_consult)
    capacity = baseline_config["psychiatrist"]["count"]

    # Assert — identity holds, and λW matches util×capacity (denominator check).
    assert rel_error < LITTLE_LAW_REL_TOL
    assert lam_consult * W_consult == pytest.approx(
        kpis.util_psychiatrist * capacity, rel=1e-6
    )


# --------------------------------------------------------------------------- #
# §10.1 — Utilisation sanity: every util ∈ [0, 1].
# --------------------------------------------------------------------------- #


def test_utilisation_within_unit_interval_on_baseline(baseline_config):
    """§10.1: every resource utilisation ∈ [0, 1] on the baseline day.

    (Also covered structurally in test_metrics; restated here as the explicit
    §10-labelled assertion.) Adds the sanity signal that the psychiatrist — the
    scarce bottleneck (ρ≈1.4, `PLAN.md §3`) — runs near saturation and far above
    the lightly-loaded registration/triage clerks.
    """
    # Arrange / Act
    kpis = compute_kpis(
        run_replication(baseline_config, np.random.default_rng(42)), baseline_config
    )
    utils = (
        kpis.util_psychiatrist,
        kpis.util_registration,
        kpis.util_triage,
        kpis.util_pharmacy,
    )

    # Assert — bounded, and the bottleneck signal.
    for util in utils:
        assert 0.0 <= util <= 1.0
    # Near-saturation sanity: psychiatrist util is high (≥0.75 across all seeds
    # sampled) and dominates the lightly-loaded reg/triage pools. NOTE: we do NOT
    # assert it is THE single highest util — the pharmacist (capacity 1, ~0.89)
    # runs comparably saturated and can edge it on a given seed; asserting a strict
    # max would be a false, flaky claim. Near-saturation is the honest signal.
    assert kpis.util_psychiatrist >= 0.75
    assert kpis.util_psychiatrist > kpis.util_registration
    assert kpis.util_psychiatrist > kpis.util_triage


def test_utilisation_within_unit_interval_on_underloaded_config(baseline_config):
    """§10.1: utilisation stays ∈ [0, 1] on a *second, differently-loaded* config.

    A generously-provisioned clinic (many psychiatrists) drives utilisations down
    but must never go negative or exceed 1 — the invariant holds for any config,
    not just the baseline.
    """
    # Arrange — over-provision the bottleneck so the day is under-loaded.
    config = copy.deepcopy(baseline_config)
    config["psychiatrist"]["count"] = 20

    # Act
    kpis = compute_kpis(run_replication(config, np.random.default_rng(42)), config)

    # Assert
    for util in (
        kpis.util_psychiatrist,
        kpis.util_registration,
        kpis.util_triage,
        kpis.util_pharmacy,
    ):
        assert 0.0 <= util <= 1.0
    # Under-loaded: the bottleneck relaxes well below saturation.
    assert kpis.util_psychiatrist < 0.5


# --------------------------------------------------------------------------- #
# §10.4 — Degenerate / extreme checks.
# --------------------------------------------------------------------------- #


def test_no_show_probability_one_means_nobody_seen(baseline_config):
    """§10.4: no-show=1.0 (+ walk-ins off) ⇒ nobody is seen, no records at all.

    Every scheduled patient no-shows and walk-ins are disabled, so the clinic runs
    an empty day: num_seen == 0, no-shows == everyone scheduled, patients == [].
    """
    # Arrange — 100% no-show and no walk-ins to fill the void.
    config = copy.deepcopy(baseline_config)
    config["schedule"]["no_show_probability"] = 1.0
    config["walk_ins"]["rate_per_day"] = 0

    # Act
    result = run_replication(config, np.random.default_rng(42))

    # Assert — clean zero-patient run.
    assert result["num_seen"] == 0
    assert result["seen"] == 0
    assert result["no_shows"] == result["scheduled"]
    assert result["patients"] == []
    assert result["walk_ins"] == 0


def test_huge_psychiatrist_count_collapses_wait_to_zero(baseline_config):
    """§10.4: a huge psychiatrist pool ⇒ psychiatrist wait → ~0.

    With effectively unlimited consult rooms nobody queues for the psychiatrist,
    so both mean and p90 wait collapse to (numerical) zero — total time in clinic
    reduces to the registration+triage+consult+pharmacy SERVICE time with no
    psychiatrist queueing. Maps to §10 "psychiatrists to a huge number".
    """
    # Arrange
    config = copy.deepcopy(baseline_config)
    config["psychiatrist"]["count"] = 100

    # Act
    kpis = compute_kpis(run_replication(config, np.random.default_rng(42)), config)

    # Assert — no queueing at the (now over-provisioned) psychiatrist.
    assert kpis.mean_wait_psychiatrist == pytest.approx(0.0, abs=NEAR_ZERO_WAIT_MINUTES)
    assert kpis.p90_wait_psychiatrist == pytest.approx(0.0, abs=NEAR_ZERO_WAIT_MINUTES)


def test_walk_ins_disabled_yields_only_scheduled_patients(baseline_config):
    """§10.4 (extreme): walk_ins.rate_per_day = 0 ⇒ zero walk-ins, all scheduled.

    Disabling the walk-in Poisson source means every admitted record is a
    scheduled patient (``is_walk_in`` False) and the walk-in count is exactly 0.
    """
    # Arrange
    config = copy.deepcopy(baseline_config)
    config["walk_ins"]["rate_per_day"] = 0

    # Act
    result = run_replication(config, np.random.default_rng(42))

    # Assert
    assert result["walk_ins"] == 0
    assert result["num_seen"] > 0  # the scheduled patients still flow through
    assert all(not p.is_walk_in for p in result["patients"])


# --------------------------------------------------------------------------- #
# §10.3 — Replications + confidence intervals.
# --------------------------------------------------------------------------- #


def _run_reps(config: dict, reps: int, seed: int = 42) -> list:
    """Run ``reps`` independent replications with spawned per-rep seeds.

    Mirrors ``main._run_replications`` (SeedSequence.spawn) so the aggregate is
    built from genuinely independent days, not reseeded copies.
    """
    children = np.random.SeedSequence(seed).spawn(reps)
    return [
        compute_kpis(run_replication(config, np.random.default_rng(child)), config)
        for child in children
    ]


def test_thirty_replications_produce_finite_positive_confidence_intervals(
    baseline_config,
):
    """§10.3: ≥30 reps ⇒ reported means carry finite, positive 95% CI half-widths.

    (Depth of the CI math — ddof, t-critical, NaN handling — lives in
    test_aggregate; this is the §10-labelled assertion that a 30-rep aggregate
    yields a usable interval for the headline KPIs.)
    """
    # Arrange / Act — the §10 minimum of 30 independent days.
    aggregated = aggregate_kpis(_run_reps(baseline_config, reps=30))

    # Assert — every headline metric has a real interval around the mean.
    for field in (
        "mean_wait_psychiatrist",
        "p90_wait_psychiatrist",
        "mean_time_in_clinic",
        "util_psychiatrist",
    ):
        metric = getattr(aggregated, field)
        assert metric.n == 30
        assert np.isfinite(metric.half_width)
        assert metric.half_width > 0.0
        assert metric.low < metric.mean < metric.high


def test_confidence_interval_narrows_with_more_replications(baseline_config):
    """§10.3: the 95% CI narrows as replications increase (restated §10 intent).

    More independent days ⇒ a tighter interval around the same mean. Kept light
    (the rigorous ddof/t-critical version is in test_aggregate); here it is the
    §10 sanity that the CI actually shrinks with n.
    """
    # Arrange / Act — same top-level seed, different rep counts.
    few = aggregate_kpis(_run_reps(baseline_config, reps=10)).mean_wait_psychiatrist
    many = aggregate_kpis(_run_reps(baseline_config, reps=40)).mean_wait_psychiatrist

    # Assert — 40-rep half-width is smaller than the 10-rep one.
    assert many.half_width < few.half_width


# --------------------------------------------------------------------------- #
# §10.5 — Seed control (reproducibility).
# --------------------------------------------------------------------------- #


def test_fixed_seed_gives_identical_results(baseline_config):
    """§10.5: same seed ⇒ byte-identical waits and counts (reproducibility).

    Two runs from ``default_rng(same_seed)`` must reproduce exactly — the model
    is deterministic given the seed, with no hidden global RNG state.
    """
    # Arrange / Act
    first = run_replication(baseline_config, np.random.default_rng(2024))
    second = run_replication(baseline_config, np.random.default_rng(2024))

    # Assert — identical waits and every count.
    assert first["waits"] == second["waits"]
    for key in ("num_seen", "scheduled", "no_shows", "walk_ins", "arrived_after_close"):
        assert first[key] == second[key]


def test_different_seeds_give_different_but_valid_results(baseline_config):
    """§10.5: different seeds ⇒ different but still valid runs.

    Varying the seed must produce a genuinely different sample path (waits differ)
    while every run remains a well-formed, non-degenerate clinic day.
    """
    # Arrange / Act
    run_a = run_replication(baseline_config, np.random.default_rng(1))
    run_b = run_replication(baseline_config, np.random.default_rng(2))

    # Assert — the runs differ...
    assert run_a["waits"] != run_b["waits"]
    # ...but both are valid: patients seen, finite non-negative mean wait.
    for run in (run_a, run_b):
        assert run["num_seen"] > 0
        assert np.isfinite(run["mean_wait"])
        assert run["mean_wait"] >= 0.0


# --------------------------------------------------------------------------- #
# §10-adjacent — config validation fail-fast (build_plan M7 row).
# --------------------------------------------------------------------------- #


def test_config_validation_rejects_out_of_range_field(baseline_config_path):
    """§10-adjacent: load_config rejects a malformed/out-of-range config fast.

    (Full coverage of every field rule lives in test_config; this is the
    §10-labelled smoke assertion that an out-of-range value fails fast with a
    clear ValueError rather than silently producing a broken run.) A probability
    outside [0, 1] is the probe.
    """
    # Arrange
    from main import load_config, _validate_config

    valid = load_config(baseline_config_path)  # the shipped baseline must load.
    broken = copy.deepcopy(valid)
    broken["schedule"]["no_show_probability"] = 1.5  # out of [0, 1]

    # Act / Assert — fail fast with a clear message.
    with pytest.raises(ValueError, match="no_show_probability"):
        _validate_config(broken)
