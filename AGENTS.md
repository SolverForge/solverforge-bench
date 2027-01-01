# Repository Guidelines

## Project Structure & Module Organization

- `pyproject.toml` declares shared Python dependencies and package discovery.
- `README.md` is the operator guide. `WIREFRAME.md` is the as-built
  repository/data-flow map. Keep both aligned with this file when public
  behavior or structure changes.
- `.github/workflows/ci.yml` contains the GitHub-hosted CI workflow.
  `.forgejo/workflows/ci.yml` contains the local Forgejo CI workflow.
  `.forgejo/workflows/refresh-references.yml` re-reads the official reference
  sources weekly and opens a review pull request when upstream moved. Keep
  the exact SolverForge registry versions and committed adapter lockfiles
  aligned. The Rust jobs run Cargo checks with `--locked`; the Python jobs must
  create the root `.venv` with `make install-python-deps` before parity
  validation.
- `src/solverforge_bench/` contains the shared benchmark framework. CLI,
  TOML configuration, registry, exact run-matrix attestation, solver runtime
  provenance, timing, overshoot calculation,
  watchdog containment, result rows, CSV writing, production logging, solver
  stdout/stderr capture, and optional PostgreSQL persistence belong here, not
  in problem-specific scripts.
- `src/solverforge_bench/presentation/` contains the terminal presentation
  layer. Display modes, theme, formatting, typed events, run state, result
  classification, per-suite presentation metadata, the live dashboard, the
  plain reporter, permanent summary reports, and the run-scoped journal
  transport belong there. It is a consumer of benchmark state; adapters and
  problem scripts never render.
- `migrations/` contains SQLx-compatible PostgreSQL migrations for benchmark
  warehouse tables and display views.
- `benchmark.example.toml` documents the current TOML configuration surface for
  shared run settings, benchmark-specific filters, and PostgreSQL options.
- `benchmark.nightly.example.toml` documents the combined nightly benchmark job
  configuration.
- `list-variable/cvrp/` contains the canonical CVRP benchmark imported from `~/hack/cvrp_solver_comparison`, with source in `src/cvrp_bench/` and instances under `data/X/`.
- `scalar-variable/employee-scheduling/` contains the nurse rostering benchmark, with source in `src/employee_scheduling_bench/` and INRC2 datasets under `data/inrc2/`.
- `scalar-variable/job-shop-scheduling/` contains the JSPLIB job-shop
  scheduling benchmark, with source in `src/job_shop_bench/`, instances under
  `data/jsplib/`, a SolverForge Rust/PyO3 adapter under
  `solver/solverforge_jssp/`, a Timefold Java adapter under `solver/timefold/`,
  an OR-Tools C++ CP-SAT adapter under `solver/ortools/`, and an optimaru C++
  adapter under `solver/optimaru/`.
- `huge-scale/hospital-scale/` contains the huge-scale category benchmark:
  synthetic hospital rostering with the solverforge-hospital ruleset at up to
  100,000 shifts and 10,000 employees. Source lives in `src/hospital_scale_bench/`,
  the hash-pinned generated corpus and hidden witnesses under `data/hospital/`,
  a SolverForge Rust/PyO3 adapter under `solver/solverforge_hospital/`, a
  Timefold Java adapter under `solver/timefold/`, and an OR-Tools C++ CP-SAT
  adapter under `solver/ortools/`, and an optimaru C++ adapter under
  `solver/optimaru/`. It compares native `solverforge`, `timefold`, `ortools`,
  and `optimaru`.
- `huge-scale/delivery-scale/` is the second huge-scale benchmark: synthetic
  delivery routing with time windows under the solverforge-deliveries ruleset
  at 10,000 stops. Source lives in `src/delivery_scale_bench/`, the hash-pinned
  corpus and hidden witnesses under `data/deliveries/`, a SolverForge Rust/PyO3
  adapter on the stock routing model under `solver/solverforge_deliveries/`, a
  Timefold Java adapter under `solver/timefold/`, an OR-Tools C++ routing
  adapter under `solver/ortools/`, a PyVRP adapter in `solver/pyvrp.py`, and
  an optimaru C++ adapter under `solver/optimaru/`. It compares native
  `solverforge`, `timefold`, `ortools`, `pyvrp`, and `optimaru`.
  20,000 stops is the ceiling
  of SolverForge's dense routing matrices on this host; do not raise it.
  Corpus hashing and gzip JSON encoding for both huge-scale suites live in
  `src/solverforge_bench/corpus.py`.
