"""M1 invariant tests for ``clinic_des.distributions.sample_exponential``.

Covers PLAN.md §10 "distribution bounds" and "seed control" for the single M1
sampler. Only the exponential helper exists at M1 — triangular/lognormal are M2
and are deliberately NOT tested here.
"""

from __future__ import annotations

import numpy as np
import pytest

from clinic_des.distributions import (
    sample_bernoulli,
    sample_exponential,
    sample_lognormal,
    sample_normal,
    sample_triangular,
)


def test_sample_exponential_returns_positive_for_valid_mean():
    # Arrange
    rng = np.random.default_rng(0)

    # Act
    value = sample_exponential(rng, mean=20.0)

    # Assert
    assert value > 0.0
    assert isinstance(value, float)


@pytest.mark.parametrize("bad_mean", [0, 0.0, -1, -5.5])
def test_sample_exponential_raises_value_error_for_non_positive_mean(bad_mean):
    # Arrange
    rng = np.random.default_rng(0)

    # Act / Assert
    with pytest.raises(ValueError):
        sample_exponential(rng, mean=bad_mean)


def test_sample_exponential_is_reproducible_with_same_seed():
    # Arrange
    rng_a = np.random.default_rng(123)
    rng_b = np.random.default_rng(123)

    # Act
    draws_a = [sample_exponential(rng_a, 10.0) for _ in range(50)]
    draws_b = [sample_exponential(rng_b, 10.0) for _ in range(50)]

    # Assert
    assert draws_a == draws_b


def test_sample_exponential_differs_across_seeds():
    # Arrange
    rng_a = np.random.default_rng(1)
    rng_b = np.random.default_rng(2)

    # Act
    draws_a = [sample_exponential(rng_a, 10.0) for _ in range(50)]
    draws_b = [sample_exponential(rng_b, 10.0) for _ in range(50)]

    # Assert
    assert draws_a != draws_b


def test_sample_exponential_empirical_mean_approximates_requested_mean():
    # Arrange
    rng = np.random.default_rng(2024)
    requested_mean = 20.0
    num_draws = 50_000

    # Act
    draws = [sample_exponential(rng, requested_mean) for _ in range(num_draws)]
    empirical_mean = float(np.mean(draws))

    # Assert — loose tolerance: exponential has high variance, so allow 5%.
    assert empirical_mean == pytest.approx(requested_mean, rel=0.05)


def test_sample_exponential_draws_are_all_strictly_positive_over_many_samples():
    # Arrange
    rng = np.random.default_rng(7)

    # Act
    draws = [sample_exponential(rng, 5.0) for _ in range(10_000)]

    # Assert
    assert all(d > 0.0 for d in draws)


# --------------------------------------------------------------------------- #
# M2 — sample_triangular (PLAN.md §6: registration / triage / pharmacy)        #
# --------------------------------------------------------------------------- #


def test_sample_triangular_stays_within_bounds_over_many_draws():
    # Arrange
    rng = np.random.default_rng(0)
    low, mode, high = 2.0, 4.0, 7.0

    # Act
    draws = [sample_triangular(rng, low, mode, high) for _ in range(10_000)]

    # Assert — a triangular variate is always within [low, high].
    assert all(low <= d <= high for d in draws)
    assert isinstance(draws[0], float)


@pytest.mark.parametrize(
    "low,mode,high",
    [
        (5.0, 3.0, 7.0),  # low > mode
        (2.0, 9.0, 7.0),  # mode > high
        (5.0, 5.0, 5.0),  # low >= high (degenerate)
        (7.0, 6.0, 4.0),  # low > high
    ],
)
def test_sample_triangular_raises_value_error_for_bad_params(low, mode, high):
    # Arrange
    rng = np.random.default_rng(0)

    # Act / Assert
    with pytest.raises(ValueError):
        sample_triangular(rng, low, mode, high)


def test_sample_triangular_is_reproducible_with_same_seed():
    # Arrange
    rng_a = np.random.default_rng(123)
    rng_b = np.random.default_rng(123)

    # Act
    draws_a = [sample_triangular(rng_a, 2.0, 4.0, 7.0) for _ in range(50)]
    draws_b = [sample_triangular(rng_b, 2.0, 4.0, 7.0) for _ in range(50)]

    # Assert
    assert draws_a == draws_b


# --------------------------------------------------------------------------- #
# M2 — sample_lognormal (PLAN.md §6: consult; REAL-SPACE mean/sd)              #
# --------------------------------------------------------------------------- #


def test_sample_lognormal_returns_positive_float():
    # Arrange
    rng = np.random.default_rng(0)

    # Act
    value = sample_lognormal(rng, mean=20.0, sd=7.0)

    # Assert
    assert value > 0.0
    assert isinstance(value, float)


def test_sample_lognormal_draws_are_all_strictly_positive_over_many_samples():
    # Arrange
    rng = np.random.default_rng(7)

    # Act
    draws = [sample_lognormal(rng, 20.0, 7.0) for _ in range(10_000)]

    # Assert
    assert all(d > 0.0 for d in draws)


@pytest.mark.parametrize("bad_mean", [0, 0.0, -1, -5.5])
def test_sample_lognormal_raises_value_error_for_non_positive_mean(bad_mean):
    # Arrange
    rng = np.random.default_rng(0)

    # Act / Assert
    with pytest.raises(ValueError):
        sample_lognormal(rng, mean=bad_mean, sd=7.0)


