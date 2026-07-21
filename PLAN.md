# PLAN.md — Outpatient Psychiatric Clinic: Discrete Event Simulation

A discrete event simulation (DES) of patient flow through an outpatient psychiatric
clinic, built to evaluate operational interventions (staffing, scheduling, no-show
policy) before they are tried in the real world.

> **Honesty note (read first).** All parameters below are **synthetic**, chosen to be
> plausible for a psychiatric outpatient clinic, not drawn from real IMH data. This is a
> methods demonstration: the value is the model structure, the experiment design, and the
> statistical rigour, not the specific numbers. Every assumption is listed in §9 so it can
> be defended or corrected.

---

## 1. Objective

Model one operating day of an outpatient psychiatric clinic as a terminating discrete
event simulation, then use it to answer operational "what-if" questions:

- How long do patients wait to see a psychiatrist, and how busy are staff?
- What happens to waiting time if we add a psychiatrist, cut the no-show rate, or
  overbook to compensate for no-shows?
- Where is the bottleneck, and which intervention gives the most relief per unit cost?

This mirrors IMH's stated need: *operational and simulation models of outpatient services*,
plus a natural hook for *an ML model required by the operational model* (§8).

---

## 2. Scope

**In scope (v1):**
- Single outpatient clinic, one operating day (08:30–17:00).
- Patient journey: registration → nurse triage/vitals → psychiatrist consult → pharmacy → depart.
- Scheduled appointments with arrival-punctuality noise, walk-ins, and no-shows.
- Two patient types: new assessment (long consult) and follow-up review (short consult).
- KPIs, multiple independent replications, and scenario comparison.

**Out of scope (v1), listed so the boundary is explicit:**
- Inpatient wards (see §7 optional extension).
- Multi-day scheduling, referrals between clinics, emergencies.
- Staff breaks, lunch rotation, room cleaning (can be added later).

A terminating simulation is the correct frame here: the clinic **starts empty**, runs for a
fixed day, and **ends empty**. So there is no steady-state warm-up problem; instead we run
many independent simulated days (replications) and report averages with confidence intervals.

---

## 3. The hospital being modelled

A stylised outpatient psychiatric clinic (loosely IMH-shaped, fully synthetic).

**Resources (servers):**

| Resource | Count (baseline) | Role |
|---|---|---|
| Registration clerk | 2 | Check-in, verify appointment, collect details |
| Triage nurse | 2 | Vitals, brief screening (new patients + a share of follow-ups) |
| Psychiatrist (consult room) | 3 | The consultation; the scarce, expensive resource |
| Pharmacist | 1 | Dispense medication for patients who need it |

**Patient population per day:**

| Attribute | Value | Notes |
|---|---|---|
| Scheduled slots | 96 | 3 psychiatrists × 32 slots (≈ 16 min cadence over the day) |
| New : follow-up mix | 25% : 75% | New assessments are longer |
| No-show rate | 20% | High but realistic for psychiatric outpatient care |
| Walk-ins | Poisson, ~6/day | Arrive without an appointment, lower priority |
| Needs pharmacy | 70% | Others leave straight after consult |

**Operating hours:** 08:30 to 17:00. Doors close to new arrivals at 17:00; patients already
in the system are served to completion.

---

## 4. Process flow (the patient journey)

```mermaid
flowchart TD
    A[Appointment booked / walk-in] --> B{No-show?}
    B -- yes --> X[Never arrives: record no-show]
    B -- no --> C[Arrive at clinic\n(scheduled time ± punctuality noise)]
    C --> D[Queue for registration]
    D --> E[[Registration clerk]]
    E --> F[Queue for triage]
    F --> G[[Triage nurse]]
    G --> H[Queue for psychiatrist]
    H --> I[[Psychiatrist consult]]
    I --> J{Needs medication?}
    J -- no --> Z[Depart]
    J -- yes --> K[Queue for pharmacy]
    K --> L[[Pharmacist]]
    L --> Z[Depart]
```

Each `[[double box]]` is a resource the patient must **seize**, hold for a service time,
then **release**. Queues form automatically whenever all units of a resource are busy. New
patients always go through triage; follow-ups go through triage only if flagged (say 40% of
them), which you can toggle.

---

## 5. Data flow (how information moves through the model)

Think of it in three layers.

**5.1 Inputs (parameters, loaded from a config file)**
- Resource counts (clerks, nurses, psychiatrists, pharmacists).
- Arrival schedule: list of appointment times + walk-in arrival rate.
- Random distributions for every service step (see §6).
- Behavioural parameters: no-show probability, punctuality noise, pharmacy-need probability,
  patient-type mix.
