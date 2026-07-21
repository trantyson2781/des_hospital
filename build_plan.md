# build_plan.md — clinic-des Architecture & Progress Tracker

Working plan for building the outpatient psychiatric clinic DES described in
[`PLAN.md`](./PLAN.md). This file is the **living build board**: the architecture we're
committing to, the milestone checklist, and the current status. Update the checkboxes and
the status log as work lands.

- **Requirements source of truth:** `PLAN.md`
- **Agents:** `architect` → `developer` → `unit-tester` + `code-reviewer`
  (see `.claude/agents/`)

---

## How to use this file

1. **architect** designs the next milestone → fills in / refines the *Architecture* and
   *Milestone design notes* sections below.
2. **developer** implements it, keeping the milestone runnable → ticks the *Deliverables*
   boxes.
3. **unit-tester** adds the `PLAN.md §10` validation tests → ticks the *Tests* boxes.
4. **code-reviewer** reviews → records verdict in the *Status log*.
5. A milestone is **Done** only when: it runs end to end, tests are green, coverage ≥ 80%,
   and review is Approve.

Status legend: ⬜ not started · 🟡 in progress · ✅ done · ⛔ blocked

---

## Project status

**M1-M7 — the real deliverable per `PLAN.md` §12 — are all ✅ done.** Full suite: 197 tests green, 100% statement coverage across all seven `src/clinic_des` modules. M8 (inpatient ward) and M9 (ML no-show predictor) remain optional stretch goals (⬜, not started) per `PLAN.md` §8's explicit framing.

## Architecture (target design)

Repo layout (from `PLAN.md §11`):

```
clinic-des/
  config/
    baseline.yaml
    scenario_add_psychiatrist.yaml
    scenario_low_noshow.yaml
    scenario_overbooking.yaml
    scenario_staggered.yaml
  src/clinic_des/
    entities.py        # Patient dataclass + per-step timestamps
    distributions.py   # seedable sampling helpers (triangular, lognormal, normal, poisson)
    clinic.py          # SimPy model: resources + patient process (seize→hold→release)
    metrics.py         # collect per-patient records → KPIs + 95% CIs
    scenarios.py       # load configs, run N replications, compare
    report.py          # plots + report.md/html
  tests/               # pytest: bounds, Little's Law, extremes, determinism
  main.py              # CLI: python main.py --config config/baseline.yaml --reps 30
  README.md
  report.md            # generated
```

**Key architectural decisions**
- **Terminating simulation**: clinic starts empty, runs one fixed day (08:30–17:00), ends
  empty. No warm-up; rigour comes from many independent replications + CIs.
- **Reproducibility by construction**: a single config `seed` creates one NumPy
  `Generator`; every sample draws from it (or per-replication child seeds). No global
  `np.random`.
- **Config-as-scenario**: all tunables live in `config/*.yaml`; a scenario is just a
  different file. `src/` contains zero scenario-specific constants.
- **Separation of concerns**: pure sampling (`distributions.py`) and pure aggregation
  (`metrics.py`) are unit-testable in isolation; SimPy-stateful logic is confined to
  `clinic.py`.

> Extensions A (inpatient ward, steady-state) and B (ML no-show predictor) are **out of
> scope** until milestones 1–7 are done. Do not build seams for them early (YAGNI).

---

## Milestone board

### M1 — Skeleton ✅
One resource (psychiatrist), Poisson arrivals, seize/serve/release, print mean wait.
Goal: event loop runs end to end. **Done** — runs, tests green, review Approve (post-fix).
- **Deliverables:** ✅ minimal `clinic.py` · ✅ `main.py` runs & prints mean wait
  (also `config/baseline.yaml`, `distributions.py` `sample_exponential`, `__init__.py`)
- **Tests:** ✅ runs without error · ✅ mean wait finite & ≥ 0 · ✅ pytest suite:
  31 passed, 100% coverage on `src/clinic_des` (`tests/test_distributions.py`,
  `test_clinic.py`, `test_config.py`)
- **Review:** code-reviewer verdict **Warn → Approve**. One HIGH (config accepted
  non-integer `count`/`num_replications` → raw traceback / silent fractional capacity)
  **fixed** in `main.py` (`_INTEGER_FIELDS` check, rejects bool) + regression tests.
- **Runnable check:** `python main.py --config config/baseline.yaml --reps 1`

### M2 — Full journey ✅
Add registration → triage → consult → pharmacy with `PLAN.md §6` distributions.
**Done** — full journey runs, suite green (65 pass, 100% cov), review Approve.
- **Deliverables:** ✅ `distributions.py` (triangular, lognormal, bernoulli) · ✅
  `entities.py` Patient + timestamps · ✅ all four resources wired in `clinic.py`
  (also grown `config/baseline.yaml`, `main.py` validators + `_PROBABILITY_FIELDS`)
- **Tests:** ✅ distribution bounds (no negatives, respects min/max) · ✅ seeded draws
  reproducible · ✅ timestamps monotonic
  (M1 fixtures refreshed to the M2 schema by unit-tester; suite green — see status log.)
- **Review:** code-reviewer verdict **Approve**. Lognormal parameterisation verified
  (50k draws recover mean 19.94 / sd 6.98); all four pools idle at drain (no leak on the
  pharmacy-skip path); reproducible; backward-compat contract intact. Two LOW notes; the
  generator return-type annotations were tidied post-review (`-> Generator[...]`).
- **Runnable check:** ✅ full-path run completes for one day (`--reps 1` exit 0,
  mean_wait finite, num_seen>0; same seed ⇒ identical; lognormal recovers 20/7)

### M3 — Realism ✅
Patient types (new/follow-up), scheduled slots + punctuality noise, walk-ins, no-shows.
**Done** — realistic day runs, suite green (112 pass, 100% cov), review Approve.
- **Deliverables:** ✅ 25/75 new:follow-up mix · ✅ 96 scheduled slots + Normal(0,8) noise
  · ✅ Poisson(~6/day) walk-ins (lower priority, `PriorityResource`) · ✅ 20% no-show
  (also per-type consult lognormals, triage 40%-of-follow-ups branch, `sample_normal`,
  9-key return dict with counts, `_NON_NEGATIVE_FIELDS` validator)
- **Tests:** ✅ no-show p=1.0 ⇒ nobody seen · ✅ walk-ins yield to scheduled (priority
  queue, deterministic test) · ✅ mix proportions ≈ config over many draws
  (M2 fixtures migrated to the M3 schema + new M3 tests added by unit-tester; suite
  green — 112 pass, 100% cov. See status log.)
- **Review:** code-reviewer verdict **Approve**. Empirically verified: priority discipline
  (scheduled beat walk-ins), accounting invariant `scheduled = no_shows + after_close +
  (seen − walk_ins)` holds exactly (96 = 23+0+73), wait redefinition handles triage-skippers
  (0 negative waits), punctuality clamp, reproducibility (identical waits + counts), 0
  monotonicity violations. One LOW (stale `main.py` docstring) fixed post-review.
- **Runnable check:** ✅ run shows scheduled vs no-show vs seen counts
  (`mean_wait=155.13 min (seen=82/scheduled=96, no_shows=18, walk_ins=4, after_close=0)`;
  the high wait is the documented PLAN §3 over-capacity ρ≈1.4 — the tension M6 explores)

### M4 — Metrics ✅
Per-patient timestamps → all `PLAN.md §7` KPIs for a single day.
**Done** — KPI block prints, suite green (141 pass, 100% cov), review Approve (0 findings).
- **Deliverables:** ✅ `metrics.py` — mean & p90 psychiatrist wait, mean time in clinic,
  utilisations, throughput, % seen within 30 min (pure `compute_kpis` layer; `run_replication`
  unchanged; `main.py` prints the KPI block)
- **Tests:** ✅ utilisation ∈ [0,1] · ✅ waits = service_start − queue_entry, never
  negative · ✅ huge psychiatrist count ⇒ psychiatrist wait → ~0
  (new `tests/test_metrics.py`, 29 tests; metrics.py 100% cov; M3 suite untouched & green.)
- **Review:** code-reviewer verdict **Approve, 0 findings**. Utilisation ∈ [0,1] via
  `span = max(horizon, makespan)` (raw ratio ≤1, clamp proven defensive-only; fixed-horizon
  would give 1.24); correct per-resource busy-time; service-level denominator = seen only;
  empty-day → NaN/0.0 no crash; `metrics.py` pure (no simpy/global np.random).
- **Runnable check:** ✅ single-day KPI printout (mean/p90 wait, time-in-clinic, 4
  utilisations, throughput, service level; NaN → `n/a`)

### M5 — Replications ✅
Run N independent days; means + 95% confidence intervals.
- **Deliverables:** ✅ per-replication seeding · ✅ CI computation in `metrics.py`
- **Tests:** ✅ CI narrows as reps increase · ✅ mean is over replications, not patients
  · ✅ same top-level seed ⇒ identical aggregate
- **Runnable check:** `--reps 30` prints KPIs with CIs

### M6 — Scenarios & report ✅
Config-driven runner + `PLAN.md §8` comparison table, plots, `report.md`.
**Done** — sweep + report generate, suite green (179 pass, 100% cov on scenarios/report),
review Approve.
- **Deliverables:** ✅ `scenarios.py` (load, run, compare; IO-free, CRN seeding) · ✅ 5
  scenario configs (baseline, +psychiatrist, low no-show, overbooking, staggered) · ✅
  `report.py` (CSV summary, wait histogram, queue-length time series, utilisation bar,
  scenario-comparison chart; headless Agg) · ✅ generated `report.md` + `reports/`
- **Tests:** ✅ each scenario config loads & runs · ✅ comparison table shape correct
  (+ plot/`write_report` smoke tests into `tmp_path`, queue-derivation samplers on
  hand-built records, sweep determinism, `scenarios.py` matplotlib-free)
- **Review:** code-reviewer verdict **Approve**. Verified: CRN determinism (same seed ⇒
  byte-identical aggregates), each config diffs baseline by only its lever (overbooking/
  staggered last slot_time < 510 so load lands in-day), queue derivation mirrors
  `_psychiatrist_waits`, headless Agg + `plt.close`, purity/layering, single-config path
  unchanged. One MEDIUM (report footer hardcoded `--reps 30 --seed 42` regardless of run)
  **fixed** — now uses `comparison.reps`/`comparison.seed`; report regenerated at 30 reps.
- **§8 finding (30 reps, seed 42):** baseline 128.4±14.3 min; **add_psychiatrist 39.3±8.8
  — the ONLY scenario whose 95% CI clears baseline** (util 0.93→0.75, service 9%→~46%);
  low_noshow 167.7±13.3 and overbooking 166.4±13.7 are statistically *higher* (more patients
  through the saturated pool); staggered 140.9±13.7 overlaps baseline. The honest §8 story.
- **Runnable check:** ✅ `python main.py --scenarios --reps 30 --seed 42` produces
  `report.md` + `reports/summary.csv` + 4 PNGs (deterministic)

### M7 — Validation ✅
Encode `PLAN.md §10` checks as an explicit, documented pytest suite; reach 80%+ coverage.
**Done** — NEW `tests/test_validation.py` (18 tests) consolidates the scattered §10
checks and adds the missing Little's Law spot-check; suite green (197 pass), 100% cov.
**Review:** Approve — Little's Law independently verified (L from grid-sampled `sample_in_system`
time series vs λW from per-patient durations, two genuinely different computations, not a
tautology); rel_error ≈ 0.006 reproduced across seeds 42/7/123/2024; the window-contrast test
demonstrably discriminates (span rel<0.05, horizon rel>0.15, both confirmed passing against the
live model); degenerate/seed/CI/config checks assert real invariants (exact counts, `1e-6`
near-zero wait, CI narrowing), not vacuous "no exception" smoke tests. No production code touched
(mtimes confirm `test_validation.py` postdates every `src/`/`main.py` edit).
- **Deliverables:** ✅ Little's Law (L≈λW) spot-check (system-level + single-resource) ·
  ✅ degenerate/extreme suite · ✅ seed-control determinism · ✅ config validation fail-fast
- **Tests:** ✅ full suite green (197 pass) · ✅ `pytest --cov=src/clinic_des` = 100% (≥ 80%)
- **Runnable check:** ✅ `pytest` all pass (197)

### M8 — (Optional) Inpatient ward ✅
Steady-state DES with warm-up; Poisson admissions, lognormal LOS in days, N beds;
occupancy, admission delays, turn-aways. **Done** — standalone model runs, suite green
(229 pass), review Approve. Clinic modules untouched (197 M1–M7 tests unaffected).
- **Deliverables:** ✅ `ward.py` · ✅ `ward_metrics.py` · ✅ `config/ward_baseline.yaml` · ✅ `main.py --ward` · ✅ `tests/test_ward.py` + `test_ward_metrics.py` + `test_ward_validation.py` (all 10 §10 validation rows)
- **Tests:** ✅ full suite green (229 pass; +32 ward) · ✅ `pytest --cov=src/clinic_des` = 99% overall; `ward.py` 98%, `ward_metrics.py` 99% (remaining misses are unreachable defensive guards — the post-horizon `break` and the bookkeeping `ValueError`)
- **Analytic checks (real numbers):** Erlang-B(20, 17.5) analytic 0.0973 vs simulated 0.0983 (abs 0.0009); warm-up transient[0,20] 0.676 vs steady[60,400] 0.822 (lift 0.146); Little's-law occupancy·N 16.73 vs throughput·E[LOS] 16.97 (rel 0.014)
- **Review:** code-reviewer verdict **Approve**. Occupancy time-average interval integral
  verified by independent hand-trace (straddler + past-horizon clamps correct), turn-away
  test race-free (synchronous `beds.count+len(queue)>=N+K`), Erlang-B agreement confirms the
  loss logic, determinism + isolation proven (empty `git diff` on all clinic modules). Two LOW
  notes; the `observation_days<=0` guard was **added** to the pure layer (+regression test)
  so it self-enforces `warmup<horizon`; the private `_aggregate_field` import is an accepted
  documented reuse tradeoff.
- **§7 ext-A finding (30 reps):** occupancy **0.851 ± 0.010**, turn-away **2.9% ± 0.5%**, mean
  admission delay **0.267 ± 0.029 d (6.4 h)** — the target "0.8–0.9 with occasional turn-aways".
