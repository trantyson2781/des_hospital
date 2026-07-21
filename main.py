"""CLI entry point for the clinic-des simulation (M3: realistic operating day).

Loads and validates a YAML config, threads the top-level seed into one NumPy
``Generator`` per replication (via ``SeedSequence.spawn`` — the same seam M5
reuses for N-replication CIs), runs each replication, and prints the mean
psychiatrist wait alongside the day's counts (seen / scheduled / no-shows /
walk-ins / arrived-after-close).

Usage:
    python main.py --config config/baseline.yaml --reps 1
    python main.py --scenarios --reps 30 --seed 42

Import resolution: this file prepends the repo's ``src/`` directory to
``sys.path`` so ``clinic_des`` is importable without setting ``PYTHONPATH`` or
installing the package. Run it from the repo root.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np
import yaml

# Make ``src/clinic_des`` importable without requiring PYTHONPATH or an install.
_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from clinic_des.clinic import run_replication  # noqa: E402  (after sys.path setup)
from clinic_des.metrics import (  # noqa: E402
    AggregatedKPIs,
    KPIs,
    MetricCI,
    aggregate_kpis,
    compute_kpis,
)
from clinic_des.scenarios import (  # noqa: E402  (imports no matplotlib)
    DEFAULT_SCENARIO_SPECS,
    load_scenarios,
    run_scenarios,
)
from clinic_des.ward import run_ward_replication  # noqa: E402
from clinic_des.ward_metrics import (  # noqa: E402
    AggregatedWardKPIs,
    WardKPIs,
    aggregate_ward_kpis,
    compute_ward_kpis,
)

# Config keys grouped so validation stays a single readable table.
_REQUIRED_FIELDS = (
    ("psychiatrist", "count"),
    ("registration", "count"),
    ("triage", "count"),
    ("triage", "followup_probability"),
    ("pharmacy", "count"),
    ("pharmacy", "needs_pharmacy_probability"),
    ("schedule", "num_slots"),
    ("schedule", "slots_per_round"),
    ("schedule", "slot_cadence_minutes"),
    ("schedule", "punctuality_sd_minutes"),
    ("schedule", "new_patient_probability"),
    ("schedule", "no_show_probability"),
    ("walk_ins", "rate_per_day"),
    ("run", "horizon_minutes"),
    ("run", "num_replications"),
    ("run", "seed"),
)

# Fields used as integer counts downstream (Resource capacity, SeedSequence.spawn,
# schedule construction); a float here crashes numpy/simpy or silently allows a
# fractional server capacity / slot count.
_INTEGER_FIELDS = frozenset(
    {
        ("psychiatrist", "count"),
        ("registration", "count"),
        ("triage", "count"),
        ("pharmacy", "count"),
        ("schedule", "num_slots"),
        ("schedule", "slots_per_round"),
        ("run", "num_replications"),
    }
)

# Fields interpreted as probabilities: a number in [0, 1] (reject bool). Unlike the
# default positive-number check, 0 is a valid probability, so these are checked
# separately. Nested ``consult`` / ``service_minutes`` values are left to the
# samplers' own ValueError (nested schema validation is deferred — deliberate).
_PROBABILITY_FIELDS = frozenset(
    {
        ("pharmacy", "needs_pharmacy_probability"),
        ("triage", "followup_probability"),
        ("schedule", "new_patient_probability"),
        ("schedule", "no_show_probability"),
    }
)

# Fields interpreted as non-negative numbers: a number >= 0 (reject bool). Unlike
# the default positive-number check, 0 is legal (e.g. ``walk_ins.rate_per_day: 0``
# disables walk-ins). Checked BEFORE the positive-number branch so 0 is accepted.
_NON_NEGATIVE_FIELDS = frozenset(
    {
        ("walk_ins", "rate_per_day"),
    }
)

# --------------------------------------------------------------------------- #
# M8 ward config schema (extension A). The steady-state ward shares NOTHING with
# the clinic schema, so it has its own required-field table and its own numeric
# field-sets validated by ``_validate_ward_config``.
# --------------------------------------------------------------------------- #
HOURS_PER_DAY = 24.0

_WARD_REQUIRED_FIELDS = (
    ("beds", "count"),
    ("admissions", "rate_per_day"),
    ("length_of_stay", "mean_days"),
    ("length_of_stay", "sd_days"),
    ("waiting_list", "capacity"),
    ("run", "horizon_days"),
    ("run", "warmup_days"),
    ("run", "num_replications"),
    ("run", "seed"),
)

# Positive integers (Resource capacity, SeedSequence.spawn); reject bool/float.
_WARD_POSITIVE_INT = frozenset(
    {
        ("beds", "count"),
        ("run", "num_replications"),
    }
)

# Non-negative integers: waiting-list capacity 0 is legal (K=0 ⇒ pure loss).
_WARD_NON_NEGATIVE_INT = frozenset(
    {
        ("waiting_list", "capacity"),
    }
)

# Positive numbers (rates, LOS parameters, horizon); reject bool.
_WARD_POSITIVE_NUMBER = frozenset(
    {
        ("admissions", "rate_per_day"),
        ("length_of_stay", "mean_days"),
        ("length_of_stay", "sd_days"),
        ("run", "horizon_days"),
    }
)

# Non-negative numbers: warm-up 0 is legal (no deletion period); reject bool.
_WARD_NON_NEGATIVE_NUMBER = frozenset(
    {
        ("run", "warmup_days"),
    }
)


def load_config(path: str) -> dict:
    """Load and validate the YAML config; fail fast with clear messages.

    Raises:
        FileNotFoundError: If the config file does not exist.
        ValueError: If the file is not a mapping or a required field is
            missing or non-positive where it must be positive.
    """
    config_path = Path(path)
    if not config_path.is_file():
        raise FileNotFoundError(f"config file not found: {path}")

    with config_path.open("r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle)

    if not isinstance(config, dict):
        raise ValueError(f"config must be a mapping, got {type(config).__name__}")

    _validate_config(config)
    return config


def _validate_config(config: dict) -> None:
    """Check every required field is present and positive. Raises ValueError."""
    for section, key in _REQUIRED_FIELDS:
        if section not in config or not isinstance(config[section], dict):
            raise ValueError(f"config missing required section: '{section}'")
        if key not in config[section]:
            raise ValueError(f"config missing required field: '{section}.{key}'")
        value = config[section][key]
        # bool is an int subclass; reject it explicitly for count-style fields.
        if (section, key) in _INTEGER_FIELDS:
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(
                    f"config field '{section}.{key}' must be a positive integer, "
                    f"got {value!r}"
                )
            continue
        if (section, key) in _PROBABILITY_FIELDS:
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not 0 <= value <= 1
            ):
                raise ValueError(
                    f"config field '{section}.{key}' must be a number in [0, 1], "
                    f"got {value!r}"
                )
            continue
        # Non-negative check must precede the positive-number branch so that a
        # legal 0 (e.g. rate_per_day: 0 disabling walk-ins) is accepted.
        if (section, key) in _NON_NEGATIVE_FIELDS:
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or value < 0
            ):
                raise ValueError(
                    f"config field '{section}.{key}' must be a number >= 0, "
                    f"got {value!r}"
                )
            continue
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            raise ValueError(
                f"config field '{section}.{key}' must be a positive number, "
                f"got {value!r}"
            )


def load_ward_config(path: str) -> dict:
    """Load and validate the steady-state ward YAML config; fail fast.

    Raises:
        FileNotFoundError: If the config file does not exist.
        ValueError: If the file is not a mapping, a required field is missing or
            has the wrong type/sign, or ``warmup_days >= horizon_days``.
    """
    config_path = Path(path)
    if not config_path.is_file():
        raise FileNotFoundError(f"config file not found: {path}")

    with config_path.open("r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle)

    if not isinstance(config, dict):
        raise ValueError(f"config must be a mapping, got {type(config).__name__}")

    _validate_ward_config(config)
    return config


def _validate_ward_field(section: str, key: str, value: object) -> None:
    """Validate one ward field against its numeric field-set. Raises ValueError."""
    # bool is an int subclass; reject it explicitly everywhere.
    if (section, key) in _WARD_POSITIVE_INT:
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(
                f"config field '{section}.{key}' must be a positive integer, "
                f"got {value!r}"
            )
    elif (section, key) in _WARD_NON_NEGATIVE_INT:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(
                f"config field '{section}.{key}' must be a non-negative integer, "
                f"got {value!r}"
            )
    elif (section, key) in _WARD_NON_NEGATIVE_NUMBER:
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or value < 0
        ):
            raise ValueError(
                f"config field '{section}.{key}' must be a number >= 0, "
                f"got {value!r}"
            )
    elif (section, key) in _WARD_POSITIVE_NUMBER:
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or value <= 0
        ):
            raise ValueError(
                f"config field '{section}.{key}' must be a positive number, "
                f"got {value!r}"
            )


def _validate_ward_config(config: dict) -> None:
    """Check every required ward field + the warm-up/horizon cross-field check.

    Nested LOS parameters are validated here; ``sample_lognormal``'s own
    ``ValueError`` remains the last line of defence. Raises ``ValueError``.
    """
    for section, key in _WARD_REQUIRED_FIELDS:
        if section not in config or not isinstance(config[section], dict):
            raise ValueError(f"config missing required section: '{section}'")
        if key not in config[section]:
            raise ValueError(f"config missing required field: '{section}.{key}'")
        _validate_ward_field(section, key, config[section][key])

    # Cross-field: statistics are taken over [warmup, horizon], so the window must
    # be non-empty.
    warmup = config["run"]["warmup_days"]
    horizon = config["run"]["horizon_days"]
    if not warmup < horizon:
        raise ValueError(
            f"config requires run.warmup_days < run.horizon_days, "
            f"got warmup_days={warmup}, horizon_days={horizon}"
        )


def _fmt(value: float, suffix: str = "") -> str:
    """Render a KPI number, showing ``n/a`` for a NaN (empty-day) value."""
    if math.isnan(value):
        return "n/a"
    return f"{value:.1f}{suffix}"


def _print_kpis(kpis: KPIs) -> None:
    """Print the plain-text single-day KPI block (`PLAN.md §7`)."""
    print("=== KPIs (single day, rep 0) ===")
    print(
        f"Psychiatrist wait   mean {_fmt(kpis.mean_wait_psychiatrist, ' min')}"
        f"   p90 {_fmt(kpis.p90_wait_psychiatrist, ' min')}"
    )
    print(f"Time in clinic      mean {_fmt(kpis.mean_time_in_clinic, ' min')}")
    print(
        f"Utilisation         psychiatrist {kpis.util_psychiatrist:.2f}"
        f"   registration {kpis.util_registration:.2f}"
        f"   triage {kpis.util_triage:.2f}"
        f"   pharmacy {kpis.util_pharmacy:.2f}"
    )
    print(
        f"Throughput          seen {kpis.num_seen} / scheduled {kpis.num_scheduled}"
        f"   no-shows {kpis.num_no_shows}   walk-ins {kpis.num_walk_ins}"
        f"   after-close {kpis.num_arrived_after_close}"
    )
    if math.isnan(kpis.service_level_within_30min):
        service = "n/a"
    else:
        service = f"{kpis.service_level_within_30min * 100:.1f}%"
    print(f"Service level       {service} seen within 30 min")


def _fmt_ci(
    metric: MetricCI, *, scale: float = 1.0, decimals: int = 1, suffix: str = ""
) -> str:
    """Render a ``MetricCI`` as ``mean ± half_width (95% CI [low, high], n=…)``.

    A NaN mean (all reps degenerate) shows ``n/a``; a NaN half-width (single valid
    rep — CI undefined) shows the mean with ``CI n/a``.
    """
    if math.isnan(metric.mean):
        return f"n/a (n={metric.n})"
    mean = metric.mean * scale
    if math.isnan(metric.half_width):
        return f"{mean:.{decimals}f}{suffix} (CI n/a, n={metric.n})"
    half_width = metric.half_width * scale
    low = metric.low * scale
    high = metric.high * scale
    return (
        f"{mean:.{decimals}f} ± {half_width:.{decimals}f}{suffix} "
        f"(95% CI [{low:.{decimals}f}, {high:.{decimals}f}], n={metric.n})"
    )


def _print_aggregated_kpis(agg: AggregatedKPIs) -> None:
    """Print the KPI block aggregated over replications (means + 95% CIs, M5)."""
    print(f"=== KPIs (mean over {agg.num_replications} replications, 95% CI) ===")
    print(f"Psychiatrist wait mean  {_fmt_ci(agg.mean_wait_psychiatrist, suffix=' min')}")
    print(f"Psychiatrist wait p90   {_fmt_ci(agg.p90_wait_psychiatrist, suffix=' min')}")
    print(f"Time in clinic mean     {_fmt_ci(agg.mean_time_in_clinic, suffix=' min')}")
    print(f"Util psychiatrist       {_fmt_ci(agg.util_psychiatrist, decimals=2)}")
    print(f"Util registration       {_fmt_ci(agg.util_registration, decimals=2)}")
    print(f"Util triage             {_fmt_ci(agg.util_triage, decimals=2)}")
    print(f"Util pharmacy           {_fmt_ci(agg.util_pharmacy, decimals=2)}")
    print(
        "Service level within 30m "
        f"{_fmt_ci(agg.service_level_within_30min, scale=100.0, suffix='%')}"
    )
    print(f"Seen / day              {_fmt_ci(agg.num_seen)}")
    print(f"Scheduled / day         {_fmt_ci(agg.num_scheduled)}")
    print(f"No-shows / day          {_fmt_ci(agg.num_no_shows)}")
    print(f"Walk-ins / day          {_fmt_ci(agg.num_walk_ins)}")
    print(f"Arrived after close/day {_fmt_ci(agg.num_arrived_after_close)}")


def _run_replications(config: dict, reps: int) -> list[dict]:
    """Run ``reps`` independent replications with spawned per-rep seeds."""
    seed = config["run"]["seed"]
    children = np.random.SeedSequence(seed).spawn(reps)
    results = []
    for child in children:
        rng = np.random.default_rng(child)
        results.append(run_replication(config, rng))
    return results


def _run_scenarios(args: argparse.Namespace) -> int:
    """Config-driven scenario sweep: run all `PLAN.md §8` scenarios + write report.

    Loads the five default scenarios (each a full baseline-schema YAML) via
    ``load_config``, runs ``reps`` replications of each under one shared seed
    (common random numbers), writes ``report.md`` + ``reports/`` artifacts, and
    prints one headline line per scenario. Returns a process exit code.
    """
    try:
        scenarios = load_scenarios(DEFAULT_SCENARIO_SPECS, loader=load_config)
    except (FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    baseline_run = scenarios[0].config["run"]
    seed = args.seed if args.seed is not None else baseline_run["seed"]
    reps = args.reps if args.reps is not None else baseline_run["num_replications"]
    if reps <= 0:
        print(f"error: reps must be > 0, got {reps}", file=sys.stderr)
        return 1

    comparison = run_scenarios(scenarios, reps, seed)

    # Import the plotting/report layer lazily so the single-config path never
    # pulls in matplotlib.
    from clinic_des.report import write_report  # noqa: E402

    write_report(comparison, out_dir=args.report_dir)

    print(f"=== Scenario comparison ({reps} reps, seed {seed}) ===")
    for result in comparison.scenarios:
        print(
            f"{result.name}: psychiatrist wait "
            f"{_fmt_ci(result.aggregated.mean_wait_psychiatrist, suffix=' min')}"
        )
    return 0


def _run_single_config(args: argparse.Namespace) -> int:
    """Single-config path (M1–M5): run replications for one config and print KPIs."""
    try:
        config = load_config(args.config)
    except (FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    reps = args.reps if args.reps is not None else config["run"]["num_replications"]
    if reps <= 0:
        print(f"error: reps must be > 0, got {reps}", file=sys.stderr)
        return 1

    results = _run_replications(config, reps)
    for index, result in enumerate(results):
        print(
            f"rep {index}: mean_wait={result['mean_wait']:.2f} min "
            f"(seen={result['seen']}/scheduled={result['scheduled']}, "
            f"no_shows={result['no_shows']}, walk_ins={result['walk_ins']}, "
            f"after_close={result['arrived_after_close']})"
        )

    if reps == 1:
        # Single-day KPI block for the sole replication (rep 0).
        _print_kpis(compute_kpis(results[0], config))
    else:
        # Aggregate the per-rep KPIs into means + 95% CIs (M5).
        kpis_list = [compute_kpis(result, config) for result in results]
        _print_aggregated_kpis(aggregate_kpis(kpis_list))

    baseline = results[0]
    if baseline["num_seen"] <= 0 or not math.isfinite(baseline["mean_wait"]):
        print("error: no patients seen or non-finite mean wait", file=sys.stderr)
        return 1

    return 0


def _fmt_ward_pct(value: float) -> str:
    """Render a ward rate (fraction) as a percentage, ``n/a`` for NaN."""
    if math.isnan(value):
        return "n/a"
    return f"{value * 100:.1f}%"


def _fmt_ward_delay(days: float) -> str:
    """Render an admission delay in both days and hours, ``n/a`` for NaN."""
    if math.isnan(days):
        return "n/a"
    return f"{days:.3f} d ({days * HOURS_PER_DAY:.1f} h)"


def _print_ward_headline(
    occupancy: float, turn_away: float, mean_delay_days: float
) -> None:
    """Print the one-line ward headline (occupancy · turn-away · mean delay)."""
    print(
        f"HEADLINE: occupancy {occupancy:.2f}"
        f" · turn-away {_fmt_ward_pct(turn_away)}"
        f" · mean delay {_fmt_ward_delay(mean_delay_days)}"
    )


def _print_ward_kpis(kpis: WardKPIs) -> None:
    """Print the single-replication steady-state ward KPI block (M8)."""
    print("=== Ward KPIs (single replication, steady-state) ===")
    print(f"Occupancy           {kpis.occupancy_rate:.3f}")
    print(f"Turn-away rate      {_fmt_ward_pct(kpis.turn_away_rate)}")
    print(
        f"Admission delay     mean {_fmt_ward_delay(kpis.mean_admission_delay_days)}"
        f"   p90 {_fmt_ward_delay(kpis.p90_admission_delay_days)}"
    )
    print(
        f"Throughput          {kpis.throughput_admitted_per_day:.2f} admitted/day"
    )
    print(
        f"Arrivals            {kpis.num_arrivals} "
        f"(admitted {kpis.num_admitted}, turned away {kpis.num_turned_away}, "
        f"censored {kpis.num_censored})"
    )
    print(
        f"Observation window  {kpis.observation_days:.1f} days over "
        f"{kpis.num_beds} beds"
    )
    _print_ward_headline(
        kpis.occupancy_rate, kpis.turn_away_rate, kpis.mean_admission_delay_days
    )


def _print_aggregated_ward_kpis(agg: AggregatedWardKPIs) -> None:
    """Print the ward KPI block aggregated over replications (means + 95% CIs)."""
    print(
        f"=== Ward KPIs (mean over {agg.num_replications} replications, 95% CI) ==="
    )
    print(f"Occupancy            {_fmt_ci(agg.occupancy_rate, decimals=3)}")
    print(
        f"Turn-away rate       "
        f"{_fmt_ci(agg.turn_away_rate, scale=100.0, suffix='%')}"
    )
    print(
        f"Admission delay mean "
        f"{_fmt_ci(agg.mean_admission_delay_days, decimals=3, suffix=' d')}"
    )
    print(
        f"Admission delay p90  "
        f"{_fmt_ci(agg.p90_admission_delay_days, decimals=3, suffix=' d')}"
    )
    print(
        f"Throughput           "
        f"{_fmt_ci(agg.throughput_admitted_per_day, decimals=2, suffix=' /day')}"
    )
    print(f"Arrivals / rep       {_fmt_ci(agg.num_arrivals)}")
    print(f"Admitted / rep       {_fmt_ci(agg.num_admitted)}")
    print(f"Turned away / rep    {_fmt_ci(agg.num_turned_away)}")
    _print_ward_headline(
        agg.occupancy_rate.mean,
        agg.turn_away_rate.mean,
        agg.mean_admission_delay_days.mean,
    )


def _run_ward(args: argparse.Namespace) -> int:
    """Steady-state inpatient-ward path (M8 — extension A).

    Loads/validates the ward config, spawns one per-rep seed via
    ``SeedSequence(seed).spawn(reps)`` (same reproducibility seam as the clinic),
    runs each replication and computes its ``WardKPIs``. One replication prints the
    single-run block; multiple print the aggregated means + 95% CIs. Returns a
    process exit code.
    """
    try:
        config = load_ward_config(args.ward)
    except (FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    reps = args.reps if args.reps is not None else config["run"]["num_replications"]
    if reps <= 0:
        print(f"error: reps must be > 0, got {reps}", file=sys.stderr)
        return 1

    seed = config["run"]["seed"]
    children = np.random.SeedSequence(seed).spawn(reps)
    kpis_list: list[WardKPIs] = []
    for child in children:
        rng = np.random.default_rng(child)
        kpis_list.append(compute_ward_kpis(run_ward_replication(config, rng)))

    if reps == 1:
        _print_ward_kpis(kpis_list[0])
    else:
        _print_aggregated_ward_kpis(aggregate_ward_kpis(kpis_list))
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns a process exit code (0 on success).

    Requires exactly one mode: ``--config <path>`` for the single-config runner
    (M1–M5), ``--scenarios`` for the config-driven `PLAN.md §8` sweep + report
    (M6), or ``--ward <path>`` for the standalone steady-state inpatient ward
    (M8 — extension A). Supplying none or more than one is an argparse usage error
    (exit code 2).
    """
    parser = argparse.ArgumentParser(description="clinic-des runner")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--config", help="path to a single YAML config to run")
    mode.add_argument(
        "--scenarios",
        action="store_true",
        help="run the PLAN.md §8 scenario sweep and write report.md + reports/",
    )
    mode.add_argument(
        "--ward",
        help="path to a steady-state inpatient-ward YAML config (extension A)",
    )
    parser.add_argument(
        "--reps",
        type=int,
        default=None,
        help="number of replications (overrides run.num_replications)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="top-level seed for the scenario sweep (overrides baseline run.seed)",
    )
    parser.add_argument(
        "--report-dir",
        default="reports",
        help="output directory for scenario CSV + figures (default: reports)",
    )
    args = parser.parse_args(argv)

    if args.scenarios:
        return _run_scenarios(args)
    if args.ward is not None:
        return _run_ward(args)
    return _run_single_config(args)


if __name__ == "__main__":
    raise SystemExit(main())
