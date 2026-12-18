# Vertex-price routing

Code and data for *Exact aggregation and load-vector characterizations for shortest-path vertex forwarding*.

This repository accompanies the manuscript on shortest-path vertex forwarding with unit demands. The planner returns one shortest path per request, counts visits only at internal vertices, and reports the largest observed load together with an instance-specific lower bound. The proof can take the form of a Hall-deficient vertex set or an integer vertex-price vector. Some cases instead rely on a numerical integer-programming bound.

The [version 1.0 software and data](https://github.com/geniusontop/vertex-price-routing/tree/vertex-price-routing-v1.0) include every workload in the four cohorts reported here, all recorded routes from the selected planner, and the available observations for six standard controls. The controls are per-demand arc MILP, common-destination MILP, linear programming with rounding and repair, Dijkstra, sampled equal-cost multipath routing, and greedy shortest-path construction with local search.

## Install and route a workload

The timed runner uses Linux process affinity and fork. The study used Python 3.10.12 on Linux x86-64. In a compatible Python environment, run the following commands from this directory.

```bash
python -m pip install -r requirements.txt
python route.py example.json --seconds 2 --trace my-run.json.gz
```

The input is a JSON object with `nodes`, an undirected `edges` list, and a `demands` list of ordered pairs. Vertices are integers from zero through `nodes - 1`. Repeated requests are allowed. An optional nonnegative `seed` controls random choices. The solver prints the paths, peak, lower bound, and available witness. If the deadline expires before delivery of a feasible route, `paths` and `peak` are null. JIT compilation and startup on a separate warm-up workload precede the measured interval. Computing distances and layers for the actual case, model construction, search, route validation and transmission to the supervisor count toward the deadline.

## Check the archived evidence

```bash
sha256sum --check SHA256SUMS
python verify.py --checksums --out regenerated-tables
python -m unittest discover
python verify_structure.py
```

The verifier independently reconstructs hop distances and shortest-path layers from the graph, checks the endpoints and every hop of every saved incumbent, and recomputes its peak. For an integer vertex-price certificate, a separate shortest-path computation checks its lower bound. For a matching certificate, the verifier counts layer occurrences forced into the supplied vertex set and independently checks the integer max-flow condition. It also checks time of receipt, solver status for infeasibility certificates, and consistency between each displayed control's route and the planner's lower bound. Numerical solver bounds retain their numerical status. The historical control file contains summary observations, so the verifier checks their consistency with the selected planner without reconstructing missing control routes.

The structural verifier independently tests shortest-path block factorization, exact projections of four flow formulations and Hall lower bounds on small graph instances.

The four main cohort files in `data` use gzip-compressed JSON Lines. Every line in those files has a `case` object and a `runs` list. Run histories carry stage timing, solver responses, verified incumbent paths and available witnesses. The `tables` directory contains one record per case and method, cohort-level scores, and paired wins, ties and losses. The file `best_control_by_case.csv` compares the planner with the lowest available control peak on each workload. Each paired comparison counts a lower peak for the selected planner as a win.

## Reproduce timing measurements

```bash
python reproduce.py --cohort primary --out new-primary.jsonl.gz
python reproduce.py --cohort earlier --limit 1 --out one-workload.jsonl.gz
```

Each method runs on the same instance in a fresh warmed worker with a two-second wall-clock deadline and a single logical CPU. The option `--cpu` sets the CPU. By default each rerun uses the methods with full traces in the requested cohort. The six standard controls can also be requested by name with `--method`. Elapsed times and outcomes near a deadline depend on software, host contention and hardware.

## Study design and reporting scope

The confirmatory comparison evaluated the selected implementation on four untouched seed blocks (193340 through 193343), both graph sizes, all four graph families and both traffic patterns. The seven methods ran in a single session on one logical CPU. The runner used fixed seeds to shuffle the workloads and, independently, the methods within each workload. The confirmation runner froze its own source, all production modules, library versions, CPU and seeds before evaluating any workload. Its 64 workloads were excluded from selection and tuning. To repeat this exact ordering use `python confirm.py --cpu 0 --out confirmation-replay.jsonl.gz`, substituting an available logical CPU.

The earlier selection comparison, labeled `primary` in the data, used four reserved seed blocks (137300 through 137303), two graph sizes (64 and 144 vertices), four graph families (grid, geometric, sparse and layered), and two demand patterns (uniform and hotspot), giving 64 equally weighted workloads. The proposed algorithm and optimization controls were frozen before this round. Their order was randomized within each workload. The three simple routing controls were timed later in a separate session on the same CPU. Each reported time is a single measurement. The software was chosen for this release after comparing frozen alternatives on this round. These outcomes therefore also informed the choice of the published implementation. Four seed blocks support descriptive comparisons.

Two cohorts were evaluated retrospectively for the selected planner. The earlier balanced 64-case study used seeds 99140 through 99143. Its control traces were recorded in separate sessions. The 480-case cohort used 30 seed blocks (4700 through 4729) with the same sizes, families and demand patterns. Five relevant control summaries survive from that study. Its original integer and linear optimization calls each had a two-second limit, while the selected planner was later evaluated with a two-second total deadline. The historical records do not contain a common-destination MILP control. Historical timing columns therefore describe different budget conventions. All 672 workloads and all outcomes for the published controls available in those cohorts are retained. The larger experiments also evaluated other research implementations. This software release reports the selected planner and the six standard controls specified above.

The solver and supporting routines were reorganized for this release. Operation bodies for the selected planner were checked against their frozen syntax trees. The equivalence tests compare saved draws, routes, peaks and lower bounds with independently generated reference fixtures from the frozen implementation. Integer-price tests check bounds against explicit path enumeration. A separate test compares the planner with direct enumeration on all 30 connected graphs of orders two through five for a test list with a repeated request. The solver and original study materials use the repository license. The guide for each external dataset gives its provenance, including the public-domain airport data used in the unordered-pair study.

## Formulation and component experiments

The [integer-flow study](data/formulations/README.md) compares four mathematical formulations of the same minimax problem. The 14 workloads include repeated requests, common destinations, and different endpoint pairs sharing internal blocks. The study includes every checked incumbent and records matrix dimensions, nonzeros, CSR storage and separate timings. Its limits of 2, 10 and 30 seconds apply to individual solver calls. The production routing experiments use a total wall-clock limit.

The [component study](diagnostics/README_ablation.md) measures the effect of disabling matching and its guided repair, the integer-price update, or overload displacement, one at a time. The main planner and original confirmation records are unchanged. The [common-reference table](tables/common_reference.csv) counts workloads on which a method reached the known optimal peak, whether or not that method proved optimality. A numerical solver closure and an integer-arithmetic witness are reported separately.

The structural checks enumerate vertex sets and compute the largest ratio of forced block occurrences to set size. Under the shared-entrance condition they compare that exact rational value with a reconstructed fractional routing and a binary-price certificate, then compare its ceiling with integral route enumeration. Of 4,923 two-request atlas workloads, all satisfy the condition, 48 share vertices across distinct types, and none has a multilayer block. A separate example with two overlapping multilayer types has layer-matching bound 1, fractional optimum 3/2 and integer optimum 2. The eight-vertex example outside the condition has values 1, 1 and 2, respectively.

```bash
python diagnostics/structural_examples.py
python diagnostics/reference_peaks.py --out regenerated-tables
python diagnostics/ablation_results.py --out regenerated-tables
```

For a custom workload, the command-line report retains two lower bounds from events delivered before the deadline. `verified_lower` is supported by zero, the counting bound, a Hall set or integer prices. Its source and any witness are retained even if a solver gives a stronger numerical value. `solver_lower` is the strongest reported numerical lower bound, including an optimal relaxation objective, a finite integer dual bound or infeasibility at a cap one below the incumbent. It is null when the solver supplied no bound. Integer evidence is replayed independently after the clock. The `--verify` option also rechecks every delivered route and the full event history. If a route is available, `[verified_lower, peak]` is the rigorous interval. The field `lower` reports the stronger available lower endpoint, and `certification_kind` distinguishes an integer proof, a solver-dependent closure and an open gap.

## Larger routing workloads

The [scaling study and replay instructions](data/routing_scale/README.md) describe the workloads, seed streams, timing schedule and independent checks. The 512-vertex graph starts as a 22 × 24 four-neighbor grid and retains the first 512 row-major vertices. It has 21 complete rows and eight vertices in the final row. The 1,024-vertex grid is the complete 32 × 32 grid. Both use seed 184761, specified in the study script and recorded in the schedule before the timed runs. One uniformly drawn destination per source gives 512 and 1,024 ordered pairs. Repeating the respective lists five and two times gives 2,560 and 2,048 unit requests.

At both the two- and ten-second total deadlines the planner returned a verified peak of 77 with an exact lower bound of 75 on the smaller grid, and a verified peak of 45 with an exact lower bound of 44 on the larger grid. On the separate constructed 1,024-vertex shared-block graph, the planner certified peak 84 for 672 requests within two seconds. The [case-level measurements](data/routing_scale/runs.csv) include each run's termination outcome.

## Shared entrances, capacity regions and follow-up comparisons

The shared-entrance result applies to individual vertex capacities. On this class, applying the feasibility test to a proposed load vector of the required total weight decides whether that vector is attainable. The diagnostic enumerates admissible loads on an overlapping multilayer fixture and checks their subset inequalities and split-network flows. It also tests the complete-interface property of distance-hereditary interval layers.

```bash
python diagnostics/class_checks.py
```

The [certification controls](data/review_controls/README.md) rerun the per-demand LP with integer-price verification and greedy search with Hall verification. The same guide reports how often the theorem applies on the 64 confirmation workloads, the exact gaps and timing distributions by graph family and size. The [higher-demand and formulation experiments](data/review_stress/README.md) include complete ordered-pair traffic, connected integrality-gap instances, shared and reversed blocks, a directed origin–destination pooling baseline, and substitution of three matrix representations into the LP and integer stages of the same planner. Each study provides its fixed schedule, measured records and replay commands.

The [parameter sensitivity experiment](data/sensitivity/README.md) varies one published setting at a time and retains the 256 timed event histories. The published method and its six original controls are those used in the frozen confirmation comparison. The additional measurements use the study designs described in their respective guides.

## Structural scope, pair reversal and repeated timing

The [shared-entrance study](data/entrance_study/README.md) checks the two block examples, the rooted recognition test for complete intervals, and the frequency of multilayer sharing on connected atlas graphs and three recorded network topologies. The [unordered-pair study](data/od_pooling/README.md) distinguishes reversing whole requests from sharing internal blocks on constructed workloads and a recorded U.S. airport service network with synthetic demand lists.

The [repeated LP comparison](data/repeated_lp/README.md) measures vertex-price routing alongside per-demand and common-destination LP rounding with integer-price certificates. The [computational details](docs/computational_details.md) give implementation settings, validation rules and the earlier studies described more briefly in the paper.