- **Runnable check:** ✅ `python main.py --ward config/ward_baseline.yaml --reps 30`; `pytest tests/test_ward*.py` all pass (32) in ~1.1 s

### M9 — (Optional) ML no-show predictor ⬜
Classifier for per-appointment no-show probability feeding selective overbooking
(scenario 3). *Stretch — not started until M1–M7 done.*

---

## Progress summary

| Milestone | Status | Runs? | Tests | Coverage | Review |
|---|---|---|---|---|---|
| M1 Skeleton | ✅ | ✅ | 31 pass | 100% | Approve |
| M2 Full journey | ✅ | ✅ | 65 pass | 100% | Approve |
| M3 Realism | ✅ | ✅ | 112 pass | 100% | Approve |
| M4 Metrics | ✅ | ✅ | 141 pass | 100% | Approve |
| M5 Replications | ✅ | ✅ | 154 pass | 100% | Approve |
| M6 Scenarios & report | ✅ | ✅ | 179 pass | 100% | Approve |
| M7 Validation | ✅ | ✅ | 197 pass | 100% | Approve |
| M8 Inpatient (opt) | ✅ | ✅ | 32 pass (229 total) | ward 98% / ward_metrics 99% | Approve |
| M9 ML no-show (opt) | ⬜ | — | — | — | — |

**Milestones 1–7 are the real deliverable.** 8–9 are stretch goals.

---

## Status log

Append newest entries at the top. One line per meaningful step.

- _2026-07-21_ — **M8 complete.** code-reviewer verdict **Approve**: the occupancy time-average
  interval integral (the headline risk) verified by an independent hand-trace — iterates ALL
  records, clamps straddlers (`max(bed_start, warmup)`) and past-horizon residents (`min(discharge,
  horizon)`), turned-away/censored contribute 0, bounded ∈[0,1] by construction; turn-away test
  race-free (synchronous `beds.count+len(queue)>=N+K`, no yield between test and decision, confirmed
  by the tight Erlang-B match); determinism + isolation proven (empty `git diff` on all clinic
  modules, 197 M1–M7 tests unaffected). Two LOW notes — applied the `observation_days<=0` fail-fast
  guard to `compute_ward_kpis` (+regression test) so the reusable pure layer self-enforces
  `warmup<horizon`; the private `metrics._aggregate_field` import is an accepted documented reuse
  tradeoff. Suite re-run **229 pass**, ward CLI unchanged. **§7 ext-A finding (30 reps):** occupancy
  0.851±0.010, turn-away 2.9%±0.5%, mean delay 0.267±0.029 d. M8 → ✅.
- _2026-07-21_ — **unit-tester** built the M8 ward validation suite (31 tests across `tests/test_ward.py`, `test_ward_metrics.py`, `test_ward_validation.py`), covering all 10 `§10` design-note rows. Load-bearing occupancy hand-check: a HAND-BUILT `AdmissionRecord` list (straddler admitted pre-warm-up, resident past horizon, turned-away, censored) verifies the interval-overlap integral == 22/30 by hand, plus the bookkeeping invariant and the immediate/delayed/censored delay split. `_erlang_b(N,a)` recursion in-test: `K=0` pure-loss sim over 2500 d (2 seeds) gives turn-away **0.0983 vs analytic ErlangB(20,17.5)=0.0973 (abs 0.0009)**. Warm-up-matters: transient occupancy **[0,20]=0.676 < steady [60,400]=0.822 (lift 0.146)**, proving warm-up deletion removes the empty-start downward bias. Carried-load/Little's-law-for-beds **occupancy·N=16.73 ≈ throughput·E[LOS]=16.97 (rel 0.014)**. Also covered: occupancy bounded ∈[0,1] (baseline+extremes), beds→∞ ⇒ turn-away==0 & delay<1e-9, heavy load ⇒ turn-aways + occupancy>0.9, determinism (same seed ⇒ identical KPIs+records; seeds differ), aggregation (mean==statistics.mean, CI narrows, `[]`⇒ValueError, n==1⇒NaN half-width), config validation (baseline loads; missing/bool/negative fail fast; `warmup>=horizon` cross-field; K=0 & warmup=0 accepted), and purity guards (`ward_metrics` SimPy/global-RNG-free; `ward.py` uses no global `np.random`). Suite: `pytest -q` → **228 passed in ~5 s** (was 197); ward suite **1.07 s** wall (Erlang-B only 0.31 s). Coverage `ward.py` **98%**, `ward_metrics.py` **99%** — the 2 misses are unreachable defensive branches (post-horizon `break`, bookkeeping `ValueError`). No production code changed; **no bugs found** — impl matches theory across every analytic check. M8 tests → done; code review pending.
- _2026-07-21_ — **code-reviewer** reviewed M7 (test-only milestone). Verdict **Approve**: Little's Law is a real cross-check, not a tautology — `L_est` comes from grid-sampled `sample_in_system` (queue-length time series), `lam_W` comes from per-patient `depart-arrival` durations; independently reproduced rel_error 0.0015-0.0063 across seeds 42/7/123/2024, matching the reported ~0.006. The window-contrast test genuinely discriminates (span rel<0.05 vs horizon rel>0.15, both confirmed passing live). Degenerate checks assert exact invariants (num_seen==0 + patients==[] on no-show=1.0; wait<1e-6 on huge psychiatrist count; is_walk_in False + count==0 on walk-ins=0), not just "no exception." Utilisation test correctly asserts near-saturation (>=0.75) rather than a false strict-max claim. Seed/CI/config-fail-fast tests assert the actual §10 intent. No production code changed (mtimes: `tests/test_validation.py` postdates every `src/`/`main.py` edit). Reproduced independently: `pytest -q` -> 197 passed; `pytest --cov=src/clinic_des` -> 100%, 0 missing. M7 -> ✅; progress row updated. **M1-M7 (the PLAN.md real deliverable) are now all ✅ complete.** M8/M9 remain optional stretch goals, not started.
- _2026-07-21_ — **unit-tester** built the M7 validation suite. NEW `tests/test_validation.py`
  (18 tests) is the explicit, documented home for the `PLAN.md §10` checks — CONSOLIDATES the
  scattered ones (util∈[0,1], no-show=1.0, huge-count, determinism, config fail-fast) and ADDS the
  missing **Little's Law (L≈λW) spot-check**, computed TWO independent ways: `L_est` = grid-mean of
  `sample_in_system` (queue-length time series N(t)) vs `λW` = (N/T)·mean_time_in_clinic (per-patient
  durations). **Window T = operating span = max(horizon, makespan)** (NOT horizon): the over-capacity
  day (ρ≈1.4) drains well past 510 min, so only the span window contains every presence interval —
  with span rel_error ≈ 0.001–0.006 across seeds 42/7/123/2024, with horizon it blows up to 0.24–0.41.
  Tolerance `rel < 0.05` (~8× slack over the 5-min-grid Riemann error, still catches a window/formula
  mistake). Also a single-resource psych check (L_consult ≈ λ_consult·W_consult ≈ util×capacity,
  rel<0.05) + a window-contrast test pinning the span choice. **Real numbers (seed 42):** N=77,
  span=720.0, W=130.06, λ=0.1069, λW=13.908, L_est=13.821, **rel_error=0.0063**. §10 findings:
  psychiatrist runs near-saturation (util≥0.75 across 30 seeds, always ≫ reg/triage) but is NOT the
  strict max util — the single pharmacist (~0.89) can edge it, so the test asserts near-saturation, not
  a false "highest" claim. **No production bug found** — every §10 invariant holds; `run_replication`/
  `metrics`/`report` untouched. Suite **179 → 197 pass**; `pytest --cov=src/clinic_des` = **100%**. M7
  Test boxes ticked, header → 🟡. Next: **code-reviewer** confirms → M7 ✅ + progress row.