- `dash/` contains the read-only Rails 8 benchmark dashboard. It reads the
  PostgreSQL warehouse views (`latest_benchmark_runs`, `benchmark_result_facts`,
  `latest_benchmark_result_facts`) and owns no benchmark data. Rails framework
  metadata lives in local SQLite under `dash/storage/`; `dash/storage/`,
  `dash/log/`, `dash/tmp/`, and `dash/config/master.key` are runtime state and
  must never be committed. The warehouse URL comes from `BENCH_DATABASE_URL`
  or the root Makefile's `DATABASE_URL`; never commit warehouse credentials.
- `archive/` holds previous reports and older standalone scripts; do not treat it as active source.

## Build, Test, and Development Commands

- `python3.14 -m venv .venv && . .venv/bin/activate && pip install -e .`
  creates the single repository virtualenv used by all benchmark commands.
- `make install-python-deps` creates or refreshes that root `.venv` from the
  Makefile.
- The CVRP, employee-scheduling, job-shop, hospital-scale, and delivery-scale native
  SolverForge adapters are pinned to the published SolverForge `0.32.2` crates and committed registry
  lockfiles. A git-locked SolverForge dependency reports
  `<version>+git.<commit>` in provenance. The `solverforge-py` adapters use the
  exact published `solverforge==0.8.2` Python wheel.
- `make thread-study` runs native SolverForge against itself at 1, 2, and 4
  move threads (`benchmark.thread-study.toml`) with every run pinned to
  `THREAD_STUDY_CPUS`, and writes `build/thread-study/report.md`. The
  `solverforge-t<N>` variants stay out of every `DEFAULT_METHODS`; never
  publish them beside other solvers.
- Benchmark run targets pin the shared harness with one physical core per
  suite: `CVRP_BENCH_CPU`, `EMPLOYEE_BENCH_CPU`, `JOBSHOP_BENCH_CPU`,
  `HOSPITAL_SCALE_BENCH_CPU` and `DELIVERY_SCALE_BENCH_CPU` default to the
  first logical CPU of physical cores 1 to 5 as `lscpu -p=CPU,CORE` lists them
  (0, 2, 4, 6, 8 on this host). Never default two suites to hyperthread
  siblings: they share execution units and caches and skew each other's
  results. They also set `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, and
  per-CPU `BENCH_LOCK` values so different suites can run in parallel while
  accidental same-CPU runs serialize. `BENCH_CPU=<n>` intentionally forces all
  suites onto one CPU.
- `make validate-cvrp` validates all bundled CVRP `.vrp`/`.sol` pairs.
- `make build-cvrp` builds Python dependencies plus CVRP Timefold, SolverForge,
  OR-Tools, and optimaru integrations.
- Every suite's `optimaru` adapter compiles optimaru from its open-source PyPI
  sdist, pinned by `OPTIMARU_VERSION` and checked against
  `OPTIMARU_SDIST_SHA256` in the Makefile, through
  `cmake/OptimaruEngine.cmake`. Never switch it to a prebuilt wheel or the
  hosted optimaru API.
- `make bench-cvrp-quick` builds CVRP native integrations, installs the exact
  SolverForge Python binding release, and runs a small sample. It uses the
  default CVRP solver set, including both native `solverforge` and
  `solverforge-py`.
- `make bench-cvrp-quick-db` does the same quick CVRP run, applies database
  migrations first, and persists the run to PostgreSQL.
- `make bench-cvrp-solverforge-quick` runs only SolverForge CVRP on three instances with 1s and 10s limits.
- `make bench-cvrp-solverforge-quick-db` persists that same SolverForge-only
  CVRP smoke path after applying migrations.
- `make build-employee-scheduling` builds Python dependencies plus employee
  Timefold, SolverForge, OR-Tools, and optimaru integrations.
- `make bench-employee-scheduling-quick` runs a small INRC2 sample.
- `make bench-employee-scheduling-quick-db` does the same quick
  employee-scheduling run, applies database migrations first, and persists the
  run to PostgreSQL.
- `make bench-employee-scheduling-solverforge-quick` runs only SolverForge on
  the same quick employee-scheduling sample.
- `make bench-employee-scheduling-solverforge-quick-db` persists that same
  SolverForge-only employee-scheduling smoke path after applying migrations.
- `make validate-job-shop-scheduling` validates the bundled JSPLIB manifest and
  parser output.
- `make build-job-shop-scheduling` builds the SolverForge JSSP Python extension,
  the Timefold JSSP fat JAR, and the native OR-Tools and optimaru JSSP
  executables.
- `make bench-job-shop-scheduling-quick` runs the JSPLIB quick group for
  `solverforge`, `solverforge-py`, `timefold`, `ortools`, `highs`, and
  `optimaru` at 1s and 10s limits.
- `make bench-job-shop-scheduling-quick-db` does the same quick
  job-shop-scheduling run, applies database migrations first, and persists the
  run to PostgreSQL.
- `make validate-hospital-scale` checks the hospital-scale corpus reproduces
  byte-for-byte from its generator and that every hidden witness is
  hard-feasible. `make validate-hospital-scale-model-parity` checks that every
  solver model carries the validator's ruleset. `make build-hospital-scale`,
  `make bench-hospital-scale-quick`, and `make bench-hospital-scale` (with
  `-db` variants) build and run the suite. Every run uses one 300-second
  budget.
- `make validate-delivery-scale`, `make validate-delivery-scale-model-parity`,
  `make build-delivery-scale`, `make bench-delivery-scale-quick`, and
  `make bench-delivery-scale` (with `-db` variants) do the same for
  delivery-scale, also at one 300-second budget.
- `make bench-nightly-db` is the cronable nightly entrypoint: it builds all
  benchmark stacks, applies migrations once, then invokes the canonical root
  harness directly in two waves: hospital-scale and delivery-scale first,
  then CVRP, employee scheduling and job-shop scheduling once both have
  finished. Every suite runs on its own physical core; never let two suites,
  or a suite and another workload, share one. It
  uses `benchmark.nightly.example.toml` by default and persists all runs to
  PostgreSQL.
- `make bench-nightly-manual` uses the cron job's `benchmark.nightly.toml`
  and nonblocking lock, with stdout and stderr sent to the console.
- `make validate-employee-model-parity` verifies that the employee-scheduling
  validator, OR-Tools model, Timefold model, and SolverForge model encode
  the same hard-feasibility clauses, candidate domains, and soft objective
  weights.
- `make bench-cvrp`, `make bench-employee-scheduling`, and
  `make bench-job-shop-scheduling` run the broader benchmark suites and may
  take longer.
- `make db-check`, `make db-create`, `make db-migrate`, and `make db-reset`
  check, create, migrate, and reset the PostgreSQL benchmark warehouse
  configured by `DATABASE_URL`, or `BENCH_DATABASE_URL` when `DATABASE_URL` is
  unset. The default URL is `postgresql://postgres@localhost/solverforge_bench`.
  `make db-reset` passes `DB_RESET_FLAGS ?= -y -f` to SQLx by default.
