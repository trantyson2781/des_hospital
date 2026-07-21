"""Artifact generation for the clinic DES scenario sweep (M6, `PLAN.md §7`).

Turns a ``ComparisonResult`` (from ``scenarios.run_scenarios``) into the `§7`
deliverables: a CSV + markdown summary table with 95% confidence intervals, four
matplotlib figures (baseline wait histogram, baseline queue-length-over-day,
baseline utilisation bar, and the headline scenario-comparison chart), and an
auto-generated ``report.md`` stitching them together.

The module separates **pure** derivation/table helpers (``summary_rows``,
``write_summary_csv``, ``make_time_grid``, ``sample_in_system``,
``sample_psychiatrist_queue``, ``build_report_markdown``) — testable fast with no
PNGs — from the matplotlib ``plot_*`` renderers and the single disk-touching
``write_report`` orchestrator.

Queue length is a **sampled visual approximation**, not a KPI: it is derived
post-hoc from the ``Patient`` timestamps already in each run dict on a fixed
5-minute grid using half-open ``[start, end)`` intervals. The psychiatrist-queue
pre-consult anchor (``triage_end`` else ``reg_end``) mirrors
``clinic._psychiatrist_waits`` so the picture is consistent with reported waits.

Matplotlib is forced onto the headless ``Agg`` backend **before** ``pyplot`` is
imported so figure rendering never opens a display or hangs in CI, and every
``plot_*`` closes its figure to avoid handle leaks.
"""

from __future__ import annotations

import csv
import math
import os
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless backend — MUST precede the pyplot import below.
import matplotlib.pyplot as plt  # noqa: E402  (Agg must be set first)

from clinic_des.entities import Patient  # noqa: E402
from clinic_des.metrics import AGGREGATED_FIELDS, MetricCI  # noqa: E402
from clinic_des.scenarios import ComparisonResult, ScenarioResult  # noqa: E402

# Time step (minutes) of the queue-length sampling grid. Named so the 5-minute
# resolution of the derived time series is not a magic number.
QUEUE_GRID_STEP_MINUTES = 5.0

# Number of bins for the pooled psychiatrist-wait histogram.
WAIT_HISTOGRAM_BINS = 30

# Figure file names (written under ``<out_dir>/figures``) keyed by figure role.
FIGURE_FILENAMES = {
    "scenario_comparison": "scenario_comparison.png",
    "wait_histogram": "wait_histogram.png",
    "queue_length": "queue_length.png",
    "utilisation_bar": "utilisation_bar.png",
}

# The four utilisation KPIs shown in the baseline utilisation bar, with labels.
_UTILISATION_FIELDS = (
    ("util_psychiatrist", "Psychiatrist"),
    ("util_registration", "Registration"),
    ("util_triage", "Triage"),
    ("util_pharmacy", "Pharmacy"),
)


# --------------------------------------------------------------------------- #
# Pure table helpers (no matplotlib).
# --------------------------------------------------------------------------- #


def _blank_if_nan(value: float) -> float | str:
    """Return ``''`` for NaN (so the CSV parses), else the value unchanged."""
    return "" if math.isnan(float(value)) else value


def _summary_fieldnames() -> list[str]:
    """CSV header: ``scenario`` + a mean/low/high triple per aggregated field."""
    names = ["scenario"]
    for field in AGGREGATED_FIELDS:
        names.extend((f"{field}_mean", f"{field}_low", f"{field}_high"))
    return names


def summary_rows(comparison: ComparisonResult) -> list[dict]:
    """One dict per scenario: ``scenario`` + ``{field}_mean/_low/_high`` triples.

    NaN entries (e.g. an undefined CI at a single valid rep) are rendered as
    empty strings so the CSV stays machine-parseable.
    """
    rows: list[dict] = []
    for result in comparison.scenarios:
        row: dict = {"scenario": result.name}
        for field in AGGREGATED_FIELDS:
            metric: MetricCI = getattr(result.aggregated, field)
            row[f"{field}_mean"] = _blank_if_nan(metric.mean)
            row[f"{field}_low"] = _blank_if_nan(metric.low)
            row[f"{field}_high"] = _blank_if_nan(metric.high)
        rows.append(row)
    return rows


