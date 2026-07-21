# clinic-des — Outpatient Psychiatric Clinic Simulation

A terminating **discrete event simulation (DES)** of patient flow through an outpatient
psychiatric clinic, built to evaluate operational interventions — staffing, no-show
policy, scheduling — *before* they are tried in the real world.

> **Honesty note.** All parameters are **synthetic**, chosen to be plausible for a
> psychiatric outpatient clinic, not drawn from real data. This is a *methods
> demonstration*: the value is the model structure, the experiment design, and the
> statistical rigour — not the specific numbers. Every assumption is listed in
> [`PLAN.md`](./PLAN.md) §9.

Built in Python with [SimPy](https://simpy.readthedocs.io) from first principles
(event scheduling, resource seizure, queue statistics) rather than a GUI block-modeller.

---

## The finding

The simulation exists to answer one question: **which operational lever best relieves
the psychiatrist bottleneck?** Running 30 replicated days per scenario (seed 42):

| Scenario | Mean psychiatrist wait (95% CI) | vs baseline |
|---|---|---|
| Baseline (3 psychiatrists, 20% no-show) | **128.4 ± 14.3 min** | — |
| **Add a psychiatrist (→4)** | **39.3 ± 8.8 min** | **only lever whose CI clears baseline** |
| Reminder system (no-show 20%→10%) | 167.7 ± 13.3 min | *worse* |
| Overbooking (+10% slots) | 166.4 ± 13.7 min | *worse* |
| Staggered scheduling | 140.9 ± 13.7 min | overlaps (no real effect) |

The interesting result is **not** "more staff is better" — it's that under an
over-capacity baseline (utilisation ρ≈1.4), cutting no-shows and overbooking *backfire*:
they push more patients through an already-saturated psychiatrist pool and **raise** the
wait. Only adding a consult room relieves the bottleneck (utilisation 0.93→0.75, patients
seen within 30 min 9%→~46%). Scenarios whose confidence intervals overlap the baseline are
**not** statistically distinguishable.

The full self-generating report is in [`report.md`](./report.md).

---

## Quickstart

Requires **Python 3.10+**.

```bash
# 1. Create a virtual environment and install dependencies
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. Run one operating day and print its KPIs
.venv/bin/python main.py --config config/baseline.yaml --reps 1

# 3. Run 30 replicated days with 95% confidence intervals
.venv/bin/python main.py --config config/baseline.yaml --reps 30

# 4. Run the full 5-scenario experiment sweep → report.md + reports/
.venv/bin/python main.py --scenarios --reps 30 --seed 42

# 5. Run the test suite (197 tests)
.venv/bin/pytest -q
```

Sample single-day output:

```
rep 0: mean_wait=155.13 min (seen=82/scheduled=96, no_shows=18, walk_ins=4, after_close=0)
=== KPIs (single day, rep 0) ===
Psychiatrist wait   mean 155.1 min   p90 250.3 min
Time in clinic      mean 208.4 min
Utilisation         psychiatrist 0.91   registration 0.20   triage 0.15   pharmacy 0.80
Throughput          seen 82 / scheduled 96   no-shows 18   walk-ins 4   after-close 0
Service level       9.8% seen within 30 min
```

---

## What is modelled

One operating day (08:30–17:00), clinic starts empty and ends empty (a *terminating*
simulation — no steady-state warm-up; rigour comes from many independent replications):

- **Patient journey:** registration → nurse triage → psychiatrist consult → pharmacy → depart
- **Two patient types:** new assessment (25%, long consult) and follow-up review (75%, short)
- **Scheduled arrivals:** 96 appointment slots with per-arrival punctuality noise
- **Walk-ins:** a Poisson stream that *yields to* scheduled patients via a priority queue
- **No-shows:** 20% of booked patients never arrive
- **Resources:** 2 registration clerks, 2 triage nurses, 3 psychiatrists, 1 pharmacist

Service times use bounded / right-skewed distributions (triangular, lognormal) so they are
never negative and occasionally long — see [`PLAN.md`](./PLAN.md) §6.

Everything is configured via YAML; a **scenario is just an alternate config file**.

---

## Repository structure

```
clinic-des/
├── config/
│   ├── baseline.yaml                    # reference scenario
│   ├── scenario_add_psychiatrist.yaml   # 3 → 4 psychiatrists
│   ├── scenario_low_noshow.yaml         # no-show 20% → 10%
│   ├── scenario_overbooking.yaml        # +10% slots
│   └── scenario_staggered.yaml          # smoothed arrival schedule
├── src/clinic_des/
│   ├── entities.py        # Patient dataclass + per-step timestamps
│   ├── distributions.py   # seedable samplers (exponential, triangular, lognormal, normal, bernoulli)
│   ├── clinic.py          # the SimPy model: resources + patient process
│   ├── metrics.py         # single-day KPIs + 95% CI aggregation over replications
│   ├── scenarios.py       # config-driven multi-scenario runner (common random numbers)
│   └── report.py          # matplotlib plots, CSV summary, auto-generated report.md
├── tests/                 # 197 tests, 100% coverage
├── main.py                # CLI: single-config run or --scenarios sweep
├── PLAN.md                # design spec, assumptions, and rationale
├── build_plan.md          # milestone build board + design notes
├── report.md              # generated experiment report
└── reports/               # generated summary.csv + figures/*.png
```

---

## KPIs (per scenario, averaged over replications with 95% CIs)

- Mean and **90th-percentile** psychiatrist wait time (the headline)
- Mean total time in clinic
- Utilisation of each resource (psychiatrist, registration, triage, pharmacy)
- Throughput: patients seen vs scheduled vs no-shows vs walk-ins
- Service level: % of patients seen by a psychiatrist within 30 minutes of arrival

## Reproducibility & validation

- **Seeded by construction:** one top-level seed → one NumPy `Generator` per replication
  via `SeedSequence.spawn`; no global RNG. Same seed ⇒ byte-identical results.
- **Common random numbers:** every scenario shares per-replication seed streams, so
  differences reflect the lever, not seed luck.
- **Little's Law spot-check:** `L ≈ λW` verified two independent ways — `L` from the
  queue-length time series vs `λW` from per-patient durations — agreeing to ~0.6%.
- **Extreme-case checks:** no-show=100% ⇒ nobody seen; abundant psychiatrists ⇒ wait → 0.
- **197 tests, 100% coverage** on `src/clinic_des`.

## Configuration

Every tunable lives in `config/*.yaml` — resource counts, service-time distributions,
schedule, no-show/walk-in/pharmacy probabilities, replications, and seed. To create a new
experiment, copy `config/baseline.yaml`, change one lever, and pass it to `main.py`.

---

## Tech stack

Python 3.10+ · SimPy (DES engine) · NumPy (distributions) · SciPy (confidence intervals) ·
PyYAML (config) · matplotlib (plots) · pytest (tests).

## How it was built

Implemented milestone-by-milestone (M1 skeleton → M7 validation) through a small agent
pipeline defined in [`.claude/agents/`](./.claude/agents) — **architect → developer →
unit-tester → code-reviewer** — with [`build_plan.md`](./build_plan.md) as the living build
board recording each milestone's design notes, test results, and review verdict.
