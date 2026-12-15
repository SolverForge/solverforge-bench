# Internal clocks and the external deadline

The worker receives the parent's absolute monotonic deadline, excluding
transfer grace. Only receipt decides eligibility. An internal timer is a
request to stop, never evidence of timely receipt. Positive whole-second
interfaces get the ceiling of the remainder at dispatch; model ingestion
inside a binary can consume more time before its own timer starts.

Source audit for the repository pins. C = CVRP, E = employee, J = job shop,
H = hospital, D = delivery. Poll sites below are the earliest controls
identified in these paths, not guarantees about latency inside a phase.

| Engine and suites | Entry, preparation, clock and interruption boundary |
|---|---|
| PyVRP 0.14.1 C D | `Model.solve` / `solve.py:164–183` builds neighbours, random solution and exhaustive initial search before `IteratedLocalSearch.py:223`. Stock `MaxRuntime` starts at that first loop poll. Both adapters now use `stop_at_deadline`; a first poll after expiry returns true. Setup itself cannot be interrupted by this callback. |
| optimaru 0.18.5 C E J H D | Domain setup and move registration precede `core/optimaru/solver.hpp:207`. `StopCondition` starts `StopClock` before `build_nearby`; checks resume at subsequent construction/search stop checks. `solution/neighborhoods.hpp:23–37` has none inside the pair loop or partial sort. |
| OR-Tools 9.15.6755 C D | `constraint_solver/routing.cc:3311–3333` samples solver wall time on `SolveFromAssignmentsWithParameters` entry after building the routing model; remaining time is recomputed for search limits, enforced by search monitors. |
| OR-Tools 9.15.6755 E J H | `sat/cp_model_solver.cc:2407–2524`: `SolveCpModel` starts a reporting wall timer, handles initial parameters and input checks, then resets the actual `TimeLimit`. Presolve/search poll that limit. The earlier telemetry start is not the reset. |
| Timefold 2.9.0 C E J H D | JVM startup, parsing and solver construction precede `DefaultSolver.solveAndSummarize`. `solvingStarted:194` calls `SolverScope.startingNow:315` (`Clock.millis`); spent-limit termination polls in phase and step control. No JVM exemption. |
| HiGHS 1.16.1 C E J | `highs/lp_data/Highs.cpp:1282–1657`: `run` does matrix conversion and assessment before `optimizeModelPrepare` starts the wall timer. Presolve and optimization have limit checks. Set the fractional remainder immediately before `run`. |
| SolverForge 0.32.2 C E J H D including thread variants | `do_solve` parses and builds a plan before `start_session` in `solverforge-solver/src/solver/session.rs`. Scope elapsed time uses the solving start; in-phase limits are installed before phase execution. Construction/search check termination, not adapter parsing. |
| solverforge-py 0.8.2 C E J | `Solver.solve` resolves schema/config and `src/solver/api.rs` imports the solution before dynamic execution enters the native session above. Same elapsed termination contract and seconds overlay. |
| VROOM 1.15.0 C | CLI loading precedes `Input::solve` (`src/structures/vroom/input/input.cpp:1213–1258`); elapsed loading is deducted from the wall timeout. Heuristics may still run at zero; search deadline checks do not preempt them. |
| rustvrp 1.25.0 C | CLI deserialization precedes configuration. `rosomaxa` 0.9.0 `evolution/config.rs:262` builds `MaxTime`; `termination/max_time.rs:24–47` starts `Timer` at construction and polls elapsed seconds at termination checks. This is separate from any initial solution quota. |
| hygese 0.1.0 C | `solve_cvrp` hands a relative time to the C interface. Candidate upstream HGS-CVRP v2.0.0 `Params.cpp:23` starts CPU `clock()` after wrapper setup; `Genetic.cpp:11` polls it in the loop. Exact vendored native revision unresolved; neither CPU timing nor the first native poll is attested for the wheel. |

These are source paths, not measurements of productive search or a claim
that historical binaries were reconstructed. Keep the parent cutoff for all
engines, including those with no interrupt API.