- _2026-07-21_ — **M6 complete.** code-reviewer verdict **Approve**: CRN determinism (same seed ⇒
  byte-identical aggregates), each scenario config diffs baseline by only its lever (overbooking
  last slot_time 490, staggered 475, both <510 ⇒ load lands in-day not after_close), queue
  derivation mirrors `_psychiatrist_waits`, headless Agg + `plt.close`, `scenarios.py`
  matplotlib-free, single-config path unchanged. One MEDIUM — `report.md` footer hardcoded
  `--reps 30 --seed 42` regardless of the actual run — **fixed** (`build_report_markdown` now uses
  `comparison.reps`/`comparison.seed`); suite re-run green (179), report regenerated at 30 reps.
  **§8 finding (30 reps):** add_psychiatrist (39.3±8.8) is the only lever whose 95% CI clears
  baseline (128.4±14.3); low_noshow/overbooking are statistically higher; staggered overlaps. M6
  → ✅. Next: **architect** (or streamlined) designs M7 (validation: Little's Law, degenerate suite).
- _2026-07-21_ — **unit-tester** added M6 test coverage. NEW `tests/test_scenarios.py` (7 tests:
  each of the 5 `§8` configs loads + `run_replication` returns the 9-key dict with `num_seen>0`;
  `run_scenarios` → 5 ordered `ScenarioResult`s each with an `AggregatedKPIs`, reps/seed recorded;
  same-seed sweep determinism; `run_scenario` reproducible per its explicit seed + different seeds
  diverge — CRN; `scenarios.py` imports no matplotlib) + NEW `tests/test_report.py` (18 tests:
  `summary_rows`/`write_summary_csv` shape = 5 rows × `1+3·13=40` cols + NaN→''; `make_time_grid`
  spacing/default/ValueError; `sample_in_system` + `sample_psychiatrist_queue` on hand-built
  records incl. triage-skipper + never-seen exclusion; `build_report_markdown` names+links +
  degenerate n/a branches; 4 `plot_*` + `write_report` headless smoke tests into `tmp_path`).
  Shared session-scoped `scenario_comparison` (reps=2) fixture in `conftest.py`. Suite **154 → 179
  green**; `pytest --cov=src/clinic_des` = **100%** (scenarios.py + report.py both 100%). No bugs
  found — signatures, CSV shape, queue counts, determinism, and headless plotting all correct.
- _2026-07-21_ — **developer** implemented M6 (scenarios & report) exactly per the architect
  blueprint. NEW `src/clinic_des/scenarios.py` (IO-free, no matplotlib): `DEFAULT_SCENARIO_SPECS`
  (5 §8 specs in order), frozen `Scenario`/`ScenarioResult`/`ComparisonResult`, injected-`loader`
  `load_scenarios`, `run_scenario` (`SeedSequence(seed).spawn(reps)` per scenario → CRN, seed
  passed explicitly) + `run_scenarios`. NEW `src/clinic_des/report.py` (Agg backend set before
  pyplot; `QUEUE_GRID_STEP_MINUTES=5.0`): pure helpers `summary_rows`/`write_summary_csv`/
  `make_time_grid`/`sample_in_system`/`sample_psychiatrist_queue`/`build_report_markdown` +
  4 `plot_*` (each `plt.close`) + `write_report`. 4 NEW scenario configs (full baseline copies,
  one lever each: psych 3→4; no-show 0.20→0.10; slots 96→106 & cadence 16→14; slots_per_round
  3→1 & cadence 16→5). `requirements.txt += matplotlib` (installed 3.10.9). `main.py`: added
  `--scenarios`/`--seed`/`--report-dir`, `--config` now in a required mutually-exclusive group
  (neither/both ⇒ exit 2); single-config path unchanged. **clinic.py/metrics.py/entities.py/
  distributions.py untouched.** Verified: all 5 configs load + run 1 rep (num_seen>0,
  after_close=0; overbooking last slot=490, staggered=475, both <510); `--scenarios --reps 5`
  exit 0 writes report.md + reports/summary.csv (header + 5 rows) + 4 PNGs; report.md/summary.csv
  byte-identical across two runs; single-config `--reps 1` (KPI block) and `--reps 5` (CI block)
  unchanged; `grep matplotlib scenarios.py` → 0 matches. **§8 finding (reps=5, seed 42):**
  add_psychiatrist wins decisively (37.0 ± 17.6 min vs baseline 131.9 ± 48.4 — the only scenario
  whose CI clears baseline), while low_noshow (170.4 ± 45.3) and overbooking (160.0 ± 38.1)
  *raise* the mean wait (more patients through the same ρ≈1.4 bottleneck, seen/day 84.6→94.2/93.4)
  and staggered barely moves it (142.7 ± 53.5, CIs overlap baseline) — the predicted trade-off,
  not a bug. **Suite: 154 pass** (regression clean). Next: **unit-tester** + **code-reviewer**.

- _2026-07-21_ — **M5 complete.** unit-tester + code-reviewer verdict **Approve, 0 findings**
  (CRITICAL/HIGH/MEDIUM/LOW all 0). Added `tests/test_aggregate.py` (13 tests) covering the M5
  validation rows: mean is over REPLICATIONS not patients (== `statistics.mean` of per-rep
  values), CI half-width == `t(0.975, n-1)·s/√n` with sample std ddof=1 (explicit ddof=0 and
  0.95-quantile counter-tests), CI narrows (half_width 80 reps < 10 reps, real spawned seeds),
  same top-level seed ⇒ identical aggregate, n==1 ⇒ half_width NaN / low==high==mean, NaN reps
  dropped (n = valid count, mean not biased toward 0) incl. all-NaN ⇒ NaN, empty list ⇒
  ValueError, counts aggregated as per-day means. Verified statistically: ddof=1 + df=n-1 +
  0.975 upper quantile all correct; mean genuinely over reps (not per-patient pooling); NaN
  handling drops-not-zeroes; `metrics.py` pure (no simpy / global np.random); scipy in
  requirements + venv. `--reps 30` prints sensible CI block (psych wait 128.4 ± 14.3 min,
  n=30). No production changes needed. Suite **154 pass** (141 + 13), metrics.py + all modules
  **100% cov**. M5 → ✅. Next: **architect** designs M6 (scenarios/report reusing `aggregate_kpis`).

- _2026-07-21_ — **M4 complete.** code-reviewer verdict **Approve, 0 findings** (CRITICAL/HIGH/
  MEDIUM/LOW all 0). Empirically verified: utilisation ∈ [0,1] via `span = max(horizon, makespan)`
  (raw psych ratio 0.88 ≤ 1, clamp defensive-only; the rejected fixed-horizon denominator would
  give 1.24), correct per-resource busy-time attribution, service-level denominator = seen only,
  huge-count ⇒ mean/p90 wait < 1e-6, empty day → NaN averages + 0.0 utils no crash, `metrics.py`
  pure (no simpy / global np.random), `run_replication` behaviourally unchanged (M3 suite still
  112). No production changes needed. Suite 141 pass, metrics.py 100% cov. M4 → ✅. Next:
  **architect** designs M5 (replications + 95% CIs, reusing `KPIs`/`compute_kpis`).

- _2026-07-21_ — **unit-tester** added `tests/test_metrics.py` (29 tests, purely
  additive — `run_replication` unchanged, no fixture migration). Covers all six pure
  helpers on hand-built `Patient` lists (`percentile` vs numpy-linear + empty/single;
  `_busy_minutes` skipper-exclusion 7+10 / 10+10; `_utilisation` span/capacity-0 + clamp;
  `_operating_span` horizon/makespan/drain-tail; `_times_in_clinic`; `_service_level`
  fraction across the 30-min boundary = 0.5), a field-by-field `compute_kpis` correctness
  test on a synthetic 3-record run dict (mean 33.67 / p90 59.2 waits, util psych 0.275 /
  reg 0.0325 / triage 0.085 / pharmacy 0.10, service level 1/3, counts passthrough), plus
  real-pipeline integration checks: every `util_* ∈ [0,1]` on overload baseline AND a
  20-psychiatrist under-loaded config; raw pre-clamp psych util ≤ 1 and == the manual
  busy/(cap×span) (proves the span denominator, not the clamp, bounds it); huge
  `psychiatrist.count=100` ⇒ mean & p90 wait < 1e-6; empty day (no-show 1.0 + walk-ins 0)
  ⇒ num_seen 0, NaN averages/service-level, all utils 0.0, no exception; waits ≥ 0 &
  p90 ≥ mean ≥ 0; `compute_kpis` determinism (dataclass equality). **Suite: 141 pass
  (112 M3 + 29 new), 100% coverage** (`metrics.py` 61/61 stmts). No bugs found — all M4
  invariants hold. M4 Test boxes ticked. Next: **code-reviewer**.
- _2026-07-21_ — **M3 complete.** code-reviewer verdict **Approve**: every M3 risk verified
  empirically — priority discipline (scheduled beat walk-ins at the `PriorityResource`),
  no-show accounting invariant holds exactly (96 = 23+0+(77−4)), wait redefinition handles
  triage-skippers (0 negative waits), punctuality clamp never < DOOR_OPEN, `sample_normal`
  recovers mean 0.02 / sd 8.0 with negatives present, reproducible (identical waits + all 9
  counts), 0 timestamp-monotonicity violations, all 4 pools idle at drain. One LOW (stale
  `main.py` M1-era docstring) fixed post-review; suite re-run green (112 pass, 100% cov),
  `--reps 1` unchanged. High baseline wait (~155 min, ρ≈1.4) is the documented PLAN §3
  over-capacity, not a defect. M3 → ✅. Next: **architect** designs M4 (metrics/KPIs).
- _2026-07-21_ — **unit-tester** migrated the stale M2 test suite to the M3 schema/API
  and added the M3 validation tests. **PART A (fixture/API migration, no assertions
  weakened):** `conftest.baseline_config` rebuilt to the full M3 schema
  (`psychiatrist.consult.{new,followup}.{mean,sd}`, `schedule:`, `walk_ins.rate_per_day`,
  `triage.followup_probability`; dropped `mean_consult_minutes`/`consult_sd_minutes`/
  `arrivals`); `test_config` rewritten to build one valid base dict mutated per probe —
  missing-section moved off the gone `arrivals` to `walk_ins`, missing-field probes the
  new `triage.followup_probability`, the float-accepting test targets
  `schedule.slot_cadence_minutes`/`walk_ins.rate_per_day`, non-integer coverage extended
  to `schedule.num_slots`/`schedule.slots_per_round`, plus new probability-range and
  `rate_per_day` (0 legal / negative+bool rejected) checks; `test_clinic` relaxed to the
  9-key contract, monotonicity made None-safe for triage-skippers (`reg_end ≤
  consult_start` when triage skipped), determinism now asserts identical **waits AND
  counts**, magnitudes replaced by bounds/invariants; `test_entities` extended for the
  three M3 fields (`type=="new"`, `scheduled_time is None`, `is_walk_in is False`).
  **PART B (new M3 tests):** `sample_normal` mean/sd recovery + negatives + `sd<=0`
  reject + zero-mean + determinism; no-show p=1.0 ⇒ `no_shows==scheduled==num_slots`,
  `seen==0`, `patients==[]` (+ companion: walk-ins present ⇒ `seen==walk_ins`, all
  records walk-ins); deterministic **walk-in yields to scheduled** priority test (bare
  `PriorityResource(cap=1)`, walk-in queued first, scheduled granted first);
  `build_schedule` 20k-slot mix (P(new)≈0.25, P(no_show)≈0.20 ±0.02) + never `arrival <
  DOOR_OPEN`; accounting invariant `scheduled == no_shows + arrived_after_close + (seen −
  walk_ins)`; M3-baseline determinism; monotonicity across triage-skippers + walk-ins
  (asserts both triage paths fire). **Result: 112 pass, 0 fail, 100% coverage on
  `src/clinic_des`** (clinic 116, distributions 30, entities 18 — all lines hit; the
  defensive `_psychiatrist_waits` skip on a never-seen record covered by a focused
  white-box test). No production bug surfaced — every red was a stale M2 fixture/API
  reference. CLI still runs (`--reps 1`: mean_wait=155.13, seen=82/96, no_shows=18,
  walk_ins=4). M3 Test boxes ticked. Next: **code-reviewer**.
- _2026-07-21_ — **M2 complete.** code-reviewer verdict **Approve**: lognormal
  parameterisation empirically verified (50k draws → mean 19.94 / sd 6.98), no resource
  leak on the pharmacy-skip path (all four pools idle at drain), reproducible,
  backward-compat contract intact. Two LOW notes; the recurring generator return-type
  annotation note was applied post-review (`_visit`/`patient`/`arrival_generator` →
  `Generator[simpy.events.Event, None, …]`), suite re-run green (65 pass, 100% cov),
  `--reps 1` unchanged (1.89 min, n=42). M2 → ✅. Next: **architect** designs M3 (realism).
- _2026-07-21_ — **unit-tester** repaired the stale M1 fixtures against the grown
  M2 schema and added the M2 validation tests. **PART A (fixture repair, no
  assertions weakened):** `conftest.baseline_config` grown to the full four-stage
  schema (registration/triage/pharmacy sections + `psychiatrist.consult_sd_minutes`);
  three `test_config` inline YAMLs given all now-required fields *except* the one each
  test deliberately probes (`missing_section` still omits only `arrivals`;
  `rejects_non_integer_count_fields[*num_replications]` keeps only the probed count
  bad; `accepts_float_for_rate_and_time_fields` now loads a complete config);
  `test_run_replication_returns_expected_keys` relaxed to a superset check + exact
  4-key set incl. `"patients"`. **PART B (new M2 tests):** distributions —
  triangular bounds/bad-params/determinism, lognormal >0/reject mean&sd<=0/**50k
  real-space (20,7) recovery (mean rel≤4%, sd rel≤8%)**/determinism, bernoulli
  freq≈p/reject p∉[0,1]/determinism; `test_entities.py` — Patient constructs with
  id/arrival_time, all stage timestamps default None; clinic — 4-key return,
  per-patient monotonic timestamps (arrival≤reg≤triage≤consult≤depart), pharmacy
  all-or-nothing branch bracketed by consult_end/depart, non-negative waits,
  ~pharmacy-skip fraction in (5%,55%), per-patient timestamp determinism for same
  seed. **Result: 65 pass, 0 fail, 100% coverage on `src/clinic_des`** (clinic 56,
  distributions 26, entities 15, all lines hit). No production bug surfaced — all 12
  original reds were purely stale M1 fixtures. M2 Test boxes ticked. Next:
  **code-reviewer**.
- _2026-07-21_ — **developer** implemented M2 (full journey) exactly per the
  architect blueprint: NEW `entities.py` (mutable `Patient` + 8 stage timestamps +
  depart), `distributions.py` +`sample_triangular`/`sample_lognormal`(real-space
  mean/sd → mu/sigma conversion)/`sample_bernoulli`, grown `config/baseline.yaml`
  (registration/triage/pharmacy sections + `consult_sd_minutes`,
  `needs_pharmacy_probability: 0.70`), `main.py` extended validators
  (`_REQUIRED_FIELDS`/`_INTEGER_FIELDS` + new `_PROBABILITY_FIELDS`), `clinic.py`
  rewritten (frozen `Resources`, `_visit` helper, 4-stage `patient` with pharmacy
  Bernoulli branch, ids + `Patient` records, `run_replication` derives waits =
  `consult_start − triage_end` and adds `"patients"` key). Verified: `--reps 1`
  exit 0 (mean_wait=1.89, n=42); same seed ⇒ identical; `--reps 3` independent +
  mean-of-means; lognormal 50k-draw recovery mean=20.01, sd=7.01; timestamps
  monotonic (0 violations), pharmacy skipped ~25.6%, no bare global `np.random.*`.
  **Test status: 19 pass / 12 fail — ALL 12 are stale M1-fixture failures, not
  code bugs.** The M2 blueprint (a) adds newly-*required* config fields/sections
  and (b) mandates an additive `"patients"` return key; the M1 tests were written
  against the M1 schema, so they break mechanically. Developer did NOT modify
  tests (unit-tester's job). **unit-tester TODO for green:** add M2 sections
  (`registration`/`triage`/`pharmacy` + `psychiatrist.consult_sd_minutes`) to the
  `baseline_config` conftest fixture; add the same new required fields to
  test_config's inline YAML in `test_load_config_raises_value_error_for_missing_section`,
  `test_load_config_rejects_non_integer_count_fields[*num_replications]`, and
  `test_load_config_accepts_float_for_rate_and_time_fields`; relax
  `test_run_replication_returns_expected_keys` from `set(result) == {3 keys}` to a
  superset check (result now also carries `"patients"`). Next: **unit-tester** +
  **code-reviewer**.
- _2026-07-21_ — **M1 complete.** **unit-tester** added `tests/` (conftest + pytest.ini +
  3 test modules) → 24 pass, 100% coverage, no bugs. **code-reviewer** verdict Warn: one
  HIGH — `_validate_config` accepted float/bool for `count` & `num_replications`
  (`num_replications: 30.0` → raw numpy traceback; `count: 3.5` → silent fractional server
  capacity). Fixed via `_INTEGER_FIELDS` integer-and-not-bool check + 7 regression tests
  (now 31 pass, 100% cov). Both bad configs now fail fast with clear messages. M1 → ✅.
  Next: **architect** designs M2 (full journey) when requested.
- _2026-07-21_ — **developer** implemented M1 skeleton exactly per the blueprint:
  `config/baseline.yaml`, `src/clinic_des/__init__.py`, `distributions.py`
  (`sample_exponential`), `clinic.py` (`patient`/`arrival_generator`/`run_replication`),
  `main.py` (argparse `--config`/`--reps`, `SeedSequence.spawn` per-rep seeding).
  Added `.venv` + `requirements.txt`. Verified: `--reps 1` exits 0, mean_wait=2.39 min
  (n=54); identical output across two same-seed runs; `--reps 3` gives independent reps +
  mean-of-means; no global `np.random.*` calls in `src/`. Next: **unit-tester** +
  **code-reviewer**.
- _2026-07-21_ — build_plan.md and `.claude/agents/` (architect, developer, unit-tester,
  code-reviewer) created. No source code yet. Next: **architect** designs M1 skeleton.

---

## Milestone design notes

_The architect fills this in per milestone before the developer starts — interfaces,
dataclass fields, function signatures, config schema, risks. Kept here so design and
progress live in one place._

### M1 design notes

**Goal.** Prove the event loop runs end to end: Poisson arrivals → queue for one
psychiatrist resource → seize / hold(service) / release → record wait → print mean wait.
Seeded and reproducible. Everything else (full journey, patient types, metrics module,
CIs, scenarios) is deferred. M1 is a skeleton, not the model.

#### Module map (exactly 5 files — nothing more)

| File | M1 responsibility | Deferred to |
|---|---|---|
| `config/baseline.yaml` | Only the handful of fields M1 reads (below). Grows every milestone. | M2+ |
| `src/clinic_des/__init__.py` | Empty package marker (may hold `__version__ = "0.1.0"`). | — |
| `src/clinic_des/distributions.py` | One pure, seedable helper: `sample_exponential`. | triangular/lognormal/normal → M2 |
| `src/clinic_des/clinic.py` | SimPy model: `patient` process, `arrival_generator`, `run_replication`. Single `simpy.Resource` psychiatrist pool. | full journey (reg/triage/pharmacy) → M2 |
| `main.py` | CLI: parse args, load YAML, thread seed into `Generator`(s), run reps, print mean wait. | scenario runner → M6 |

**Explicitly NOT created in M1 (YAGNI):**
- `entities.py` — deferred to **M2**. M1 has no per-step timestamps to justify a
  `Patient` dataclass; wait is a single `float` captured in `clinic.py`.
- `metrics.py` — deferred to **M4**. M1's only metric is `mean(waits)`, computed inline.
- No `config.py` loader yet — M1 loads YAML directly in `main.py` (one `yaml.safe_load`).

#### Config schema — `config/baseline.yaml` (M1 subset only)

```yaml
# baseline.yaml — M1 skeleton subset. Fields WILL be added in later milestones.
psychiatrist:
  count: 3                    # single resource POOL; capacity of the simpy.Resource
  mean_consult_minutes: 20    # M1 uses one exponential mean (lognormal by type → M2)
arrivals:
  rate_per_hour: 6            # Poisson arrival process rate (patients/hour)
run:
  horizon_minutes: 510        # 08:30–17:00 = 8.5h = 510 min; doors close, then drain
  num_replications: 1         # CLI --reps overrides; multi-rep CIs are M5
  seed: 42                    # single top-level seed → reproducible run
```

Offered load = `rate_per_hour * mean_consult/60` = `6 * 20/60` = 2.0 erlang over 3 servers
→ utilisation ≈ 0.67. Deliberately stable so the queue stays bounded and `mean_wait` is
finite, small, and positive. Keep it stable; do not tune it hot.

#### Interfaces & signatures

`distributions.py`
```python
def sample_exponential(rng: np.random.Generator, mean: float) -> float:
    """One exponential variate (minutes). Pure — randomness from passed-in rng.
    Raises ValueError if mean <= 0. Return value always > 0."""
```
Poisson arrivals = exponential inter-arrival times (`mean = 60.0 / rate_per_hour`);
service time reuses the helper with `mean = mean_consult_minutes`.

`clinic.py`
```python
def patient(env, psychiatrist, rng, mean_consult_minutes, waits):
    """Stamp arrival; request psychiatrist (queue if busy); on seize record
    wait = env.now - arrival into waits; hold service; release (with-context)."""

def arrival_generator(env, psychiatrist, rng, config, waits):
    """Poisson source: loop yielding exponential inter-arrival timeouts, spawn
    env.process(patient(...)); stop spawning once env.now >= horizon_minutes."""

def run_replication(config: dict, rng: np.random.Generator) -> dict:
    """One Environment + one Resource(capacity=count); run to completion.
    Returns {"mean_wait": float, "num_seen": int, "waits": list[float]}."""
```

`main.py`
```python
def load_config(path: str) -> dict:              # yaml.safe_load + minimal checks
def main(argv: list[str] | None = None) -> int   # CLI entry, returns exit code
# CLI: python main.py --config config/baseline.yaml --reps 1
#   --config (required), --reps (optional, overrides run.num_replications)
# Prints per rep: "rep {i}: mean_wait={x:.2f} min (n={num_seen})"
# reps>1 also prints mean-of-means (proper CIs are M5).
```

#### Seed threading (reproducibility by construction — no global np.random)

1. Read `config["run"]["seed"]`.
2. `ss = np.random.SeedSequence(seed)`.
3. `children = ss.spawn(reps)`; each rep gets `rng = np.random.default_rng(children[i])`.
4. That `rng` passes explicitly into `run_replication → arrival_generator → patient`;
   every `sample_exponential` draws from it. Nothing touches `np.random.*` module state.

Same seed ⇒ byte-identical `waits`; reps independent via `spawn`. This is the seam M5
reuses for N-replication CIs — build it now, retrofitting reproducibility is expensive.

#### Data flow (M1)

```
baseline.yaml → config dict
seed → SeedSequence.spawn → rng (one per replication)
run_replication: Environment + Resource(psychiatrist, capacity=count)
arrival_generator: loop { yield timeout(Exp(60/rate)); env.process(patient) } until doors close
patient: t0=env.now → request() [queue if busy] → wait=env.now−t0 → waits.append → timeout(Exp(consult)) → release
env.run(): drains all events; sim ends empty (terminating)
mean_wait = float(np.mean(waits)) → stdout
```

Termination: arrival_generator stops at `horizon_minutes` (doors close), then `env.run()`
(no `until`) drains the queue so in-flight patients finish — a true terminating run that
ends empty. M2 keeps the same doors-close-then-drain semantics.

#### Build order (each step independently runnable)

1. `config/baseline.yaml` — write schema; verify it parses.
2. `src/clinic_des/__init__.py` — empty (optional `__version__`); confirm importable.
3. `distributions.py` — `sample_exponential`; seeded draw deterministic & positive; rejects `mean<=0`.
4. `clinic.py` — `patient` → `arrival_generator` → `run_replication`; smoke-test the dict.
5. `main.py` — `load_config`, args, seed spawn loop, print mean wait.
6. End-to-end: `python main.py --config config/baseline.yaml --reps 1` prints finite,
   non-negative mean wait with `num_seen > 0`. Run twice; outputs identical.

#### Risks & trade-offs

- **Exponential service, not lognormal-by-type.** M1 simplification → clean M/M/c,
  analytically checkable, always non-negative. §6 lognormal/triangular land in M2.
- **No `Patient` dataclass / no `metrics.py` yet.** Wait is a plain `float` in a list;
  dataclass in M2 (multiple timestamps), metrics module in M4 (real KPIs). KISS/YAGNI.
- **Empty `waits` edge case.** `np.mean([])` is `nan`; `run_replication` returns
  `mean_wait=0.0` with `num_seen=0`; M1 asserts `num_seen > 0` for baseline so it can't
  silently pass.
- **Unstable config (load ≥ capacity)** grows the queue all day. Baseline util ≈ 0.67
  stays stable; YAML note warns against saturating it.
- **`--reps>1`** prints mean-of-means only — placeholder; proper 95% CIs are M5, reusing
  the same `SeedSequence.spawn` streams (no rework).

#### How M1 is validated (maps to the M1 board rows)

- **Runs end to end:** CLI exits 0 and prints a mean wait.
- **Mean wait finite & ≥ 0:** assert `math.isfinite(mean_wait)`, `mean_wait >= 0`,
  `num_seen > 0` for baseline.
- **Seeded reproducibility:** two `run_replication` calls with `default_rng(same_seed)`
  give identical `waits`; different seeds differ. No global `np.random` in `src/`
  (grep-checkable).

### M2 design notes

**Goal.** Extend the M1 skeleton from a single psychiatrist resource into the full
four-stage journey from `PLAN.md §4`: **registration clerk → triage nurse → psychiatrist
consult → pharmacy (branch)**, each a seize / hold(service) / release, using the `§6`
distributions (triangular for registration/triage/pharmacy, lognormal for consult).
Introduce the `Patient` dataclass carrying per-step timestamps. Arrivals stay the M1
Poisson process; patient **types**, scheduled slots, punctuality noise, walk-ins, and
no-shows are **all deferred to M3**. Metrics module, full KPI set, and CIs are **M4/M5**.

#### Scope decisions locked for M2 (do not re-litigate)

| Question | Decision for M2 | Deferred to |
|---|---|---|
| Patient types (new/follow-up mix) | **None.** One homogeneous patient. | M3 (25/75 mix) |
| Consult distribution | **Single lognormal**, real-space mean 20, sd 7. Reuses `psychiatrist.mean_consult_minutes` as the mean; adds `consult_sd_minutes`. | M3 splits by type |
| Triage routing | **Everyone triaged.** | M3 (40%-of-follow-ups toggle) |
| Pharmacy branch (`J{Needs medication?}`) | **Included in M2** as a Bernoulli branch, `needs_pharmacy_probability: 0.70`. | prob varies in M3 |
| Arrivals | **Unchanged M1 Poisson.** | M3 (schedule+noise+walk-ins+no-shows) |
| Return-dict contract | **Backward compatible**: keep `{"mean_wait","num_seen","waits"}` (psychiatrist wait), **add** `"patients"`. M1 tests stay green. | — |

Pharmacy branch is built now (not M3) because it lives in the `§4` core flow, it is the one
place the "release on the skip path" correctness risk lives, and it is a cheap
config-driven Bernoulli.

#### Module map

| File | M2 change |
|---|---|
| `src/clinic_des/entities.py` | **NEW.** `Patient` dataclass: `id`, `arrival_time`, 8 stage timestamps + `depart_time`. |
| `src/clinic_des/distributions.py` | **ADD** `sample_triangular`, `sample_lognormal`, `sample_bernoulli`. Keep `sample_exponential`. |
| `src/clinic_des/clinic.py` | **REWRITE** `patient` (thread `Patient` through 4 stages); `arrival_generator` (ids+records); `run_replication` (4 pools, derive waits/patients). |
| `config/baseline.yaml` | **GROW** additively: `registration`, `triage`, `pharmacy` sections + `psychiatrist.consult_sd_minutes`. |
| `main.py` | **EXTEND** `_REQUIRED_FIELDS`/`_INTEGER_FIELDS`; add `_PROBABILITY_FIELDS`. |

`metrics.py`/`scenarios.py`/`report.py` still not created (M4/M6).

#### Interfaces

`entities.py`
```python
@dataclass  # mutable on purpose: a DES entity stamped progressively as it flows
class Patient:
    id: int
    arrival_time: float
    reg_start: float | None = None; reg_end: float | None = None
    triage_start: float | None = None; triage_end: float | None = None
    consult_start: float | None = None; consult_end: float | None = None
    pharmacy_start: float | None = None; pharmacy_end: float | None = None  # None if skipped
    depart_time: float | None = None
```
Deliberate exception to the immutability default: mutation is confined to the single owning
`patient()` process (never shared). Skipped-pharmacy patients keep `pharmacy_*` = None — the
audit trail of the branch; M4 metrics must treat None as "did not visit", not zero.

`distributions.py` (additions — pure, randomness only from `rng`)
```python
def sample_triangular(rng, low, mode, high) -> float:   # ∈ [low, high]; ValueError unless low<=mode<=high, low<high
def sample_lognormal(rng, mean, sd) -> float:            # REAL-SPACE mean/sd (minutes); converts internally; >0
def sample_bernoulli(rng, p) -> bool:                    # True w.p. p; ValueError unless 0<=p<=1
```
**Lognormal parameterisation — the #1 M2 risk.** numpy's `rng.lognormal(mean, sigma)` takes
the *underlying normal's* mean/sigma, NOT the lognormal's. `§6` gives real-space minutes, so
convert:
```
cv2   = (sd / mean) ** 2
sigma = sqrt(log(1 + cv2))
mu    = log(mean) - 0.5 * log(1 + cv2)
return float(rng.lognormal(mean=mu, sigma=sigma))
```
For (mean 20, sd 7): `sigma≈0.3399`, `mu≈2.938`. MANDATORY test: 50k draws recover mean≈20
(±3%) and sd≈7 (±5%). Passing (20,7) straight to numpy explodes the mean silently.

`clinic.py`
```python
@dataclass(frozen=True)
class Resources:  # immutable container
    registration: simpy.Resource; triage: simpy.Resource
    psychiatrist: simpy.Resource; pharmacy: simpy.Resource

def _visit(env, resource, rng, sampler):
    """queue→seize→hold(sampler(rng) drawn at service start)→release (with-context).
    Returns (start, end)."""

def patient(env, patient_id, resources, rng, config, records):
    """Patient(id, arrival_time=env.now); yield from _visit for reg→triage→consult,
    stamping pairs; if sample_bernoulli(rng, p): visit pharmacy & stamp, else leave None;
    depart_time=env.now; records.append(p)."""

def run_replication(config, rng) -> dict:
    """4 Resource pools from config counts. Derive:
       waits = [p.consult_start - p.triage_end for p in records if p.consult_start is not None]
       return {"mean_wait", "num_seen"=len(waits), "waits", "patients"=records}."""
```
`mean_wait` keeps its M1 meaning = **psychiatrist wait** = `consult_start − triage_end`;
`num_seen` = patients who reached the psychiatrist. Three M1 keys unchanged → M1 tests green;
`"patients"` is additive. `waits` now *derived* from records (single source of truth).

#### Config schema (additive)

```yaml
psychiatrist:
  count: 3
  mean_consult_minutes: 20      # NOW the lognormal MEAN (was exponential mean in M1)
  consult_sd_minutes: 7         # NEW lognormal SD (single consult dist for M2)
registration:
  count: 2
  service_minutes: {min: 2, mode: 4, max: 7}      # Triangular §6
triage:
  count: 2
  service_minutes: {min: 4, mode: 7, max: 12}     # Triangular §6
pharmacy:
  count: 1
  needs_pharmacy_probability: 0.70
  service_minutes: {min: 5, mode: 10, max: 20}    # Triangular §6
arrivals:
  rate_per_hour: 6
run:
  horizon_minutes: 510
  num_replications: 1
  seed: 42
```
Reuses `mean_consult_minutes` as the lognormal mean so M1's field check stays valid; only
`consult_sd_minutes` is genuinely new. Load stays bounded (psych util ≈ 0.67, pharmacy ≈ 0.82,
reg ≈ 0.22, triage ≈ 0.38) — nothing saturates.

**`main.py` validation additions:** `_REQUIRED_FIELDS` += `consult_sd_minutes`,
`registration.count`, `triage.count`, `pharmacy.count`, `pharmacy.needs_pharmacy_probability`;
`_INTEGER_FIELDS` += the three new counts (positive-int, bool-rejecting); new
`_PROBABILITY_FIELDS = {(pharmacy, needs_pharmacy_probability)}` validated in `[0,1]`. The
nested `service_minutes` triples are left to `sample_triangular`'s own `ValueError` (nested
validation is M4 cleanup — documented, deliberate).

#### Build order (each step runnable/testable)

1. `distributions.py` — add 3 samplers; unit-test in isolation (bounds, determinism,
   lognormal mean/sd recovery) before touching SimPy.
2. `entities.py` — `Patient` dataclass; defaults None.
3. `config/baseline.yaml` — add sections; confirm parses.
4. `main.py` — extend validators; grown baseline loads, bad count/probability fails fast.
5. `clinic.py` — `Resources`, `_visit`, rewrite `patient`/`arrival_generator`/`run_replication`.
6. End-to-end: CLI exits 0, one day completes, finite `mean_wait`, `num_seen>0`; run twice → identical.

#### Risks & trade-offs

- **Lognormal parameterisation (highest).** Use the mu/sigma conversion + empirical recovery test.
- **Release on every path incl. pharmacy-skip.** Every `_visit` uses `with request()`; validate
  all pools idle at drain and `pharmacy_start is None` ≈ 30% of patients.
- **Keeping M1 tests green.** Three original keys keep exact meaning; `waits` derived from records.
- **Mutable `Patient`** — deliberate DES-entity exception, mutation local to one process.
- **Rng-draw ordering vs M1/M3** — more stages ⇒ different stream than M1; reproducibility is
  *within* M2 (same seed ⇒ same output), which the tests assert.

#### How M2 is validated (maps to M2 board rows)

- **Distribution bounds:** triangular ∈ [low,high] & rejects bad params; lognormal >0 & rejects
  mean/sd<=0 & recovers (20,7); bernoulli freq ≈ p & rejects p∉[0,1].
- **Seeded reproducibility:** identical `waits` + per-`Patient` timestamps across same-seed runs;
  differ across seeds; no global `np.random` in `src/`.
- **Timestamps monotonic:** `arrival ≤ reg_start ≤ reg_end ≤ triage_start ≤ triage_end ≤
  consult_start ≤ consult_end ≤ (pharmacy_start ≤ pharmacy_end ≤)? depart`; pharmacy pair both
  None or both set with `consult_end ≤ pharmacy_start`.
- **Full-path run completes:** CLI exits 0, `num_seen>0`, `mean_wait` finite ≥0, all four pools
  idle at sim end.

### M3 design notes

**Goal.** Turn the M2 four-stage journey into a *realistic* one operating day (`PLAN.md §3/§4/§6`):
two **patient types** (new 25% / follow-up 75%) with type-split consult durations; **96 scheduled
slots** with per-arrival **punctuality noise**; **walk-ins** (Poisson ~6/day) that **yield to
scheduled patients** at the psychiatrist via a priority queue; **20% no-shows** that never arrive;
and **triage branching** (new always triaged, follow-ups only ~40%). The M2 Poisson arrival model is
**replaced** for scheduled patients. Metrics/KPIs (M4), replications+CIs (M5), scenarios/report (M6)
remain deferred. M3 still just prints a basic summary — extended with scheduled/no-show/walk-in/seen.

#### Scope decisions locked for M3

| Question | Decision for M3 |
|---|---|
| Patient types | Two: `"new"`/`"follow-up"`, 25/75 via `schedule.new_patient_probability`. |
| Consult distribution | **Splits by type** — new: lognormal mean 50/sd 15; follow-up: mean 20/sd 7. M2's single `mean_consult_minutes`/`consult_sd_minutes` are **removed/superseded**. |
| Scheduled arrivals | 96 slots, `slots_per_round` per round at `slot_cadence_minutes` spacing, arrival = `slot_time + Normal(0, punctuality_sd)` clamped to door-open. **Replaces M2 Poisson** for scheduled. |
| Walk-ins | Poisson, `walk_ins.rate_per_day` (mean interarrival = `horizon/rate_per_day`); type via 25/75; **lower psychiatrist priority**. `rate_per_day: 0` disables. |
| No-shows | 20% Bernoulli at schedule-build time; a no-show is **never spawned** (no `Patient` record). Counted from schedule. |
| Priority discipline | **Psychiatrist only** → `simpy.PriorityResource` (non-preemptive). Reg/triage/pharmacy stay plain `Resource`. |
| Triage routing | new → always triage; follow-up → triage w.p. `triage.followup_probability` (0.40), else skip to psychiatrist. |
| Psychiatrist-wait anchor | Redefined: `consult_start − (triage_end if triaged else reg_end)`. |
| Return-dict | **Additive**: keep 4 M2 keys, add `scheduled`, `no_shows`, `arrived_after_close`, `walk_ins`, `seen`. |

**Non-preemptive** (queue reordering, not ejection mid-consult — `§9` says walk-ins *yield to*, not
*are preempted by*). **Psychiatrist-only** priority: it's the scarce bottleneck; reg/triage are lightly
loaded so priority there is YAGNI for M3.

#### Module map

| File | M3 change |
|---|---|
| `distributions.py` | **ADD** `sample_normal(rng, mean, sd)` (may be negative; `sd>0`). |
| `entities.py` | **APPEND** to `Patient`: `type="new"`, `scheduled_time=None`, `is_walk_in=False`. NOT `is_no_show` (no-shows never become records — flag lives on `ScheduledSlot`). |
| `clinic.py` | **MAJOR.** `ScheduledSlot` + `build_schedule`; psychiatrist → `PriorityResource`; priority constants; `_visit` gains optional `priority`; `patient()` gains type-based consult + triage branch + priority; `arrival_generator` **replaced** by `scheduled_arrival_process` + `walk_in_generator`; `run_replication` new counts + redefined wait. |
| `config/baseline.yaml` | **MIGRATE**: drop `psychiatrist.mean_consult_minutes`/`consult_sd_minutes` and `arrivals:`; add `psychiatrist.consult`, `schedule:`, `walk_ins:`, `triage.followup_probability`. |
| `main.py` | Update `_REQUIRED_FIELDS`/`_INTEGER_FIELDS`/`_PROBABILITY_FIELDS`; add `_NON_NEGATIVE_FIELDS` (walk_ins.rate_per_day); extend per-rep print with counts. |

#### Interfaces

```python
# distributions.py
def sample_normal(rng, mean, sd) -> float:
    """One normal variate. May be negative (correct for punctuality). ValueError if sd <= 0."""

# entities.py — append after depart_time (preserve M2 positional order):
    type: str = "new"                    # "new" | "follow-up"
    scheduled_time: float | None = None  # slot time; None for walk-ins
    is_walk_in: bool = False

# clinic.py
SCHEDULED_PRIORITY = 0   # lower = higher priority in SimPy
WALK_IN_PRIORITY = 1
DOOR_OPEN = 0.0          # sim clock 0.0 == 08:30

@dataclass(frozen=True)
class ScheduledSlot:
    slot_time: float; arrival_time: float; patient_type: str; is_no_show: bool

def build_schedule(rng, config) -> list[ScheduledSlot]:
    """Pure(rng), built BEFORE the loop (counts known synchronously; arrivals sortable).
    Per slot k in FIXED draw order: (1) type = 'new' if bernoulli(new_patient_probability) else
    'follow-up'; (2) no_show = bernoulli(no_show_probability); (3) noise = normal(0, punctuality_sd).
    round = k // slots_per_round; slot_time = round * slot_cadence_minutes;
    arrival_time = max(DOOR_OPEN, slot_time + noise)."""

@dataclass(frozen=True)
class Resources:
    registration: simpy.Resource; triage: simpy.Resource
    psychiatrist: simpy.PriorityResource   # CHANGED; pharmacy: simpy.Resource

def _visit(env, resource, rng, sampler, priority=None):
    """As M2 + optional priority: resource.request(priority=priority) when not None. Returns (start,end)."""

def patient(env, patient_id, resources, rng, config, records, *, patient_type, is_walk_in, scheduled_time=None):
    """reg (plain) → triage branch [triaged = type=='new' or (type=='follow-up' and
    bernoulli(triage.followup_probability)); visit triage only if triaged, else triage_*=None] →
    consult (PriorityResource, priority = WALK_IN_PRIORITY if is_walk_in else SCHEDULED_PRIORITY;
    dist by type: consult['new'|'followup'] {mean,sd} → sample_lognormal) → pharmacy Bernoulli → depart."""

def scheduled_arrival_process(env, resources, rng, config, records, ids, admit_slots):
    """admit_slots = sorted([s for s in schedule if not s.is_no_show and s.arrival_time < horizon],
    by arrival_time). yield timeout(arrival - now) → spawn patient(type, is_walk_in=False, scheduled_time)."""

def walk_in_generator(env, resources, rng, config, records, ids):
    """rate_per_day==0 → return. mean_interarrival = horizon/rate_per_day; Poisson loop
    (sample_exponential) until now>=horizon; type via new_patient_probability; spawn patient(is_walk_in=True)."""

def run_replication(config, rng) -> dict:
    """schedule = build_schedule; ids = itertools.count() SHARED by both generators;
    env + Resources(psychiatrist=PriorityResource(count)); start both generators; env.run() (drain)."""
```

**Redefined psychiatrist wait** (the correctness subtlety — triage-skippers have `triage_end=None`):
```python
waits = []
for p in records:
    if p.consult_start is None: continue
    pre_consult_end = p.triage_end if p.triage_end is not None else p.reg_end
    waits.append(p.consult_start - pre_consult_end)
```

**Return dict (9 keys):** `mean_wait`, `num_seen`, `waits`, `patients` (M2, admitted only) +
`scheduled` (=num_slots), `no_shows` (Σ is_no_show), `arrived_after_close` (non-no-show slots with
arrival≥horizon, dropped), `walk_ins` (Σ p.is_walk_in), `seen` (=num_seen). Counts **derived**, not
accumulated. **Accounting invariant (testable):** `scheduled == no_shows + arrived_after_close +
(seen − walk_ins)`.

**Punctuality clamp:** lower `max(DOOR_OPEN, slot+noise)`; a non-no-show arriving `>= horizon` is
**dropped** into `arrived_after_close` (not a no-show, not seen).

#### Config schema — full `config/baseline.yaml` (M3)

```yaml
psychiatrist:
  count: 3
  consult:
    new: {mean: 50, sd: 15}      # lognormal real-space minutes (PLAN §6)
    followup: {mean: 20, sd: 7}
registration:
  count: 2
  service_minutes: {min: 2, mode: 4, max: 7}
triage:
  count: 2
  followup_probability: 0.40     # follow-ups triaged only 40% (PLAN §4)
  service_minutes: {min: 4, mode: 7, max: 12}
pharmacy:
  count: 1
  needs_pharmacy_probability: 0.70
  service_minutes: {min: 5, mode: 10, max: 20}
schedule:                        # REPLACES the M2 Poisson model for scheduled pts
  num_slots: 96
  slots_per_round: 3
  slot_cadence_minutes: 16
  punctuality_sd_minutes: 8
  new_patient_probability: 0.25
  no_show_probability: 0.20
walk_ins:
  rate_per_day: 6                # 0 disables
run:
  horizon_minutes: 510
  num_replications: 1
  seed: 42
```

**`main.py` validation changes:** `_REQUIRED_FIELDS` remove the two consult scalars + `arrivals.rate_per_hour`;
add `triage.followup_probability`, all six `schedule.*`, `walk_ins.rate_per_day`. `_INTEGER_FIELDS` add
`schedule.num_slots`, `schedule.slots_per_round`. `_PROBABILITY_FIELDS` add `triage.followup_probability`,
`schedule.new_patient_probability`, `schedule.no_show_probability`. **New** `_NON_NEGATIVE_FIELDS =
{("walk_ins","rate_per_day")}` (number ≥0, reject bool; validated before the positive-number branch so
`rate_per_day: 0` is legal). Nested `psychiatrist.consult.{new,followup}.{mean,sd}` left to
`sample_lognormal`'s own `ValueError` (consistent with M2's nested-validation deferral). Extend per-rep print:
`rep {i}: mean_wait={x:.2f} min (seen={seen}/scheduled={scheduled}, no_shows={n}, walk_ins={w}, after_close={a})`.