- `make dash-setup`, `make dash-server`, `make dash-warehouse-check`,
  `make dash-smoke`, and `make dash-test` delegate to `dash/Makefile` with the
  root warehouse URL for the read-only Rails dashboard.
- `make normalize-results INPUT=... OUTPUT=...` normalizes generated global CSV
  artifacts through Polars. Pass `ARGS="--format ndjson"` for NDJSON output.
- `PYTHONPATH=src:list-variable/cvrp/src:scalar-variable/employee-scheduling/src:scalar-variable/job-shop-scheduling/src .venv/bin/python3 scripts/run_benchmark.py <benchmark>` runs the unified root harness directly.
- Add `--config benchmark.example.toml` or `BENCH_CONFIG=benchmark.example.toml`
  to load TOML configuration. Command-line options override TOML values.
- Use `--run-kind quick|candidate|tag` for benchmark classification. `tag`
  requires `--release-tag`. Use `--nightly` independently for scheduled cron
  runs; nightly runs can be quick, candidate, or tag runs.
- Use `--log-level`, `--log-dir`, `--log-file`,
  `--show-solver-output|--no-show-solver-output`, and
  `--capture-solver-output|--no-capture-solver-output` for logging behavior.
  Logging policy belongs to `src/solverforge_bench/`, not to benchmark adapters.
- Use `BENCH_ARGS` to append child harness options to normal benchmark Make
  targets. Use `NIGHTLY_ARGS` for `make bench-nightly-db`; if `NIGHTLY_ARGS`
  includes `--config`, it overrides the Makefile's nightly config selection.

## Coding Style & Naming Conventions

Use 4-space indentation, `snake_case` functions and modules, and type hints
where they clarify benchmark contracts. In CVRP, keep domain models in
`domain/models.py`, validation in `domain/utils.py`, and solver adapters in
`solver/<name>.py`. In employee scheduling, keep loaders in `loader.py`,
validation in `validation.py`, and solver adapters in `solver/<name>.py`. In
job-shop scheduling, keep the JSPLIB loader in `loader.py`, strict schedule
validation in `validation.py`, Pydantic-serializable returned schedule models in
`domain/models.py`, the solver registry in `solver/solver.py`, and native
solver implementations under their adapter directories. Adapter names should
match CLI arguments such as `solverforge`, `pyvrp`, `timefold`, or `ortools`.

