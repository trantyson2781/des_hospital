"""Tests for the M6 report/artifact layer (``report.py``).

Splits into fast pure-helper tests (summary rows/CSV shape, time grid, the two
queue-derivation samplers on hand-built records, markdown assembly) and headless
matplotlib smoke tests. Every plot writes to ``tmp_path`` and is asserted only on
existence + non-empty size — never on pixel content (PNGs are not byte-stable
across matplotlib versions). ``report.py`` forces the ``Agg`` backend on import,
so nothing opens a window.
"""

from __future__ import annotations

import csv
import math

import pytest

from clinic_des.entities import Patient
from clinic_des.metrics import AGGREGATED_FIELDS, AggregatedKPIs, MetricCI
from clinic_des.report import (
    FIGURE_FILENAMES,
    build_report_markdown,
    make_time_grid,
    plot_queue_length,
    plot_scenario_comparison,
    plot_utilisation_bar,
    plot_wait_histogram,
    sample_in_system,
    sample_psychiatrist_queue,
    summary_rows,
    write_report,
    write_summary_csv,
)
from clinic_des.scenarios import ComparisonResult, ScenarioResult


# --------------------------------------------------------------------------- #
# Helpers for building a synthetic AggregatedKPIs (no simulation needed).
# --------------------------------------------------------------------------- #


def _metric(mean: float = 1.0, half_width: float = 0.1, n: int = 2) -> MetricCI:
    return MetricCI(mean, half_width, mean - half_width, mean + half_width, n)


def _make_aggregated(**overrides) -> AggregatedKPIs:
    fields = {field: _metric() for field in AGGREGATED_FIELDS}
    fields.update(overrides)
    return AggregatedKPIs(num_replications=2, **fields)


# --------------------------------------------------------------------------- #
# Pure table helpers.
# --------------------------------------------------------------------------- #


def test_summary_rows_has_one_dict_per_scenario_with_triples(scenario_comparison):
    # Arrange
    expected_cols = {"scenario"}
    for field in AGGREGATED_FIELDS:
        expected_cols.update({f"{field}_mean", f"{field}_low", f"{field}_high"})

    # Act
    rows = summary_rows(scenario_comparison)

    # Assert
    assert len(rows) == 5
    for row in rows:
        assert set(row.keys()) == expected_cols
        assert row["scenario"]


def test_summary_rows_render_nan_as_empty_string():
    # Arrange — one degenerate metric (undefined CI) among otherwise real ones.
    degenerate = _make_aggregated(
        mean_wait_psychiatrist=MetricCI(math.nan, math.nan, math.nan, math.nan, 0)
    )
    scenario = ScenarioResult(
        name="deg", config={}, aggregated=degenerate, rep_results=()
    )
    comparison = ComparisonResult(scenarios=(scenario,), reps=2, seed=1)

    # Act
    rows = summary_rows(comparison)

    # Assert — NaN triple blanked so the CSV stays parseable; real fields kept.
    assert rows[0]["mean_wait_psychiatrist_mean"] == ""
    assert rows[0]["mean_wait_psychiatrist_low"] == ""
    assert rows[0]["mean_wait_psychiatrist_high"] == ""
    assert rows[0]["num_seen_mean"] == 1.0


def test_write_summary_csv_has_header_and_five_rows(scenario_comparison, tmp_path):
    # Arrange
    path = tmp_path / "summary.csv"

    # Act
    write_summary_csv(scenario_comparison, path)

    # Assert
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        assert reader.fieldnames[0] == "scenario"
        assert len(reader.fieldnames) == 1 + 3 * len(AGGREGATED_FIELDS)
    assert len(rows) == 5
    assert [row["scenario"] for row in rows] == [
        s.name for s in scenario_comparison.scenarios
    ]


# --------------------------------------------------------------------------- #
# Pure queue-derivation helpers.
# --------------------------------------------------------------------------- #


def test_make_time_grid_spacing_and_length():
    assert make_time_grid(20.0, 5.0) == [0.0, 5.0, 10.0, 15.0]


def test_make_time_grid_uses_default_step():
    # Default step is QUEUE_GRID_STEP_MINUTES == 5.0.
    assert make_time_grid(10.0) == [0.0, 5.0]


def test_make_time_grid_rejects_non_positive_step():
    with pytest.raises(ValueError):
        make_time_grid(20.0, 0.0)


def test_sample_in_system_counts_present_patients():
    # Arrange
    grid = [0.0, 5.0, 10.0, 15.0, 20.0]
    records = [
        Patient(id=1, arrival_time=0.0, depart_time=12.0),  # on-site [0, 12)
        Patient(id=2, arrival_time=6.0, depart_time=20.0),  # on-site [6, 20)
        Patient(id=3, arrival_time=8.0, depart_time=None),  # never departs -> excluded
    ]

    # Act / Assert — arrival <= t < depart, half-open.
    assert sample_in_system(records, grid) == [1, 1, 2, 1, 0]