**M2 fixtures/tests the tester MUST update:** (1) `conftest.baseline_config` → M3 schema; (2) `test_config`
inline YAMLs — add new required fields, the missing-section probe moves off `arrivals`, the float test
targets `schedule.slot_cadence_minutes` or `walk_ins.rate_per_day`; (3) `test_run_replication_returns_expected_keys`
→ 9-key superset; (4) any import of `arrival_generator` → now `scheduled_arrival_process`+`walk_in_generator`;
(5) monotonicity tests must allow `triage_*=None` (assert `reg_end <= consult_start` when triage skipped);
(6) any hard-coded `mean_wait`/`waits` numbers — draw order changed, assert reproducibility+bounds not magnitudes;
(7) any `consult_start − triage_end` assertion → use `triage_end or reg_end`.

#### Build order (each step runnable)

1. `distributions.py` — add `sample_normal`; unit-test isolation (mean/sd recovery, negatives, sd<=0 rejected).
2. `entities.py` — append 3 fields; `Patient(id, arrival_time)` still constructs.
3. `config/baseline.yaml` — migrate; confirm parses.
4. `main.py` — update 4 field sets + `_NON_NEGATIVE_FIELDS`; baseline loads, bad count/prob/`rate<0` fail fast, `rate:0` accepted.
5. `clinic.py` — `ScheduledSlot`+`build_schedule` (test mix without SimPy); PriorityResource + constants; `_visit` priority; rewrite `patient()`; `scheduled_arrival_process`+`walk_in_generator`; `run_replication` counts+wait.
6. End-to-end: CLI exits 0, prints mean_wait + counts; run twice ⇒ identical.

