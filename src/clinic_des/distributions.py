"""Seedable sampling helpers.

Every draw pulls randomness from a passed-in NumPy ``Generator`` so runs are
reproducible by construction — nothing here ever touches global ``np.random``
state.

- ``sample_exponential`` (M1): Poisson inter-arrivals and exponential service.
- ``sample_triangular`` (M2): bounded service times (registration/triage/pharmacy).
- ``sample_lognormal`` (M2): right-skewed consult durations (real-space params).
- ``sample_bernoulli`` (M2): branch decisions (e.g. needs-pharmacy).
- ``sample_normal`` (M3): arrival punctuality noise (may be negative).
"""

from __future__ import annotations

import math

import numpy as np


def sample_exponential(rng: np.random.Generator, mean: float) -> float:
    """Return one exponential variate (minutes).

    Pure: all randomness comes from the passed-in ``rng``. Used both for
    Poisson inter-arrival times (``mean = 60 / rate_per_hour``) and for
    exponential service times (``mean = mean_consult_minutes``).

    Args:
        rng: NumPy ``Generator`` supplying the randomness.
        mean: Distribution mean in minutes; must be strictly positive.

    Returns:
        A single strictly-positive float.

    Raises:
        ValueError: If ``mean`` is not strictly positive.
    """
    if mean <= 0:
        raise ValueError(f"mean must be > 0, got {mean}")
    return float(rng.exponential(mean))


def sample_triangular(
    rng: np.random.Generator, low: float, mode: float, high: float
) -> float:
    """Return one triangular variate (minutes), always within ``[low, high]``.

    Bounded and never negative — the right shape for registration, triage, and
    pharmacy service times (``PLAN.md §6``).

    Args:
        rng: NumPy ``Generator`` supplying the randomness.
        low: Lower bound (minimum) of the distribution.
        mode: Most likely value; must satisfy ``low <= mode <= high``.
        high: Upper bound (maximum); must satisfy ``low < high``.

    Returns:
        A single float in ``[low, high]``.

    Raises:
        ValueError: If ``low < high`` or ``low <= mode <= high`` is violated.
    """
    if not low < high:
        raise ValueError(f"require low < high, got low={low}, high={high}")
    if not low <= mode <= high:
        raise ValueError(
            f"require low <= mode <= high, got low={low}, mode={mode}, high={high}"
        )
    return float(rng.triangular(low, mode, high))


def sample_lognormal(rng: np.random.Generator, mean: float, sd: float) -> float:
    """Return one lognormal variate (minutes) with REAL-SPACE ``mean``/``sd``.

    NumPy's ``rng.lognormal(mean, sigma)`` takes the *underlying normal's*
    parameters, not the lognormal's. ``PLAN.md §6`` specifies real-space minutes
    (e.g. mean 20, sd 7), so this helper converts before sampling::

        cv2   = (sd / mean) ** 2
        sigma = sqrt(log(1 + cv2))
        mu    = log(mean) - 0.5 * log(1 + cv2)

    Args:
        rng: NumPy ``Generator`` supplying the randomness.
        mean: Real-space mean in minutes; must be strictly positive.
        sd: Real-space standard deviation in minutes; must be strictly positive.

    Returns:
        A single strictly-positive float whose empirical mean/sd (over many
        draws) approximate ``mean``/``sd``.

    Raises:
        ValueError: If ``mean`` or ``sd`` is not strictly positive.
    """
    if mean <= 0:
        raise ValueError(f"mean must be > 0, got {mean}")
    if sd <= 0:
        raise ValueError(f"sd must be > 0, got {sd}")
    cv2 = (sd / mean) ** 2
    sigma = math.sqrt(math.log(1 + cv2))
    mu = math.log(mean) - 0.5 * math.log(1 + cv2)
    return float(rng.lognormal(mean=mu, sigma=sigma))


def sample_bernoulli(rng: np.random.Generator, p: float) -> bool:
    """Return ``True`` with probability ``p``, else ``False``.

    Used for branch decisions such as "does this patient need pharmacy?".

    Args:
        rng: NumPy ``Generator`` supplying the randomness.
        p: Success probability; must satisfy ``0 <= p <= 1``.

    Returns:
        A Python ``bool`` that is ``True`` with probability ``p``.

    Raises:
        ValueError: If ``p`` is outside ``[0, 1]``.
    """
    if not 0 <= p <= 1:
        raise ValueError(f"p must be in [0, 1], got {p}")
    return bool(rng.random() < p)


def sample_normal(rng: np.random.Generator, mean: float, sd: float) -> float:
    """Return one normal variate; unlike the other samplers, may be negative.

    Used for arrival punctuality noise around a scheduled slot (``PLAN.md §6``),
    where a negative draw (arriving early) is meaningful and correct. ``mean`` is
    unrestricted (0 is valid); only ``sd`` must be strictly positive.

    Args:
        rng: NumPy ``Generator`` supplying the randomness.
        mean: Distribution mean (minutes); any real value, ``0`` included.
        sd: Standard deviation (minutes); must be strictly positive.

    Returns:
        A single float, possibly negative.

    Raises:
        ValueError: If ``sd`` is not strictly positive.
    """
    if sd <= 0:
        raise ValueError(f"sd must be > 0, got {sd}")
    return float(rng.normal(mean, sd))