- Run controls: number of replications, random seed.

**5.2 Entities and the event clock (the simulation itself)**
- Each **patient is an entity** carrying attributes: `id`, `type` (new/follow-up),
  `scheduled_time`, `arrival_time`, and timestamps stamped at each step
  (`reg_start`, `reg_end`, `triage_start`, ... `depart_time`).
- The DES engine advances an **event clock** from one event to the next (arrival, service
  start, service end), not in fixed time steps. Between events, nothing happens, so the clock
  jumps. This is what makes it *discrete event* rather than a time-step model.
- Service times are **sampled** from the input distributions as each patient reaches each
  step. The model **generates** its own events; it does not read a real event log.

**5.3 Outputs (collected during the run, aggregated after)**
- Every patient's timestamps are written to a per-patient record.
- Waiting time at each queue = `service_start − queue_entry`.
- Resource busy-time is accumulated to compute utilisation.
- Queue length is sampled over time for time-series plots.
- After each replication, summarise; across replications, average and build 95% confidence
  intervals.

> Where real data *would* plug in: with a real clinic's appointment book and consult-duration
> logs, you would fit the distributions in §6 to that data (and could learn the no-show model
> in §8). The model structure stays identical; only the parameter source changes. Say exactly
> this in an interview.

---

## 6. Model parameters (starting values)

Use bounded or right-skewed distributions so service times are never negative and
occasionally long (realistic for consultations).

| Step | Distribution | Parameters (minutes) |
|---|---|---|
| Registration | Triangular(min, mode, max) | (2, 4, 7) |
| Triage / vitals | Triangular | (4, 7, 12) |
| Consult — new assessment | Lognormal(mean, sd) | mean 50, sd 15 |
| Consult — follow-up | Lognormal(mean, sd) | mean 20, sd 7 |
| Pharmacy dispensing | Triangular | (5, 10, 20) |
| Arrival punctuality noise | Normal(0, sd) | sd 8 (early/late around slot) |
| Walk-in arrivals | Poisson process | rate ≈ 6 per day |
| No-show | Bernoulli | p = 0.20 |

Put all of these in a single `config.yaml` so scenarios are just alternate config files.

---

## 7. Desired outputs (KPIs and artifacts)

**Primary KPIs (per scenario, averaged over replications with 95% CI):**
- **Mean and 90th-percentile psychiatrist wait time** — the headline metric.
- **Mean total time in clinic** (arrival to departure).
- **Psychiatrist utilisation** (the expensive resource; target roughly 0.75–0.85, since
  100% means unbounded queues).
- **Nurse and clerk utilisation** (to spot upstream bottlenecks).
- **Throughput**: patients seen vs scheduled vs no-shows.
- **Service-level**: % of patients seen by a psychiatrist within 30 minutes of arrival.

**Artifacts the program should produce:**
1. A **summary table** (CSV + printed) of every KPI with confidence intervals.
2. **Plots**: wait-time distribution (histogram), queue length over the day (time series),
   resource utilisation (bar), and a scenario-comparison chart of mean psychiatrist wait.
3. A short **auto-generated report** (`report.md` or HTML) stitching the table and plots
   together, so the repo tells its own story to a reader (and to an interviewer).

---

## 8. Experiments (this is the actual operations-research value)

A DES is only interesting because of the scenarios you run on it. Define these as configs and
run each for N replications, then compare.

| # | Scenario | Lever | Hypothesis |
|---|---|---|---|
| 0 | Baseline | 3 psychiatrists, 20% no-show | Reference case |
| 1 | Add a psychiatrist | 4 psychiatrists | Wait drops, but utilisation falls — is it worth it? |
| 2 | Reminder system | No-show 20% → 10% | Fewer wasted slots, higher throughput |
| 3 | Overbooking | Book 10% extra slots | Uses no-show gaps, but risks congestion if everyone shows |
| 4 | Staggered scheduling | Spread arrivals more evenly | Cuts peak queues without new staff |

The interesting finding is usually **not** "more staff is better" (obviously) but the
trade-offs: e.g., overbooking helps throughput yet can blow up wait times on low-no-show days,
or a reminder system beats a new hire on cost per minute of wait saved. That comparison is the
point.

**Optional extension A — Inpatient ward (bed occupancy):** a separate steady-state DES.
Admissions arrive (Poisson), length of stay is lognormal in **days**, N beds are the resource.
Measure occupancy rate, admission delays, and turn-aways when full. This one **does** need a
warm-up period (it is non-terminating), which is a nice contrast to the terminating clinic
model and good to be able to explain.