#### Risks & trade-offs

- **Priority correctness (highest).** Scheduled (0) must truly beat walk-ins (1); `PriorityResource` orders
  by `(priority, request_time)`. Prove with the deterministic test below. Non-preemptive.
- **Baseline over-capacity (ρ≈1.4).** 96 slots × 0.8 show ≈ 77 + ~6 walk-ins; type-mixed mean consult ≈ 27.5
  min ⇒ offered ≈ 2280 vs 1530 psychiatrist-min. **Inherent to PLAN §3's 16-min cadence, not a defect** — it's
  the tension M6 scenarios explore. Terminating run still drains (M3 passes); M4 will show psych util ≈ 1.0 +
  large waits. Kept 96 to honour PLAN; do not silently retune.
- **No-show accounting.** Counted from schedule, never spawned; `patients` stays clean. Invariant guards it.
- **Wait redefinition for triage-skippers.** `pre_consult_end = triage_end or reg_end`.
- **Reproducibility.** Draw order changes (fine). Per slot at build: 3 draws (type, no-show, noise). Per
  admitted patient: reg(1); triage decision 0 for `new` / 1 for follow-up; triage service(1 if triaged);
  consult(1); pharmacy bernoulli(1)+service(1 if needed). Per walk-in: interarrival(1)+type(1)+per-patient.
  Single threaded rng, SimPy-deterministic order ⇒ same seed ⇒ identical waits+counts. Shared `itertools.count()`
  keeps ids deterministic.

#### How M3 is validated (maps to M3 board rows)