def write_summary_csv(comparison: ComparisonResult, path: str | Path) -> None:
    """Write the per-scenario KPI summary (header + one row per scenario)."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=_summary_fieldnames())
        writer.writeheader()
        writer.writerows(summary_rows(comparison))


# --------------------------------------------------------------------------- #
# Pure queue-length derivation helpers (no matplotlib).
# --------------------------------------------------------------------------- #


def make_time_grid(
    horizon: float, step: float = QUEUE_GRID_STEP_MINUTES
) -> list[float]:
    """Sampling instants ``0, step, 2·step, …`` strictly below ``horizon``.

    Raises ``ValueError`` for a non-positive ``step`` (an infinite grid).
    """
    if step <= 0:
        raise ValueError(f"step must be positive, got {step!r}")
    grid: list[float] = []
    instant = 0.0
    while instant < horizon:
        grid.append(instant)
        instant += step
    return grid


def sample_in_system(records: list[Patient], grid: list[float]) -> list[int]:
    """Number of patients on-site at each grid instant: ``arrival ≤ t < depart``.

    Records with no ``depart_time`` (should not occur in a terminating run) are
    excluded, since their presence interval has no upper bound.
    """
    return [
        sum(
            1
            for record in records
            if record.depart_time is not None
            and record.arrival_time <= instant < record.depart_time
        )
        for instant in grid
    ]


def sample_psychiatrist_queue(
    records: list[Patient], grid: list[float]
) -> list[int]:
    """Number waiting for the psychiatrist at each instant: ``pre ≤ t < consult``.

    ``pre`` is ``triage_end`` when the patient was triaged, else ``reg_end`` (the
    same anchor ``clinic._psychiatrist_waits`` uses). Records that never reached
    the consult (``consult_start is None``) are skipped.
    """
    counts: list[int] = []
    for instant in grid:
        waiting = 0
        for record in records:
            if record.consult_start is None:
                continue
            pre_consult_end = (
                record.triage_end
                if record.triage_end is not None
                else record.reg_end
            )
            if pre_consult_end is not None and (
                pre_consult_end <= instant < record.consult_start
            ):
                waiting += 1
        counts.append(waiting)
    return counts


# --------------------------------------------------------------------------- #
# Pure markdown helpers (no matplotlib).
# --------------------------------------------------------------------------- #


def _fmt_metric(
    metric: MetricCI, *, scale: float = 1.0, decimals: int = 1, suffix: str = ""
) -> str:
    """Render a ``MetricCI`` as ``mean ± half_width`` (or ``n/a`` / ``mean``)."""
    if math.isnan(metric.mean):
        return "n/a"
    mean = metric.mean * scale
    if math.isnan(metric.half_width):
        return f"{mean:.{decimals}f}{suffix}"
    return f"{mean:.{decimals}f} ± {metric.half_width * scale:.{decimals}f}{suffix}"


def _comparison_table(comparison: ComparisonResult) -> str:
    """Markdown table: one row per scenario with the headline KPIs (± 95% CI)."""
    header = (
        "| Scenario | Mean psych wait (min) | p90 wait (min) "
        "| Time in clinic (min) | Psychiatrist util | Service ≤30min | Seen/day |"
    )
    divider = "|" + "|".join(["---"] * 7) + "|"
    lines = [header, divider]
    for result in comparison.scenarios:
        agg = result.aggregated
        lines.append(
            f"| {result.name} "
            f"| {_fmt_metric(agg.mean_wait_psychiatrist)} "
            f"| {_fmt_metric(agg.p90_wait_psychiatrist)} "
            f"| {_fmt_metric(agg.mean_time_in_clinic)} "
            f"| {_fmt_metric(agg.util_psychiatrist, decimals=2)} "
            f"| {_fmt_metric(agg.service_level_within_30min, scale=100.0, suffix='%')} "
            f"| {_fmt_metric(agg.num_seen, decimals=1)} |"
        )
    return "\n".join(lines)


def build_report_markdown(
    comparison: ComparisonResult, figures: dict[str, str]
) -> str:
    """Assemble ``report.md`` from the comparison and the figure link map.

    ``figures`` maps each key in ``FIGURE_FILENAMES`` (plus ``"summary_csv"``) to
    a relative link used in the rendered document.
    """
    baseline = comparison.scenarios[0].name
    sections = [
        "# Clinic DES — Scenario Comparison Report",
        "",
        "> **Synthetic data.** Every parameter is plausible-but-synthetic "
        "(`PLAN.md §9`), not real IMH data. The value is the model structure, "
        "experiment design, and statistical rigour — not the specific numbers.",
        "",
        f"- **Replications per scenario:** {comparison.reps}",
        f"- **Top-level seed (shared across scenarios, common random numbers):** "
        f"{comparison.seed}",
        f"- **Generated:** {date.today().isoformat()}",
        "",
        "## Scenario comparison",
        "",
        _comparison_table(comparison),
        "",
        f"[Full KPI summary with confidence intervals]({figures['summary_csv']})",
        "",
        "## Headline: mean psychiatrist wait by scenario",
        "",
        f"![Mean psychiatrist wait by scenario, 95% CI]"
        f"({figures['scenario_comparison']})",
        "",
        "The headline metric is the mean psychiatrist wait with a 95% confidence "
        "interval. Where confidence intervals overlap, the difference between "
        "scenarios is **not** statistically distinguishable at these replications. "
        "Under the deliberately over-capacity baseline (offered load ρ≈1.4, "
        "`PLAN.md §3`), adding a psychiatrist relieves the bottleneck most, while "
        "cutting no-shows or overbooking raises throughput and can *raise* waits, "
        "and staggering arrivals smooths the peak queue more than it moves the mean.",
        "",
        f"## Baseline diagnostics ({baseline})",
        "",
        "### Psychiatrist wait distribution",
        "",
        f"![Baseline psychiatrist wait histogram]({figures['wait_histogram']})",
        "",
        "### Queue length over the day",
        "",
        f"![Baseline in-system and psychiatrist-queue length over the day]"
        f"({figures['queue_length']})",
        "",
        "### Resource utilisation",
        "",
        f"![Baseline resource utilisation with 95% CI]({figures['utilisation_bar']})",
        "",
        "## Notes",
        "",
        "- The baseline is intentionally over-capacity (ρ≈1.4); the long waits are "
        "the operational tension the scenarios explore, not a modelling defect.",
        "- Queue-length curves are a sampled 5-minute visual approximation of the "
        "timestamp record, not a reported KPI.",
        "- Reproduce this report with: "
        f"`python main.py --scenarios --reps {comparison.reps} "
        f"--seed {comparison.seed}`",
        "",
    ]
    return "\n".join(sections)


# --------------------------------------------------------------------------- #
# Matplotlib renderers (each closes its figure).
# --------------------------------------------------------------------------- #


def plot_wait_histogram(scenario: ScenarioResult, path: str | Path) -> None:
    """Histogram of psychiatrist waits pooled across the scenario's reps."""
    waits = [wait for result in scenario.rep_results for wait in result["waits"]]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.hist(waits, bins=WAIT_HISTOGRAM_BINS, color="#4c72b0", edgecolor="white")
    ax.set_title(f"Psychiatrist wait distribution — {scenario.name}")
    ax.set_xlabel("Wait for psychiatrist (minutes)")
    ax.set_ylabel("Patients (pooled over replications)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def plot_queue_length(
    scenario: ScenarioResult, horizon: float, path: str | Path
) -> None:
    """Step plot of in-system and psychiatrist-queue length over one day.

    Derived from the first replication's per-patient timestamps on the shared
    5-minute grid.
    """
    records = scenario.rep_results[0]["patients"]
    grid = make_time_grid(horizon)
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.step(grid, sample_in_system(records, grid), where="post", label="In system")
    ax.step(
        grid,
        sample_psychiatrist_queue(records, grid),
        where="post",
        label="Waiting for psychiatrist",
    )
    ax.set_title(f"Queue length over the day — {scenario.name}")
    ax.set_xlabel("Minutes since doors open (08:30)")
    ax.set_ylabel("Patients")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _ci_error(metric: MetricCI) -> float:
    """Error-bar half-width for ``metric`` (0.0 when the CI is undefined)."""
    return 0.0 if math.isnan(metric.half_width) else metric.half_width