## Testing Guidelines

There is no dedicated pytest suite. Treat quick benchmark targets and validation
scripts as smoke tests. For CVRP, run `make validate-cvrp` plus one quick
benchmark target. For employee scheduling, run
`make bench-employee-scheduling-quick`. For job-shop scheduling, run
`make validate-job-shop-scheduling` plus `make bench-job-shop-scheduling-quick`
or a focused root harness run with `--solver` when only one adapter changed. For
hospital-scale, run `make validate-hospital-scale`,
`make validate-hospital-scale-model-parity`, and
`make bench-hospital-scale-quick`; for delivery-scale, the matching
`*-delivery-scale*` targets. Never regenerate either corpus to make a run
look better: a generator change is a new corpus version. For PostgreSQL or run-catalog changes, also run `make db-migrate` and at least one
`*-db` dry run or smoke run. When adding a dataset or solver, include a small
deterministic run and confirm failures are solution failures, not loader or
adapter errors.

For CI or documentation contract changes, also verify Python syntax with
`python -m compileall -q src list-variable/cvrp/src scalar-variable/employee-scheduling/src scalar-variable/job-shop-scheduling/src huge-scale/hospital-scale/src huge-scale/delivery-scale/src scripts`,
run `make verify-benchmark-contracts` (which includes the presentation unit
suites), run `make verify-benchmark-presentation` for any change to
`src/solverforge_bench/presentation/` or `scripts/render_presentation_fixtures.py`,
run `make verify-fair-start`, run
`make verify-solverforge-config-parity`, and parse `benchmark*.toml` with
`tomllib` or an equivalent TOML parser.

After changing `solverforge-py` adapters, Python-binding runtime behavior, or
benchmark fairness logic, run `make install-python-deps`,
`make verify-benchmark-contracts`, `make verify-fair-start`,
`make verify-solverforge-config-parity`, and
`make verify-solverforge-py-guardrail-contract`, then
`make verify-solverforge-py-smoke`. Before a release or public benchmark claim,
also run
`make verify-solverforge-py-comparison`. Do not run `make bench-nightly-db` for
this gate unless explicitly requested, and do not commit generated guardrail
CSV, log, summary, or solution artifact files.

## Commit & Pull Request Guidelines

Use concise Conventional Commit subjects, for example `docs: add contributor guide` or `fix: correct cvrp validation`, with a body when behavior or interpretation changes. Pull requests should describe the scenario, commands run, generated files, and solver/runtime assumptions. Avoid committing generated CSVs unless they are intentional evidence artifacts.

## Agent-Specific Instructions

Keep changes tightly scoped. For documentation-only requests, update
documentation only; do not modify solver adapters, benchmark runner behavior,
generated result handling, CI, or build flow. When the request names
`README.md`, `AGENTS.md`, or wireframes, include root `README.md`, root
`AGENTS.md`, root `WIREFRAME.md`, and any additional tracked `WIREFRAME.md` or
`wireframe.md` files in the audit. For benchmark execution changes, preserve one
shared framework: problem adapters may load data, create solvers,
validate/evaluate solutions, and expose native fields, but must not own
orchestration loops, timing policy, watchdog policy, CSV policy, TOML
configuration policy, logging policy, solver-output capture policy, or
PostgreSQL persistence policy. The nominal benchmark budget is not a hard kill
deadline; preserve late returned solutions and record overshoot. Only the
separate watchdog may terminate runaway processes.
Terminal presentation is shared-framework policy. When changing
`src/solverforge_bench/presentation/`, the runner event emission, the Make
display wiring, or `scripts/run_benchmark_display.py`: the presentation layer
consumes recorded state and never owns orchestration, timing, watchdog, CSV,
TOML, solver-output capture, or persistence policy. Never render inside the
pinned benchmark process (the renderer is a separate unpinned process fed by a
run-scoped journal; direct harness runs degrade to the plain reporter), never
derive presentation state by parsing production logs or solver output, never
re-implement `wall-110-v1` credit or site ranking in the terminal, never let a
renderer failure change a benchmark outcome or its exit status, and keep
redirected/cron output byte-compatible with the machine contract
(`<csv>`, `log_path=`, `postgres_run_id=` lines). Statistics come from
`presentation/metrics.py` over recorded rows only: pending attempts never
count as losses, huge-scale suites carry no reference value, and
`solverforge` and `solverforge-py` stay separate. Verify with
`make verify-benchmark-contracts` and `make verify-benchmark-presentation`.