- **No-show p=1.0 ⇒ nobody seen:** `no_show_probability: 1.0` + `walk_ins.rate_per_day: 0` ⇒ `no_shows ==
  scheduled == num_slots`, `seen == 0`, `patients == []`. (`_NON_NEGATIVE_FIELDS` makes `rate:0` legal; call
  `run_replication` directly — `main()`'s guard is baseline-only.) Companion: walk-ins present ⇒ `seen == walk_ins`.
- **Walk-ins yield to scheduled — deterministic (no RNG):** bare `Environment` + `PriorityResource(capacity=1)`,
  occupy it; submit a **walk-in** request first then a **scheduled** request; release; assert scheduled granted
  first despite queuing later. Export `SCHEDULED_PRIORITY`/`WALK_IN_PRIORITY`.
- **Mix proportions ≈ config:** `build_schedule` pure(rng) with `num_slots=20000` ⇒ `P(new)≈0.25`,
  `P(no_show)≈0.20` within tolerance; follow-up triage rate ≈ 0.40 via direct sampler test.
- **Punctuality:** `sample_normal` recovers mean/sd + yields negatives; `build_schedule` never `arrival<DOOR_OPEN`;
  `arrived_after_close` counts exactly the `¬no_show ∧ arrival≥horizon` slots.
- **Reproducibility & full-path:** same seed ⇒ identical waits AND counts; different seeds differ; no global
  `np.random` in `src/`; CLI exits 0, all pools idle at drain, accounting invariant holds.

**Advances:** `build_plan.md` **M3 — Realism**. Deferred to M4/M5/M6 as above.

### M4 design notes

**Goal.** Turn the per-patient records + counts `run_replication` already produces (`§5.3`) into
the full `§7` primary KPI set for **one operating day** (single replication): mean **and** p90
psychiatrist wait (headline), mean time in clinic, utilisation of every resource, throughput
counts, and service level (% of seen patients consulting within 30 min). M4 introduces a **new,
pure, SimPy-free** `metrics.py`. Replications+CIs (M5), scenarios/plots/report (M6), and the
Little's-Law assertion (M7) remain deferred. M4 runs one day and prints a plain-text KPI block.

#### Scope decisions locked for M4

| Question | Decision |
|---|---|
| Where do KPIs live? | **NEW `metrics.py`**, pure function of `(run_result, config)`. No SimPy import. |
| Does `run_replication` change? | **NO** — 9-key dict unchanged, byte-for-byte → **all M3 tests stay green**. |
| Who calls metrics? | `metrics.compute_kpis(run_result, config) -> KPIs`; **`main.py` calls it** to print. `run_replication` does not. |
| Utilisation capture | **Post-hoc from `Patient` timestamps** — no `clinic.py` change. `_visit` stamps `start` after seize and `end` after the hold, so `Σ(end−start)` per resource is exactly its busy server-minutes (service==busy, no seized-idle state). |
| Utilisation denominator | `capacity × T`, `T = max(horizon_minutes, makespan)`, `makespan = max(depart_time)`. **Guarantees util ∈ [0,1] for any config** incl. ρ≈1.4 baseline; psychiatrist ≈ 1.0 at overload. Rejected fixed `capacity × horizon` (gives ~1.47 → fails the ∈[0,1] test). |
| Service-level denominator | **Seen patients only** (`num_seen`) — no-shows/after-close were never seen. |
| Empty-sample metrics (no-show p=1.0) | wait/time-in-clinic/p90/service-level → **NaN** (`MEAN_EMPTY`, printed `n/a`); utilisations → **0.0** (real measurement of an unused resource). Deliberately differs from the run dict's `mean_wait` 0.0 sentinel (kept for M3 back-compat). |

#### Module map

| File | M4 change |
|---|---|
| `src/clinic_des/metrics.py` | **NEW.** `KPIs` frozen dataclass + `compute_kpis` + pure helpers. ~150–200 lines, no SimPy. |
| `src/clinic_des/clinic.py` | **NO CHANGE** — records already carry every timestamp; counts already in the run dict; capacities+horizon from config. |
| `main.py` | **EXTEND** — import `compute_kpis`, call on rep 0, print a plain-text KPI block. |
| `config/baseline.yaml` | **NO CHANGE.** |

#### Interfaces

```python
# metrics.py (pure — no simpy)
WITHIN_MINUTES_THRESHOLD = 30.0
MEAN_EMPTY = float("nan")

@dataclass(frozen=True)
class KPIs:
    mean_wait_psychiatrist: float; p90_wait_psychiatrist: float
    mean_time_in_clinic: float                     # = W (Little's Law input; assertion is M7)
    util_psychiatrist: float; util_registration: float; util_triage: float; util_pharmacy: float
    num_scheduled: int; num_seen: int; num_no_shows: int; num_walk_ins: int; num_arrived_after_close: int
    service_level_within_30min: float              # fraction of SEEN patients, ∈[0,1] or NaN
    horizon_minutes: float; operating_span_minutes: float   # T used in every util denominator

def percentile(values, q) -> float:                # numpy.percentile(., q, method='linear'); MEAN_EMPTY if empty
def _busy_minutes(records, start_attr, end_attr) -> float:  # Σ(end−start) where start is not None (skippers excluded)
def _utilisation(busy, capacity, span) -> float:   # busy/(capacity×span), clamp [0,1]; 0.0 if span/capacity 0
def _operating_span(records, horizon) -> float:    # max(horizon, max depart_time); horizon if empty
def _times_in_clinic(records) -> list[float]:      # depart−arrival where depart set
def _service_level(records, threshold) -> float:   # frac with (consult_start−arrival) <= threshold; denom=len(records)=num_seen
def compute_kpis(run_result: dict, config: dict) -> KPIs:   # pure aggregation, no RNG/SimPy
```

p90 = `numpy.percentile(waits, 90)` default `method="linear"`; guard empty → `MEAN_EMPTY`.
`mean_wait_psychiatrist = float(np.mean(run_result["waits"]))` (same series as `_psychiatrist_waits`,
inherits M3 triage-skipper correctness), `MEAN_EMPTY` if empty.

#### Utilisation — which timestamps feed it

| Resource | busy = Σ over records where … | capacity |
|---|---|---|
| psychiatrist | `consult_end−consult_start`, all records | `psychiatrist.count` |
| registration | `reg_end−reg_start`, all records | `registration.count` |
| triage | `triage_end−triage_start`, **only** `triage_start is not None` | `triage.count` |
| pharmacy | `pharmacy_end−pharmacy_start`, **only** `pharmacy_start is not None` | `pharmacy.count` |

`span = max(horizon, max depart_time); util_r = clamp01(busy_r / (capacity_r × span))`.
`T=makespan` bounds total service on a server by T, so `util ∈ [0,1]` is guaranteed; `max(horizon,·)`
reads under-loaded resources against the full scheduled day and the bottleneck ≈1.0 at overload. Clamp
is defensive only (a test asserts the raw value was already ≤1).

#### main.py output (M4 runnable check)

Keep the per-rep line; then `kpis = compute_kpis(results[0], config)` and print a plain-text block
(NaN → `n/a`), e.g.:
```
=== KPIs (single day, rep 0) ===
Psychiatrist wait   mean 155.1 min   p90 268.4 min
Time in clinic      mean 181.7 min
Utilisation         psychiatrist 0.98   registration 0.22   triage 0.34   pharmacy 0.79
Throughput          seen 82 / scheduled 96   no-shows 18   walk-ins 4   after-close 0
Service level       12.2% seen within 30 min
```
`--reps>1` prints the KPI block for **rep 0 only** (single-day scope); CI aggregation is M5, reusing
this exact `KPIs`/`compute_kpis` layer.

#### Build order

1. `metrics.py` helpers — unit-test each against hand-built `Patient` lists incl. a triage-skipper + pharmacy-skipper (prove None-exclusion).
2. `KPIs` + `compute_kpis` — wire helpers; test on a synthetic run dict.
3. `main.py` — import+call+print; `--reps 1` prints the block, exits 0.
4. Integration: real `run_replication` → `compute_kpis`; assert every util ∈ [0,1], counts match the run dict.

#### Risks & trade-offs

- **Service==busy** for these resources (no seized-idle state) so `end−start` is exact busy-time; revisit if setup/idle-while-held is ever added.
- **Overload realism (expected):** psychiatrist util ≈ 1.0 and service-level low at ρ≈1.4 — the honest §3 story, not a bug. Do not retune.
- **Empty/degenerate day:** guarded empty-list checks → NaN averages, 0.0 utilisations, no div-by-zero/crash.
- **NaN vs 0.0 divergence:** `KPIs.mean_wait_psychiatrist` NaN on empty day vs run dict's 0.0 sentinel — deliberate, documented; not an inconsistency to "fix".

#### How M4 is validated (maps to M4 board rows)

- **Utilisation ∈ [0,1] for any config:** assert every `util_*` ∈ [0,1] on overload baseline AND an under-loaded config; also assert the raw pre-clamp value ≤ 1 (proves the span denominator, not the clamp, does the work).
- **Waits never negative:** `min(waits) >= 0`, `p90 >= mean >= 0` on a normal day.
- **Huge psychiatrist count ⇒ wait → ~0:** set `psychiatrist.count=100`; `run_replication`→`compute_kpis`; assert `mean_wait_psychiatrist` and `p90` < 1e-6.
- **Service level & p90 sanity:** hand-built records with known `consult_start−arrival`; assert fraction + interpolated p90 by hand.
- **Empty-day edge:** no-show p=1.0 + walk-ins 0 ⇒ `num_seen==0`, NaN averages (`math.isnan`), utilisations 0.0, no exception.
- **Little's Law:** out of scope for M4 — only **exposes** W (`mean_time_in_clinic`), `num_seen`, `operating_span_minutes`; the `L≈λW` assertion is M7 (`§10`).

#### M3 test impact

`run_replication` unchanged (9 keys) → **all M3 tests stay green**, no fixture updates. **Add** a new
`tests/test_metrics.py`. One flag: if any test pins `main()`'s exact stdout it must tolerate the added
KPI block (none currently do — confirm before landing).

**Advances:** `build_plan.md` **M4 — Metrics**. Deferred to M5 (CIs, reusing `KPIs`/`compute_kpis`),
M6 (scenarios/report/CSV/plots), M7 (Little's Law via exposed W / span / num_seen).

### M5 design notes

**Goal.** Run N independent days and report each KPI's **mean across replications** with a 95%
confidence interval. Per-rep seeding already exists (`main._run_replications`:
`SeedSequence(seed).spawn(reps)` → `default_rng(child)`). M5 only adds a **pure aggregation
layer** to `metrics.py` and the `--reps>1` output. `compute_kpis` and `run_replication` are
**unchanged** → all 141 M4/M3 tests stay green.

#### Interfaces (metrics.py additions — pure, no SimPy)

```python
CONFIDENCE_LEVEL = 0.95
CI_UPPER_QUANTILE = 1.0 - (1.0 - CONFIDENCE_LEVEL) / 2.0   # 0.975; level is the single knob

@dataclass(frozen=True)
class MetricCI:            # one KPI aggregated over reps
    mean: float; half_width: float; low: float; high: float; n: int

@dataclass(frozen=True)
class AggregatedKPIs:      # one MetricCI per AGGREGATED_FIELDS entry + num_replications: int
    ...

def _t_critical(df) -> float                 # scipy.stats.t.ppf(CI_UPPER_QUANTILE, df)
def _aggregate_field(values) -> MetricCI     # NaN-dropping mean + t-CI
def aggregate_kpis(kpis_list) -> AggregatedKPIs
```

`AGGREGATED_FIELDS` = the headline continuous KPIs (`mean_wait_psychiatrist`,
`p90_wait_psychiatrist`, `mean_time_in_clinic`, the four utilisations,
`service_level_within_30min`) **plus** the throughput counts as **per-day means** (`num_seen`,
`num_scheduled`, `num_no_shows`, `num_walk_ins`, `num_arrived_after_close`).
`horizon_minutes` (a constant — no variance) and `operating_span_minutes` (a run diagnostic)
are **excluded** from the CI set: they are not reportable per-scenario KPIs.

#### The CI formula + scipy decision

Half-width = **t(0.975, n−1) · s / √n**, `s` = sample std with **ddof=1**;
`low/high = mean ∓ half_width`. The t critical value uses **`scipy.stats.t.ppf`** — the exact,
honest choice for a project whose selling point is statistical rigour (rejected a hand-rolled
t-table: correct only at tabulated df and easy to get subtly wrong). **scipy was added** to the
venv and `requirements.txt`. It imports cleanly into a still-pure `metrics.py` (no `simpy`, no
global `np.random`).

#### Mean-over-reps, NOT per-patient (the whole point)

Each replication contributes **exactly one** value per metric — its per-rep KPI (already a
within-day aggregate). `aggregate_kpis` averages those per-rep values, so the CI reflects
**day-to-day** variability, not within-day patient spread. Verified: `aggregate_kpis(...).​
mean_wait_psychiatrist.mean == statistics.mean([k.mean_wait_psychiatrist for k in kpis_list])`.

#### NaN / n handling

- `_aggregate_field` **drops NaN reps** (e.g. a degenerate empty day whose average is
  `MEAN_EMPTY`) and sets `n` = count of valid reps.
- `n == 0` (all NaN): mean/half_width/low/high all `MEAN_EMPTY` (rendered `n/a`), `n=0`.
- `n == 1`: mean is defined but the **CI is undefined** (needs ≥ 2 points) → `half_width = NaN`,
  `low = high = mean`. NaN is the honest sentinel; the CLI prints `CI n/a`.
- `aggregate_kpis([])` raises `ValueError` (a caller must supply ≥ 1 KPIs record).

#### main.py wiring

- `reps == 1`: unchanged — the single-day `_print_kpis(compute_kpis(results[0], config))` block.
- `reps > 1`: per-rep lines kept, then `kpis_list = [compute_kpis(r, config) …]` →
  `_print_aggregated_kpis(aggregate_kpis(kpis_list))`. Each metric prints as
  `mean ± half_width (95% CI [low, high], n=reps)`; the old mean-of-means line is **replaced**
  by the proper CI block. `_fmt_ci` renders NaN mean → `n/a`, NaN half-width → `CI n/a`.

#### How M5 is validated (maps to the M5 board rows)

- **`--reps 30`** exits 0 and prints the aggregated block (e.g. psychiatrist wait mean
  `128.4 ± 14.3 min (95% CI [114.0, 142.7], n=30)`; util psychiatrist `0.93 ± 0.01`).
- **Determinism:** same top-level seed ⇒ byte-identical aggregate (`--reps 30` twice → empty diff).
- **`--reps 1`** still prints the single-day block, exit 0 (output unchanged from M4).
- **CI narrows** as reps grow (real per-rep seeds): `half_width(80)=8.59 < half_width(10)=22.94`.
- **Mean-over-reps** equals `statistics.mean` of the per-rep values (probe above).
- **Purity:** `grep "import simpy\|np.random\." src/clinic_des/metrics.py` → no matches.
- **Regression:** 141 M4/M3 tests still green (`compute_kpis`/`run_replication` untouched).

**Advances:** `build_plan.md` **M5 — Replications**. Deferred to M6 (scenarios/report reuse
`aggregate_kpis` for the comparison table), M7 (Little's Law / determinism as pytest tests).

### M6 design notes

**Goal.** Turn the single-config replication runner into a **config-driven scenario sweep** and
make the repo tell its own story: run N replications for each of the 5 `§8` scenarios (reusing
`run_replication` + M5 `SeedSequence.spawn` + `compute_kpis` + `aggregate_kpis` **unchanged**),
assemble a comparison (scenario → `AggregatedKPIs`), and emit the `§7` artifacts: a CSV/printed
summary table with CIs, four matplotlib plots, and an auto-generated `report.md`. New code is
confined to `scenarios.py` + `report.py` + 4 new configs + minimal `main.py` wiring. `clinic.py`,
`metrics.py`, `entities.py`, `distributions.py` are **untouched** → all 154 M1–M5 tests stay green.
M7 validation tests and extensions A/B remain deferred.

#### Scope decisions locked for M6

| Question | Decision |
|---|---|
| Scenario spec | A **full baseline-schema YAML** in `config/`, one lever differing. `Scenario = (name, config: dict)`. No partial/override merging (load_config validates the whole schema). |
| File IO | `main.py` owns `load_config`; **`scenarios.py` is IO-free** and receives loaded dicts via an injected `loader` (avoids scenarios→main circular import; keeps sim/aggregation pure/testable). |
| Seeding across scenarios | **Every scenario uses the SAME top-level seed**: `run_scenario` does `SeedSequence(seed).spawn(reps)` identically, so rep i of every scenario starts from the same child seed (common-random-numbers idea; honest caveat: same *seeds*, not perfectly synchronised CRN since configs consume the stream differently). `seed` passed EXPLICITLY (not read from config). |
| Queue-length-over-time | **Derived post-hoc from `Patient` timestamps** in `run_result["patients"]`. **No `clinic.py` change.** |
| Pure time-series helpers | Live in **`report.py`** (not metrics.py) → metrics.py stays byte-unchanged, 100% cov story preserved. |
| Table backend | **stdlib `csv`** + hand-built markdown table. **No pandas** (5-row table needs no dataframe). |
| Plot backend | **matplotlib, `Agg` backend** (`matplotlib.use("Agg")` before pyplot) — headless, no hang in CI/tests. |
| CLI | Extend `main.py` with a **`--scenarios` flag**; `--config` becomes optional; require exactly one mode. Single-config path unchanged. |
| Compute vs render | `scenarios.py` → `ComparisonResult` with **zero plotting**; `report.py` separates pure table/derivation helpers from matplotlib rendering (sweep + CSV testable fast without PNGs). |

#### Module map

| File | M6 change |
|---|---|
| `src/clinic_des/scenarios.py` | **NEW.** `Scenario`/`ScenarioResult`/`ComparisonResult` dataclasses; `run_scenario`/`run_scenarios`/`load_scenarios`; `DEFAULT_SCENARIO_SPECS`. IO-free. |
| `src/clinic_des/report.py` | **NEW.** Pure helpers (`summary_rows`, `write_summary_csv`, `make_time_grid`, `sample_in_system`, `sample_psychiatrist_queue`, `build_report_markdown`) + matplotlib `plot_*` + `write_report`. Sets `Agg`. |
| `config/scenario_add_psychiatrist.yaml`, `scenario_low_noshow.yaml`, `scenario_overbooking.yaml`, `scenario_staggered.yaml` | **NEW** full configs (see diffs). |
| `config/baseline.yaml` | **NO CHANGE** — reused as scenario 0. |
| `main.py` | **EXTEND** — `--scenarios`, `--seed`, `--report-dir`; `--config` optional; wire `load_scenarios(loader=load_config)` → `run_scenarios` → `write_report`. |
| `requirements.txt` | **ADD** `matplotlib`. |

#### Interfaces

```python
# scenarios.py (no file IO, no matplotlib)
DEFAULT_SCENARIO_SPECS = (
    ("baseline","config/baseline.yaml"), ("add_psychiatrist","config/scenario_add_psychiatrist.yaml"),
    ("low_noshow","config/scenario_low_noshow.yaml"), ("overbooking","config/scenario_overbooking.yaml"),
    ("staggered","config/scenario_staggered.yaml"))

@dataclass(frozen=True)
class Scenario: name: str; config: dict
@dataclass(frozen=True)
class ScenarioResult: name: str; config: dict; aggregated: AggregatedKPIs; rep_results: tuple[dict,...]
@dataclass(frozen=True)
class ComparisonResult: scenarios: tuple[ScenarioResult,...]; reps: int; seed: int

def load_scenarios(specs, loader: Callable[[str],dict]) -> list[Scenario]  # loader = main.load_config
def run_scenario(scenario, reps, seed) -> ScenarioResult   # SeedSequence(seed).spawn(reps) per scenario (CRN)
def run_scenarios(scenarios, reps, seed) -> ComparisonResult   # no plotting, no IO

# report.py
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
QUEUE_GRID_STEP_MINUTES = 5.0
def summary_rows(comparison) -> list[dict]         # per scenario: {field}_mean/_low/_high (+ 'scenario'); NaN→''
def write_summary_csv(comparison, path) -> None
def make_time_grid(horizon, step=QUEUE_GRID_STEP_MINUTES) -> list[float]
def sample_in_system(records, grid) -> list[int]           # #{arrival<=t<depart}
def sample_psychiatrist_queue(records, grid) -> list[int]  # #{(triage_end or reg_end)<=t<consult_start}
def build_report_markdown(comparison, figures: dict[str,str]) -> str
def plot_wait_histogram(scenario, path); plot_queue_length(scenario, horizon, path)
def plot_utilisation_bar(scenario, path); plot_scenario_comparison(comparison, path)  # §8 headline, CI error bars
def write_report(comparison, out_dir="reports", report_path="report.md") -> None   # only place touching disk+plt
```

`main.py --scenarios`: `--config` optional (exactly one of `--config`/`--scenarios`); `--seed`
overrides the sweep seed (else baseline config seed); `reps` from `--reps` or baseline config;
`run_scenarios` → `write_report`; print one headline line per scenario; return 0.

#### 5 scenario configs — exact diffs from baseline (each a FULL copy, one lever changed)

| # | File | Field(s) | From → To | Meaning |
|---|---|---|---|---|
| 0 | `baseline.yaml` (exists) | — | — | Reference. |
| 1 | `scenario_add_psychiatrist.yaml` | `psychiatrist.count` | 3 → **4** | Add a consult room. |
| 2 | `scenario_low_noshow.yaml` | `schedule.no_show_probability` | 0.20 → **0.10** | Reminder system. |
| 3 | `scenario_overbooking.yaml` | `schedule.num_slots`; `slot_cadence_minutes` | 96→**106**; 16→**14** | +10% slots; cadence 14 so last slot_time=⌊105/3⌋·14=490<510 (round-based schedule) — else extra rounds spill into `arrived_after_close`. |
| 4 | `scenario_staggered.yaml` | `schedule.slots_per_round`; `slot_cadence_minutes` | 3→**1**; 16→**5** | Same 96 patients, 1 arrival/5min (last=475<510) instead of 3 bunched/16min — smooths the peak. |

**No `main.py` validator change** — all changed fields already covered by the existing field sets.

#### report.md structure

Title + synthetic-data honesty banner + run params (reps/seed/date); scenario comparison table
(markdown, 1 row/scenario, headline KPIs as `mean ± half_width`, same numbers as `reports/summary.csv`);
headline chart (mean psych wait ± 95% CI across scenarios) + 2–3 sentence narrative; baseline
diagnostics (wait histogram, queue-length-over-day, utilisation bar); footer with the ρ≈1.4 story +
repro line (`python main.py --scenarios --reps 30 --seed 42`). `report.md` at repo root; CSV + PNGs
under generated `reports/`; relative image links.

#### Build order

1. `scenarios.py` dataclasses + runners — test sweep compute with small reps (2–3) + tiny inline loader; assert 5 ordered ScenarioResults + determinism. No plots.
2. 4 config files — each loads via `load_config` + runs 1 rep; verify overbooking/staggered last slot_time < horizon.
3. `report.py` pure parts — CSV shape (header + 5 rows), step-count series on hand-built records, markdown contains all 5 names + image links. No matplotlib output asserted.
4. `report.py` plot functions — smoke-test each into tmp_path (file exists, size>0, no exception).
5. `write_report` + `main.py --scenarios` — end-to-end writes report.md + CSV + 4 PNGs, exit 0; `--config` path unchanged.
6. `requirements.txt += matplotlib`, install; full suite green.

#### Risks & trade-offs

- **Headless plotting:** `matplotlib.use("Agg")` before pyplot; every `plot_*` must `plt.close(fig)` (no handle leaks). Tests assert file-written, never pixel bytes (PNGs not byte-stable across mpl versions).
- **Queue-length is a sampled approximation** (5-min grid, half-open `[start,end)` intervals) — a visual not a KPI; `pre_consult_end = triage_end or reg_end` mirrors `clinic._psychiatrist_waits` so it's consistent with reported waits.
- **Determinism across scenarios:** `seed` explicit + identical spawn → CRN at seed-stream level (honest caveat in report). Test: `run_scenarios` twice ⇒ identical aggregates.
- **Deps:** only matplotlib added; pandas rejected.
- **ρ≈1.4 overload is the finding, not a bug:** add_psychiatrist should give biggest wait drop (util falls); low_noshow raises throughput and *can raise* waits; overbooking risks blowups; staggered cuts peak queue but barely moves the mean under sustained overload. Overlapping CIs ⇒ "not a real difference". Do not retune baseline to hide it.
- **rep_results memory:** 5×N full record sets retained for plots; trivial at reps=30; drop-to-rep0 seam documented if reps grow (YAGNI).

#### How M6 is validated (maps to M6 board rows)

- **Each scenario config loads & runs:** parametrised over `DEFAULT_SCENARIO_SPECS` — `load_config` succeeds, `run_replication` returns the 9-key dict.
- **Comparison table shape correct:** `run_scenarios(reps=3)` → 5 ordered ScenarioResults each with an AggregatedKPIs; `write_summary_csv` → header + exactly 5 data rows with `field_mean/low/high` columns.
- **Determinism:** `run_scenarios` twice, same seed ⇒ identical per-scenario aggregates (byte-identical CSV).
- **Plot smoke tests:** each `plot_*` + `write_report` into tmp_path → non-empty files, no exception.
- **Queue derivations:** `sample_in_system`/`sample_psychiatrist_queue` on hand-built records with known intervals (incl. triage-skipper + never-seen excluded).
- **report.md content:** `build_report_markdown` contains all 5 names + headline + 3 diagnostic image links.
- **Regression:** clinic/metrics/entities/distributions unchanged ⇒ all 154 M1–M5 tests green; `--config baseline.yaml --reps 30` prints the M5 CI block unchanged; `scenarios.py` imports no matplotlib; metrics.py still pure.

**Advances:** `build_plan.md` **M6 — Scenarios & report**. Deferred to M7 (Little's Law via
`sample_in_system` as L(t) + `mean_time_in_clinic`, degenerate/extreme suite, determinism) and A/B.

### M7 design notes

**Goal.** Encode `PLAN.md §10` ("how to know it is not lying") as an explicit, documented pytest
suite in ONE place — `tests/test_validation.py` — reusing the existing production layer unchanged
(no `src/` or `main.py` edits; M7 is a testing milestone). Each test name/comment maps to a §10
bullet. The suite consolidates checks that grew up scattered across the milestone suites and adds
the one §10 check that had no home: the **Little's Law spot-check**.

#### New vs consolidated (what M7 actually adds)

| §10 check | Status in M7 | Where it lived before |
|---|---|---|
| Little's Law L≈λW | **NEW** (the headline deliverable) | nowhere — this is the gap M7 closes |
| Utilisation ∈ [0,1] | Consolidated + §10-labelled restatement | `test_metrics` (real-pipeline util checks) |
| Degenerate: no-show=1.0 | Consolidated | `test_clinic`/`test_metrics` (empty-day) |
| Degenerate: huge psych count | Consolidated | `test_metrics` (wait→0) |
| Replications + CI | Consolidated (light restatement) | `test_aggregate` (ddof/t-critical depth) |
| Seed control | Consolidated | `test_clinic` (determinism) |
| Config fail-fast | §10-adjacent smoke | `test_config` (per-field depth) |

The consolidated tests are deliberately NOT deleted from their home suites — `test_validation.py` is
the *validation-story* view (behaviour + invariants), the milestone suites keep their white-box depth.

#### Little's Law formulation (the load-bearing new check)

Computed **two independent ways** that must agree — that agreement IS the sanity check:

- **W** (mean time in system) = `mean(depart − arrival)` over admitted records, cross-checked against
  `compute_kpis(...).mean_time_in_clinic` (same quantity, independent code path).
- **λ** (arrival rate) = `len(records) / T` — per-patient count basis.
- **L** (time-avg number in system) = `mean(sample_in_system(records, make_time_grid(T)))` — measured
  from the queue-length TIME SERIES N(t)=#{arrival≤t<depart} on the 5-min grid (a left-Riemann
  approximation of (1/T)∫N(t)dt). This reuses the M6 report sampler as an L(t) source (per the M6 note).
- **Assert** `|L_est − λW| / λW < 0.05`.

**Window T = operating span = `max(horizon, makespan)`** (from `compute_kpis(...).operating_span_minutes`),
used for BOTH λ and the grid. WHY span not horizon: the baseline is deliberately over-capacity
(ρ≈1.4, §3), so the day drains well past the 510-min horizon; the horizon window truncates the tail of
patients still on-site at doors-close, so the grid undercounts the integral and the identity breaks.
Empirically (seeds 42/7/123/2024): **span → rel 0.001–0.006; horizon → rel 0.24–0.41.** A dedicated
contrast test (`..._wrong_window_but_holds_with_span`) pins this so the span choice can't be "simplified"
back to the horizon. Exact identity behind the check: ∫N(t)dt = Σ(depart−arrival) = N·W, so
(1/T)∫N dt = N·W/T = λW — L and λW are the same integral measured two ways, agreeing up to grid error.

**Tolerance 0.05** = ~8× slack over the observed ~0.006 grid error: loose enough to never be flaky,
tight enough that a window/formula mistake (which lands at 0.24+) fails loudly. Not vacuous.

**Single-resource bonus** (`..._single_resource_psychiatrist`): the same identity on the consult
"in-service" subsystem — `L_consult ≈ λ_consult·W_consult`, and `λW == util_psychiatrist × capacity`
exactly (rel<0.05), so it doubles as a utilisation-denominator cross-check.

#### §10 sanity findings surfaced (honest, not papered over)

- **Utilisation:** psychiatrist runs near-saturation (util ≥ 0.75 across 30 seeds, always ≫ the
  lightly-loaded reg/triage) but is **not** the strict maximum — the single pharmacist (~0.89) can edge
  it on a given seed. The test asserts *near-saturation + dominance over reg/triage*, NOT a false
  "highest util" claim (avoiding a flaky, wrong assertion). Under-loaded config (20 psychiatrists)
  drives util < 0.5, still ∈ [0,1].
- **Degenerate:** no-show=1.0 + walk-ins=0 → `num_seen==0`, `no_shows==scheduled`, `patients==[]`;
  huge psych count (100) → mean & p90 wait `≈ 0` (< 1e-6 min); walk-ins=0 → `walk_ins==0`, all records
  scheduled.
- **CI:** 30 reps → finite/positive half-widths on the headline KPIs, `low < mean < high`; CI narrows
  40-rep vs 10-rep. **Seed control:** same seed ⇒ identical waits + all counts; different seeds ⇒
  different waits, both valid. **Config:** out-of-range probability → fast `ValueError`.

#### How M7 is validated

- `pytest tests/test_validation.py -q -v -s` → 18 pass; Little's Law numbers printed per seed.
- `pytest -q` → **197 pass** (179 M1–M6 + 18 M7); regression clean (no production change).
- `pytest --cov=src/clinic_des --cov-report=term-missing` → **100%** (all seven modules).
- **No production bug found** — every §10 invariant holds against the live model.

**Advances:** `build_plan.md` **M7 — Validation**. Final ✅ + progress-row flip left for the
code-reviewer pass. Extensions A (inpatient ward) / B (ML no-show) remain out of scope.

### M8 design notes

**Goal.** Build **extension A** (`§7/§12.8`): a *separate, standalone* **steady-state** inpatient-ward
DES. Poisson admissions; LOS lognormal in **days**; `N` beds. Measure **occupancy**, **admission
delays**, **turn-aways**. Non-terminating ⇒ **requires a warm-up (deletion) period** — the deliberate
contrast to the terminating clinic (which needs none). **Isolated:** reuses `sample_exponential`,
`sample_lognormal`, `metrics.percentile`, `metrics._aggregate_field` but touches **no** clinic module
→ all **197 M1–M7 tests stay green, 100% cov preserved**. M9 and any ward↔clinic coupling deferred.

#### The key modelling decision — **hybrid finite waiting list** (M/G/N/N+K)

Pure loss (Erlang-B) ⇒ delay ≡ 0; pure infinite queue ⇒ turn-aways ≡ 0; neither yields all three
KPIs. **Decision: `N` beds + a finite waiting list capacity `K`:**
- free bed → admitted immediately (**delay 0**);
- beds full, list has room → **waits FIFO** (**delay > 0**);
- beds full AND list full → **turned away** (never occupies a bed).

FIFO, no reneging; a turn-away can only occur at the arrival instant. **Bonus:** `waiting_list.capacity: 0`
⇒ pure-loss **M/G/N/N**, blocking = **Erlang-B(N, a)**, `a = λ·E[LOS]` (insensitive to LOS shape) —
the same config is the analytic validation harness.

#### Scope decisions

| Question | Decision |
|---|---|
| Time unit | **DAYS** throughout (clock, LOS, rate). Delay stored in days; CLI also prints hours (×24). |
| Termination | **Non-terminating:** `env.run(until=horizon_days)` — stop, do NOT drain. Residents at cutoff censored (bed-time clamped to horizon). |
| Warm-up | **Required.** Discard first `warmup_days`; stats over `[warmup, horizon]`. Removes empty-start transient (biases occupancy down). |
| Occupancy | **Time-average** interval-overlap integral, NOT per-patient mean. Straddler-correct. |
| Loss/delay | Hybrid finite list; `K=0` ⇒ pure loss (Erlang-B check). |
| KPIs live in | **NEW pure `ward_metrics.py`** importing `percentile`/`_aggregate_field`/`MetricCI`/`MEAN_EMPTY` from metrics.py (metrics.py byte-unchanged; reuses t-CI math). |
| Admission entity | **NEW `AdmissionRecord`** in `ward.py` (not mixed into `entities.Patient`). |
| Config validation | **Separate `_validate_ward_config`** + `load_ward_config` in main.py (ward schema shares nothing with clinic). |
| CLI | **NEW `--ward CONFIG`** mode in the mutually-exclusive group; `--config`/`--scenarios` untouched. |
| Reproducibility | Same `SeedSequence(seed).spawn(reps)` seam; no global np.random. |

#### Module map

| File | Change |
|---|---|
| `src/clinic_des/ward.py` | **NEW.** `AdmissionRecord` + `admission` + `admission_generator` + `run_ward_replication`. |
| `src/clinic_des/ward_metrics.py` | **NEW, pure.** `WardKPIs`/`compute_ward_kpis`, `AggregatedWardKPIs`/`aggregate_ward_kpis`, `WARD_AGGREGATED_FIELDS`. Imports metrics helpers. |
| `config/ward_baseline.yaml` | **NEW** (own schema). |
| `main.py` | **EXTEND additive:** `--ward` mode, `load_ward_config`/`_validate_ward_config` + ward field-sets, `_run_ward`/`_print_ward_kpis`/`_print_aggregated_ward_kpis`. |
| `tests/test_ward.py`, `test_ward_metrics.py`, `test_ward_validation.py` | **NEW.** |
| metrics/clinic/entities/distributions/scenarios/report | **NO CHANGE.** |

#### Config schema — `config/ward_baseline.yaml`

```yaml
# steady-state inpatient ward (extension A). Non-terminating, warm-up REQUIRED. Time unit = DAYS.
beds:
  count: 20                 # N — resource capacity
admissions:
  rate_per_day: 2.5         # Poisson admission rate
length_of_stay:
  mean_days: 7.0            # lognormal REAL-SPACE mean (days) — reuse sample_lognormal
  sd_days: 4.0              # lognormal REAL-SPACE sd; cv≈0.57
waiting_list:
  capacity: 5               # K; 0 ⇒ pure loss (Erlang-B)
run:
  horizon_days: 425         # total sim length; stopped here (no drain)
  warmup_days: 60           # deletion period discarded (~8.5× mean LOS)
  num_replications: 30
  seed: 42
```

**Ward validator (separate):** `_WARD_REQUIRED_FIELDS` (all 9); `_WARD_POSITIVE_INT`={beds.count,
run.num_replications}; `_WARD_NON_NEGATIVE_INT`={waiting_list.capacity} (≥0 ⇒ K=0 legal);
`_WARD_POSITIVE_NUMBER`={rate_per_day, mean_days, sd_days, horizon_days};
`_WARD_NON_NEGATIVE_NUMBER`={warmup_days} (≥0 ⇒ 0 legal). **Cross-field:** `warmup_days < horizon_days`
else fail fast. Nested LOS left to `sample_lognormal`'s ValueError.

#### Interfaces

```python
# ward.py
@dataclass  # mutable DES entity
class AdmissionRecord:
    id: int; arrival_time: float; turned_away: bool = False
    bed_start: float | None = None; discharge_time: float | None = None; los_days: float | None = None

def admission(env, beds, rng, config, record) -> Generator   # seize→bed_start→los@seize→discharge=bed_start+los→hold→release
def admission_generator(env, beds, rng, config, records, ids) -> Generator
    # Poisson mean interarrival 1/rate; record@arrival appended once;
    # turn-away test (race-free, synchronous): if beds.count+len(beds.queue) >= N+K: turned_away=True; else spawn admission
def run_ward_replication(config, rng) -> dict   # beds=Resource(N); env.run(until=horizon_days) NO drain;
    # returns {"records", "num_beds"=N, "horizon_days"=H, "warmup_days"=W}

# ward_metrics.py (PURE; imports metrics.percentile/_aggregate_field/MetricCI/MEAN_EMPTY)
@dataclass(frozen=True)
class WardKPIs:
    occupancy_rate: float; mean_admission_delay_days: float; p90_admission_delay_days: float
    turn_away_rate: float; throughput_admitted_per_day: float
    num_arrivals: int; num_admitted: int; num_turned_away: int; num_censored: int
    num_beds: int; observation_days: float
def compute_ward_kpis(run_result) -> WardKPIs
def aggregate_ward_kpis(kpis_list) -> AggregatedWardKPIs   # mean-over-reps + 95% t-CI via _aggregate_field; [] → ValueError
WARD_AGGREGATED_FIELDS = ("occupancy_rate","mean_admission_delay_days","p90_admission_delay_days",
    "turn_away_rate","throughput_admitted_per_day","num_arrivals","num_admitted","num_turned_away")
```

`main._run_ward`: `load_ward_config` → `SeedSequence.spawn` per rep → `compute_ward_kpis`; reps==1 single
block, reps>1 `aggregate_ward_kpis` CI block (reuse `_fmt_ci`). Headline e.g.
`occupancy 0.84 ± 0.01 · turn-away 3.1% ± 0.6% · mean delay 0.28 d (6.7 h)`.

#### Occupancy time-integration + warm-up (load-bearing)

Time-average busy beds over `[warmup, horizon]` / N, via per-bed-interval **overlap** (equals ∫B(t)dt):
```
W,H,N = warmup_days, horizon_days, num_beds ; obs = H - W
def _bed_days_in_window(r):
    if r.bed_start is None: return 0.0            # turned away / never admitted
    start = max(r.bed_start, W)                    # admitted during warm-up, still resident
    end   = min(r.discharge_time, H)               # resident past horizon
    return max(0.0, end - start)
occupancy_rate = sum(_bed_days_in_window(r) for r in records) / (N*obs)   # ALL records (straddlers!)
```
- **Iterate ALL records** (a patient admitted day 55, discharged day 65 contributes 60–65). Restricting
  to window-arrivals biases occupancy down.
- `occupancy ∈ [0,1]` guaranteed (≤ N busy at any instant ⇒ ∫B ≤ N·obs).
- **Delay/turn-away split** over window arrivals (`arrival_time >= warmup`), exactly one of: turned away;
  admitted (`delay = bed_start − arrival`, immediates=0, included honestly); censored (still waiting at
  horizon, excluded from delay stats). **Invariant:** `num_arrivals == num_admitted + num_turned_away + num_censored`.

**Warm-up rationale (contrast):** clinic terminating (no stationary regime, no warm-up); ward
non-terminating (has a stationary distribution but starts empty → low-occupancy transient biases
estimates down). Deleting `warmup_days` estimates steady state. Ward *needs* warm-up, clinic does not —
the teaching contrast in §7.

#### Build order

1. `config/ward_baseline.yaml` + ward validator — parses; bad fields & `warmup>=horizon` fail fast; K=0, warmup=0 accepted.
2. `ward.py` — smoke: records have arrival_time; admitted have bed_start/discharge; bed_start>=arrival.
3. `ward_metrics.compute_ward_kpis` on hand-built records — verify overlap integral (straddler + resident-past-horizon), split, invariant.
4. `aggregate_ward_kpis` — reuse `_aggregate_field`; mean-over-reps + CI-narrows.
5. `main.py --ward` — `--reps 1` and `--reps 30` exit 0; run twice ⇒ identical.
6. `tests/test_ward_validation.py` — analytic checks below.

#### Risks & trade-offs

- **Occupancy = time-average interval integral**, not per-patient mean, not bed-days/patient-count. Hand-verified.
- **Warm-up length** 60 d ≈ 8.5× mean LOS; warm-up-matters test proves it works; sensitivity sweep is a documented next step.
- **Loss-vs-delay:** hybrid so all 3 KPIs non-trivial; K=0 reduces to Erlang-B (analytic harness).
- **Days time unit** documented (delay hours in CLI).
- **Stop-not-drain:** censored residents clamped to horizon; end-effect negligible over 365 obs days.
- **Lognormal insensitivity:** Erlang-B depends only on mean LOS, so K=0 check holds despite lognormal.
- **Clinic untouched:** new modules + tests only; metrics.py imported never edited.

#### How M8 is validated (pytest rows)

| # | Check | Assertion |
|---|---|---|
| 1 | Occupancy bounded | `0 <= occupancy_rate <= 1` baseline + extremes. |
| 2 | Beds→∞ | `beds.count=1000` ⇒ turn_away_rate==0 AND mean/p90 delay < 1e-9. |
| 3 | Heavy load | small N / high rate ⇒ turn_away rises, occupancy → ~1 (>0.95). |
| 4 | **Erlang-B analytic** | `K=0`, long horizon ⇒ turn_away_rate ≈ ErlangB(N, a), a=rate·mean_LOS, within a few %. `_erlang_b` recursion in the test. |
| 5 | Determinism | same seed ⇒ identical WardKPIs/records; different seeds differ; no global np.random in ward*.py. |
| 6 | **Warm-up matters** | occupancy over [warmup,horizon] > occupancy over [0,horizon]; warm-up estimate closer to steady `a·(1−turn_away)/N`. |
| 7 | Bookkeeping | `num_arrivals == num_admitted + num_turned_away + num_censored`. |
| 8 | Carried-load (Little for beds) | `occupancy·N ≈ throughput_admitted_per_day · mean_LOS` within tol. |
| 9 | Occupancy hand-check | `compute_ward_kpis` on hand-built records (straddler + resident-past-horizon) == integral by hand. |
| 10 | Aggregation | mean over reps == statistics.mean; CI narrows; `[]` ⇒ ValueError. |

#### Baseline offered-load arithmetic

`a = 2.5·7 = 17.5` Erlang; `a/N = 0.875`. ErlangB(20, 17.5) ≈ 9.7% (pure-loss bound); with K=5 buffering,
turn-aways ≈ 2–4%, carried load ≈ 17.0 ⇒ **occupancy ≈ 0.85** with non-trivial delays — the target
"0.8–0.9 with occasional turn-aways". ~1,060 arrivals/rep over 425 days (365 post-warm-up), 30 reps for CIs.

**Advances:** `build_plan.md` **M8 — (Optional) Inpatient ward**. Standalone; reuses distributions +
metrics helpers without modifying any clinic module. Deferred: M9 + ward↔clinic coupling.