def plot_utilisation_bar(scenario: ScenarioResult, path: str | Path) -> None:
    """Bar chart of the four resource utilisation means with 95% CI error bars."""
    agg = scenario.aggregated
    labels = [label for _, label in _UTILISATION_FIELDS]
    metrics = [getattr(agg, field) for field, _ in _UTILISATION_FIELDS]
    means = [metric.mean for metric in metrics]
    errors = [_ci_error(metric) for metric in metrics]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(
        labels,
        means,
        yerr=errors,
        capsize=5,
        color=["#c44e52", "#4c72b0", "#55a868", "#8172b3"],
    )
    ax.set_ylim(0.0, 1.0)
    ax.set_title(f"Resource utilisation — {scenario.name}")
    ax.set_ylabel("Utilisation (busy fraction, 95% CI)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def plot_scenario_comparison(
    comparison: ComparisonResult, path: str | Path
) -> None:
    """Headline chart: mean psychiatrist wait per scenario with 95% CI error bars."""
    names = [result.name for result in comparison.scenarios]
    metrics = [
        result.aggregated.mean_wait_psychiatrist
        for result in comparison.scenarios
    ]
    means = [metric.mean for metric in metrics]
    errors = [_ci_error(metric) for metric in metrics]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar(names, means, yerr=errors, capsize=5, color="#4c72b0")
    ax.set_title("Mean psychiatrist wait by scenario (95% CI)")
    ax.set_ylabel("Mean psychiatrist wait (minutes)")
    ax.set_xlabel("Scenario")
    fig.autofmt_xdate(rotation=20)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# --------------------------------------------------------------------------- #