**Optional extension B — ML hook (ties to the JD's "ML models required by operational
models"):** train a classifier to predict per-appointment no-show probability from patient
features (age band, appointment lead time, prior no-shows, day of week). Feed the predicted
probabilities into the overbooking logic (scenario 3) so the clinic overbooks *selectively*
on high-risk slots. This connects your existing XGBoost experience directly to the sim.

---

## 9. Assumptions (state these; they are interview gold)

- Parameters are synthetic, plausible, not IMH data.
- Service times are independent and identically distributed within a step (no fatigue effects,
  no learning curve across the day).
- Resources are homogeneous (any psychiatrist is interchangeable).
- No breaks, no-shows are independent, walk-ins are lower priority and non-urgent.
- One clinic in isolation (no referrals in or out).
- FIFO queues except where noted (walk-ins yield to scheduled patients).

Being able to list what you *deliberately left out* signals you understand modelling as
choice, not omission.

---

## 10. Validation (how to know it is not lying)

- **Utilisation sanity**: every resource utilisation must be in [0, 1]. If a queue grows
  without bound, arrival rate exceeds service capacity — check the config.
- **Little's Law spot-check**: average number in system ≈ arrival rate × average time in
  system (L = λW). Compute both independently; they should roughly agree.
- **Replications + CI**: run at least 30 independent days per scenario; report means with 95%
  confidence intervals, not single runs. Overlapping CIs mean a difference is not real.
- **Degenerate checks**: set no-show to 100% (nobody seen), or psychiatrists to a huge number
  (wait → registration/triage time only). Confirm the model behaves at the extremes.
- **Seed control**: fix the RNG seed for reproducibility; vary it across replications.

---

## 11. Tech stack and repo structure

**Stack:** Python 3.11+, [SimPy](https://simpy.readthedocs.io) (process-based DES engine),
NumPy (distributions), pandas (results), matplotlib or Plotly (plots), PyYAML (config),
pytest (tests).

> Note: the JD prefers **AnyLogic**. Building this in SimPy is a deliberate, defensible choice
> — it shows you understand DES from first principles (event scheduling, resource seizure,
> queue statistics) rather than only dragging blocks in a GUI. You can say you built the engine
> logic yourself and would pick up AnyLogic's interface quickly, since the concepts are identical.

```
clinic-des/
  config/
    baseline.yaml
    scenario_add_psychiatrist.yaml
    scenario_low_noshow.yaml
    ...
  src/clinic_des/
    entities.py        # Patient dataclass + attribute timestamps
    distributions.py   # sampling helpers (triangular, lognormal, ...)
    clinic.py          # the SimPy model: resources + patient process
    metrics.py         # collect + aggregate KPIs, confidence intervals
    scenarios.py       # load configs, run N replications, compare
    report.py          # build plots + report.md/html
  tests/               # pytest: distribution bounds, Little's Law, extremes
  main.py              # CLI: `python main.py --config config/baseline.yaml --reps 30`
  README.md
  report.md            # generated
```

---

## 12. Build milestones (do these in order; each one runs)

1. **Skeleton.** One resource (psychiatrist), Poisson arrivals, patients seize/serve/release.
   Print mean wait. Goal: the event loop runs end to end.
2. **Full journey.** Add registration → triage → consult → pharmacy with the §6 distributions.
3. **Realism.** Add patient types, scheduled slots + punctuality noise, walk-ins, no-shows.
4. **Metrics.** Collect per-patient timestamps; compute all §7 KPIs for a single day.
5. **Replications.** Run N independent days; add means + 95% confidence intervals.
6. **Scenarios.** Config-driven runner + the §8 comparison table and plots + `report.md`.
7. **Validation.** Add the §10 checks as pytest tests.
8. *(Optional)* Inpatient ward model (extension A).
9. *(Optional)* ML no-show predictor feeding overbooking (extension B).

Milestones 1–7 are the real deliverable and are genuinely a weekend for someone at your level.
8 and 9 are stretch goals you can mention as "next steps" even before building them.

---

## 13. What this lets you say (honestly)

After milestones 1–7: *"I built a discrete event simulation of an outpatient clinic in Python
and SimPy, modelling the full patient journey with scheduled arrivals, no-shows, and multiple
staff resources. I ran replicated scenarios with confidence intervals to compare staffing and
no-show interventions, and found [your actual result]."* Every clause is defensible because you
built and can explain each one. That is the difference between this and a line about a model
that does not exist yet.
