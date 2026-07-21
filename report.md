# Clinic DES — Scenario Comparison Report

> **Synthetic data.** Every parameter is plausible-but-synthetic (`PLAN.md §9`), not real IMH data. The value is the model structure, experiment design, and statistical rigour — not the specific numbers.

- **Replications per scenario:** 30
- **Top-level seed (shared across scenarios, common random numbers):** 42
- **Generated:** 2026-07-21

## Scenario comparison

| Scenario | Mean psych wait (min) | p90 wait (min) | Time in clinic (min) | Psychiatrist util | Service ≤30min | Seen/day |
|---|---|---|---|---|---|---|
| baseline | 128.4 ± 14.3 | 205.2 ± 26.6 | 188.6 ± 13.4 | 0.93 ± 0.01 | 10.6 ± 1.6% | 83.5 ± 1.9 |
| add_psychiatrist | 39.3 ± 8.8 | 59.3 ± 13.0 | 126.0 ± 11.1 | 0.78 ± 0.02 | 46.2 ± 8.9% | 83.1 ± 1.8 |
| low_noshow | 167.7 ± 13.3 | 275.9 ± 24.8 | 226.1 ± 13.2 | 0.94 ± 0.01 | 8.4 ± 1.0% | 93.0 ± 1.4 |
| overbooking | 166.4 ± 13.7 | 273.9 ± 28.1 | 223.4 ± 14.4 | 0.93 ± 0.01 | 8.7 ± 1.1% | 91.6 ± 1.9 |
| staggered | 140.9 ± 13.7 | 242.9 ± 28.4 | 197.1 ± 14.0 | 0.93 ± 0.01 | 11.3 ± 1.9% | 83.5 ± 1.9 |

[Full KPI summary with confidence intervals](reports/summary.csv)

## Headline: mean psychiatrist wait by scenario

![Mean psychiatrist wait by scenario, 95% CI](reports/figures/scenario_comparison.png)

The headline metric is the mean psychiatrist wait with a 95% confidence interval. Where confidence intervals overlap, the difference between scenarios is **not** statistically distinguishable at these replications. Under the deliberately over-capacity baseline (offered load ρ≈1.4, `PLAN.md §3`), adding a psychiatrist relieves the bottleneck most, while cutting no-shows or overbooking raises throughput and can *raise* waits, and staggering arrivals smooths the peak queue more than it moves the mean.

## Baseline diagnostics (baseline)

### Psychiatrist wait distribution

![Baseline psychiatrist wait histogram](reports/figures/wait_histogram.png)

### Queue length over the day

![Baseline in-system and psychiatrist-queue length over the day](reports/figures/queue_length.png)

### Resource utilisation

![Baseline resource utilisation with 95% CI](reports/figures/utilisation_bar.png)

## Notes

- The baseline is intentionally over-capacity (ρ≈1.4); the long waits are the operational tension the scenarios explore, not a modelling defect.
- Queue-length curves are a sampled 5-minute visual approximation of the timestamp record, not a reported KPI.
- Reproduce this report with: `python main.py --scenarios --reps 30 --seed 42`