Keep public ranking eligibility separate from containment. Under `wall-110-v1`
the site credits only workers finishing within 110% of the requested budget
(inclusive) without a watchdog kill. Preserve late evidence and denominators.

Benchmark fairness is part of the architecture, not an optional benchmark knob.
Solvers must not receive or construct adapter-owned initial feasible schedules,
incumbent hints, hard seeds, fallback schedules, warm starts, or reference
solutions. The only acceptable initial planning state is unassigned scalar
variables or empty list variables. Every solver wrapper must return
`SolverResult`, emit a fair-start witness before invoking the actual solver, and
keep native witness checks aligned with the underlying adapter. Reference
solutions belong only in specs, validators, parity scripts, demos, and result
evaluation. Run `make verify-fair-start` when editing solver adapters, solver
specs, validators, benchmark CI, or benchmark architecture docs. For persisted
smoke runs, also run `make verify-fair-start-rows RUN_ID=<uuid>` so PostgreSQL
rows prove the runtime contract, not only the static source shape.

Native and Python SolverForge adapters keep separate configuration files for
each workload. Their parsed policies must remain semantically identical and
must retain the qualified strongest-policy hash enforced by
`make verify-solverforge-config-parity`; do not weaken one adapter to make a
comparison look equal, and do not weaken both copies to satisfy parity. The
only per-run mutation is the same termination-seconds overlay on both paths.

SolverForge Python guardrails must fail before execution when any requested
dataset selector resolves to no instance. Their CSV validation must require the
exact requested instance/time-limit/solver matrix, including whole keys for
which neither solver emitted a row. Commands stored in summaries, errors, or
PostgreSQL run metadata must redact database URL values while execution still
uses the real URL. The production-scale employee feasibility probe must cover
`n030w4`, `n050w8`, and `n080w8` at one second and reject missing,
no-solution, invalid, or hard-infeasible rows.

Every run must materialize a nonempty, duplicate-free
case/solver/time-limit matrix before solver execution. PostgreSQL runs must
persist that expected catalog, reject results outside it, and finish as
`completed` only when the observed matrix matches it exactly. Solver version
metadata must hash the actual invoked distribution, executable, native binary,
or JAR; manifest declarations alone are not runtime provenance.

Each catalog problem's official values live in a versioned `references.json`
beside its instances and are resolved through `solverforge_bench.references`; a
committed catalog must regenerate from its published source, which
`make verify-reference-catalogs` enforces. A reference carries its source and
revision and whether it is a proven optimum or a best known upper bound --
do not compare across those kinds, and do not substitute a solver's own best
result for a missing official value. Upstream sources are re-read only by
`scripts/refresh_reference_sources.py`, whose output is a reviewed diff; the
warehouse never fetches a reference itself. Every PostgreSQL run syncs the
committed catalogs through `benchmark_sync_reference_catalog` before it starts,
records the catalog version it is graded against, and pins one input hash per
matrix instance through `benchmark_record_run_instances`; that logic lives in
`src/solverforge_bench/pins.py` and the warehouse functions, not in adapters.

`publishable_benchmark_runs` and `publishable_benchmark_result_facts` have
passed the clean-commit, exact-matrix, fair-start, runtime-provenance, and
pinned-input gate.

SolverForge adapters must reject a CVRP customer assignment that is not exact,
an unassigned callback-required employee shift, and a JSSP operation that is
missing, duplicated, wrong-owner, cyclic, or otherwise unassigned. They must
not return a prior best after cancellation. Such output is a failed solver
invocation, not a solution to send to the validator. Optional employee shifts
may remain unassigned. Every hospital-scale wrapper rejects any unassigned shift
the same way; every hospital-scale shift is required. Every delivery-scale
wrapper rejects a plan that misses or repeats a delivery.

Hospital-scale and delivery-scale instances are synthetic: they carry no
reference value, and no
solver result may stand in for one. Their hidden witnesses prove feasibility
only and stay out of every solver path.

Do not reintroduce `standard-variable`, `CoverageGroup`, `coverage_first_fit`,
or benchmark-local scoring internals for employee scheduling. The active
terminology is `scalar-variable/employee-scheduling`, and the active SolverForge
adapter uses public SolverForge scalar/list APIs.