def test_sample_psychiatrist_queue_counts_waiting():
    # Arrange
    grid = [0.0, 5.0, 10.0, 15.0, 20.0]
    records = [
        # Triaged: pre-consult anchor = triage_end = 5, consult starts at 15.
        Patient(
            id=1,
            arrival_time=0.0,
            reg_end=2.0,
            triage_end=5.0,
            consult_start=15.0,
        ),
        # Triage-skipper: triage_end None -> anchor falls back to reg_end = 8.
        Patient(
            id=2,
            arrival_time=0.0,
            reg_end=8.0,
            triage_end=None,
            consult_start=20.0,
        ),
        # Never seen: consult_start None -> excluded entirely.
        Patient(
            id=3,
            arrival_time=0.0,
            reg_end=1.0,
            triage_end=2.0,
            consult_start=None,
        ),
    ]

    # Act / Assert — pre_consult_end <= t < consult_start.
    assert sample_psychiatrist_queue(records, grid) == [0, 1, 2, 1, 0]


# --------------------------------------------------------------------------- #
# Pure markdown assembly.
# --------------------------------------------------------------------------- #


def test_build_report_markdown_contains_names_and_links(scenario_comparison):
    # Arrange
    figures = {key: f"figures/{name}" for key, name in FIGURE_FILENAMES.items()}
    figures["summary_csv"] = "reports/summary.csv"

    # Act
    markdown = build_report_markdown(scenario_comparison, figures)

    # Assert — every scenario named and every figure/CSV link embedded.
    for scenario in scenario_comparison.scenarios:
        assert scenario.name in markdown
    for link in figures.values():
        assert link in markdown


def test_build_report_markdown_renders_degenerate_metrics():
    # Arrange — one metric with a NaN mean (n/a) and one with a NaN CI
    # half-width (mean only), exercising both degenerate table branches.
    aggregated = _make_aggregated(
        mean_wait_psychiatrist=MetricCI(math.nan, math.nan, math.nan, math.nan, 0),
        p90_wait_psychiatrist=MetricCI(5.0, math.nan, 5.0, 5.0, 1),
    )
    scenario = ScenarioResult(
        name="degenerate", config={}, aggregated=aggregated, rep_results=()
    )
    comparison = ComparisonResult(scenarios=(scenario,), reps=1, seed=1)
    figures = {key: name for key, name in FIGURE_FILENAMES.items()}
    figures["summary_csv"] = "summary.csv"

    # Act
    markdown = build_report_markdown(comparison, figures)

    # Assert — NaN mean rendered "n/a"; NaN half-width shows the bare mean.
    assert "n/a" in markdown
    assert "5.0" in markdown


# --------------------------------------------------------------------------- #
# Matplotlib smoke tests (headless; assert file written, not pixel content).
# --------------------------------------------------------------------------- #


def test_plot_wait_histogram_writes_nonempty_png(scenario_comparison, tmp_path):
    path = tmp_path / "wait_histogram.png"
    plot_wait_histogram(scenario_comparison.scenarios[0], path)
    assert path.exists()
    assert path.stat().st_size > 0


def test_plot_queue_length_writes_nonempty_png(scenario_comparison, tmp_path):
    baseline = scenario_comparison.scenarios[0]
    horizon = float(baseline.config["run"]["horizon_minutes"])
    path = tmp_path / "queue_length.png"
    plot_queue_length(baseline, horizon, path)
    assert path.exists()
    assert path.stat().st_size > 0


def test_plot_utilisation_bar_writes_nonempty_png(scenario_comparison, tmp_path):
    path = tmp_path / "utilisation_bar.png"
    plot_utilisation_bar(scenario_comparison.scenarios[0], path)
    assert path.exists()
    assert path.stat().st_size > 0


def test_plot_scenario_comparison_writes_nonempty_png(scenario_comparison, tmp_path):
    path = tmp_path / "scenario_comparison.png"
    plot_scenario_comparison(scenario_comparison, path)
    assert path.exists()
    assert path.stat().st_size > 0


def test_write_report_creates_all_artifacts(scenario_comparison, tmp_path):
    # Arrange
    out_dir = tmp_path / "reports"
    report_path = tmp_path / "report.md"

    # Act
    write_report(scenario_comparison, out_dir=out_dir, report_path=report_path)

    # Assert — report.md + summary.csv + the 4 figures, all non-empty.
    assert report_path.exists() and report_path.stat().st_size > 0
    csv_path = out_dir / "summary.csv"
    assert csv_path.exists() and csv_path.stat().st_size > 0
    pngs = sorted((out_dir / "figures").glob("*.png"))
    assert len(pngs) == len(FIGURE_FILENAMES)
    for png in pngs:
        assert png.stat().st_size > 0