# Disk orchestration (the only function that writes files + renders plots).
# --------------------------------------------------------------------------- #


def _relative_link(target: Path, start: Path) -> str:
    """POSIX-style relative link from ``start`` to ``target`` for markdown."""
    return os.path.relpath(target, start=start).replace(os.sep, "/")


def write_report(
    comparison: ComparisonResult,
    out_dir: str | Path = "reports",
    report_path: str | Path = "report.md",
) -> None:
    """Render all artifacts: 4 PNGs + ``summary.csv`` under ``out_dir``, ``report.md``.

    Diagnostics (wait histogram, queue length, utilisation bar) use the baseline
    scenario; the comparison chart spans all scenarios. Markdown image/CSV links
    are relative to ``report.md``'s directory.
    """
    out = Path(out_dir)
    figures_dir = out / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)

    baseline = comparison.scenarios[0]
    horizon = float(baseline.config["run"]["horizon_minutes"])

    fig_paths = {
        key: figures_dir / name for key, name in FIGURE_FILENAMES.items()
    }
    plot_scenario_comparison(comparison, fig_paths["scenario_comparison"])
    plot_wait_histogram(baseline, fig_paths["wait_histogram"])
    plot_queue_length(baseline, horizon, fig_paths["queue_length"])
    plot_utilisation_bar(baseline, fig_paths["utilisation_bar"])

    csv_path = out / "summary.csv"
    write_summary_csv(comparison, csv_path)

    report_dir = Path(report_path).resolve().parent
    links = {
        key: _relative_link(path, report_dir) for key, path in fig_paths.items()
    }
    links["summary_csv"] = _relative_link(csv_path, report_dir)

    markdown = build_report_markdown(comparison, links)
    Path(report_path).write_text(markdown, encoding="utf-8")