@pytest.mark.parametrize("bad_sd", [0, 0.0, -1, -3.5])
def test_sample_lognormal_raises_value_error_for_non_positive_sd(bad_sd):
    # Arrange
    rng = np.random.default_rng(0)

    # Act / Assert
    with pytest.raises(ValueError):
        sample_lognormal(rng, mean=20.0, sd=bad_sd)


def test_sample_lognormal_recovers_real_space_mean_and_sd():
    # Arrange — the #1 M2 correctness risk: numpy's lognormal takes the
    # UNDERLYING normal's mu/sigma, so the helper must convert. Verify that
    # real-space (mean=20, sd=7) is what many draws actually recover.
    rng = np.random.default_rng(2024)
    requested_mean, requested_sd = 20.0, 7.0
    num_draws = 50_000

    # Act
    draws = np.array(
        [sample_lognormal(rng, requested_mean, requested_sd) for _ in range(num_draws)]
    )
    empirical_mean = float(draws.mean())
    empirical_sd = float(draws.std(ddof=1))

    # Assert — mean recovers tightly; sd is noisier for a skewed distribution.
    assert empirical_mean == pytest.approx(requested_mean, rel=0.04)
    assert empirical_sd == pytest.approx(requested_sd, rel=0.08)


def test_sample_lognormal_is_reproducible_with_same_seed():
    # Arrange
    rng_a = np.random.default_rng(321)
    rng_b = np.random.default_rng(321)

    # Act
    draws_a = [sample_lognormal(rng_a, 20.0, 7.0) for _ in range(50)]
    draws_b = [sample_lognormal(rng_b, 20.0, 7.0) for _ in range(50)]

    # Assert
    assert draws_a == draws_b


# --------------------------------------------------------------------------- #
# M2 — sample_bernoulli (PLAN.md §3: needs-pharmacy branch)                    #
# --------------------------------------------------------------------------- #


def test_sample_bernoulli_frequency_approximates_p():
    # Arrange
    rng = np.random.default_rng(2024)
    p = 0.70
    num_draws = 50_000

    # Act
    successes = sum(sample_bernoulli(rng, p) for _ in range(num_draws))
    frequency = successes / num_draws

    # Assert — loose tolerance around the requested probability.
    assert frequency == pytest.approx(p, abs=0.02)


def test_sample_bernoulli_returns_bool():
    # Arrange
    rng = np.random.default_rng(0)

    # Act
    value = sample_bernoulli(rng, 0.5)

    # Assert
    assert isinstance(value, bool)


@pytest.mark.parametrize("bad_p", [-0.1, -1, 1.1, 2.0])
def test_sample_bernoulli_raises_value_error_for_p_outside_unit_interval(bad_p):
    # Arrange
    rng = np.random.default_rng(0)

    # Act / Assert
    with pytest.raises(ValueError):
        sample_bernoulli(rng, bad_p)


def test_sample_bernoulli_is_reproducible_with_same_seed():
    # Arrange
    rng_a = np.random.default_rng(99)
    rng_b = np.random.default_rng(99)

    # Act
    draws_a = [sample_bernoulli(rng_a, 0.7) for _ in range(50)]
    draws_b = [sample_bernoulli(rng_b, 0.7) for _ in range(50)]

    # Assert
    assert draws_a == draws_b


# --------------------------------------------------------------------------- #
# M3 — sample_normal (PLAN.md §6: arrival punctuality noise, may be negative)  #
# --------------------------------------------------------------------------- #


def test_sample_normal_recovers_mean_and_sd_over_many_draws():
    # Arrange — punctuality noise around a slot; recover the requested moments.
    rng = np.random.default_rng(2024)
    requested_mean, requested_sd = 0.0, 8.0
    num_draws = 50_000

    # Act
    draws = np.array(
        [sample_normal(rng, requested_mean, requested_sd) for _ in range(num_draws)]
    )
    empirical_mean = float(draws.mean())
    empirical_sd = float(draws.std(ddof=1))

    # Assert — loose tolerance; mean 0 makes a relative check meaningless, so
    # bound the mean absolutely and the sd relatively.
    assert empirical_mean == pytest.approx(requested_mean, abs=0.2)
    assert empirical_sd == pytest.approx(requested_sd, rel=0.03)


def test_sample_normal_can_return_negative_values():
    # Arrange — a mean-0 normal must produce early (negative) arrivals; unlike
    # the other samplers, sample_normal is deliberately unbounded below.
    rng = np.random.default_rng(0)

    # Act
    draws = [sample_normal(rng, 0.0, 8.0) for _ in range(1_000)]

    # Assert
    assert min(draws) < 0.0
    assert any(d > 0.0 for d in draws)


def test_sample_normal_accepts_zero_mean():
    # Arrange / Act — mean 0 is valid (only sd is restricted).
    rng = np.random.default_rng(1)
    value = sample_normal(rng, 0.0, 5.0)

    # Assert
    assert isinstance(value, float)


@pytest.mark.parametrize("bad_sd", [0, 0.0, -1, -4.5])
def test_sample_normal_raises_value_error_for_non_positive_sd(bad_sd):
    # Arrange
    rng = np.random.default_rng(0)

    # Act / Assert
    with pytest.raises(ValueError):
        sample_normal(rng, 0.0, bad_sd)


def test_sample_normal_is_reproducible_with_same_seed():
    # Arrange
    rng_a = np.random.default_rng(321)
    rng_b = np.random.default_rng(321)

    # Act
    draws_a = [sample_normal(rng_a, 0.0, 8.0) for _ in range(50)]
    draws_b = [sample_normal(rng_b, 0.0, 8.0) for _ in range(50)]

    # Assert
    assert draws_a == draws_b
