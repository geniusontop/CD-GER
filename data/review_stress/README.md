# Stress workloads and choice of flow formulation

These exploratory experiments were specified after the original confirmation study. The scripts wrote separate fixed schedules and source hashes before warm-up and measurement. Each setting has one observation on logical CPU 2 of an Intel Core i7-6820HQ with one solver thread. The new studies reuse the production solver, input-generation routines and independent path checks.

## Routing under a hard deadline

The ten workloads each received independent two- and six-second runs of vertex-price routing. The supervisor enforces a total deadline from the readiness handshake, including case-specific preprocessing, constructing routes and models, all solver calls, checking the returned route and transmitting events. Five of the workloads also received two seconds each with ordered or reversible block matrices substituted at the actual model-construction step of the same algorithm. The LP, residual-flow step, capped integer fallback, matrix-specific route decoder and integer-price verifier then use the chosen formulation. Every other stage, deadline rule and input is common. A matrix choice only affects a run that reaches model construction. The record-level `matrix` field identifies this choice. The production model event still carries its original fixed label.

The [schedule](routing_protocol.json) fixes the order of all 30 runs. Each compressed record includes the input, demand order, method setting, every received route and lower-bound event, and the termination status. [The results](routing.csv) give the verified peaks, bounds, matrix columns when built and solver statuses in call order. An empty model count means that the model event did not arrive by the deadline. An open bound can coexist with an independently verified routing. A solver-dependent lower bound is identified separately.

The four grid and sparse workloads use seed 731401 with one uniformly drawn nonself destination per source, followed by three copies of each request. The two square four-neighbor grids contain 400 and 900 vertices. The two sparse graphs have 512 and 1,024 vertices and use the original connected sparse generator. On complete ordered all-pairs traffic, the 6 × 6 and 8 × 8 grids contain 1,260 and 4,032 requests. Each workload uses a fixed permutation of its request indices.

| Workload | Vertices | Requests | Lower and upper at 2 s | Lower and upper at 6 s |
|---|---:|---:|---:|---:|
| 20 × 20 grid, tripled | 400 | 1,200 | 40–41 | 40–41 |
| 30 × 30 grid, tripled | 900 | 2,700 | 62–64 | 62–64 |
| Sparse, tripled | 512 | 1,536 | 48–48 | 48–48 |
| Sparse, tripled | 1,024 | 3,072 | 75–75 | 75–75 |
| 6 × 6 grid, all pairs | 36 | 1,260 | 114–114 | 114–114 |
| 8 × 8 grid, all pairs | 64 | 4,032 | 294–295 | 295–295 |
| Four gap gadgets | 32 | 8 | 2–2 | 2–2 |
| 24 gap gadgets, tripled | 192 | 144 | 4–4 | 4–4 |
| Eight overlapping-type gadgets | 104 | 32 | 2–2 | 2–2 |
| Two tracks, mixed directions | 56 | 64 | 32–32 | 32–32 |

The two gap-family closures use a numerical capped-MILP infeasibility status. Independent exact proofs for these specific constructed inputs follow below. All other closed runs in this table have integer-arithmetic evidence from the planner. The largest all-pairs case supplied a route at peak 295 in two seconds. Its Hall witness bounds the optimum below by 294. At six seconds an integer-price witness closed the remaining unit. Across the five representation substitutions all three settings delivered the same peak and lower bound on each input. On the 6 × 6 all-pairs grid the destination, ordered and reversible settings closed peak 114 in 0.235, 0.709 and 0.320 s using 2,041, 13,733 and 6,933 columns, respectively. The 512-vertex sparse input closed by matching before any matrix construction.

## Fixed-cap and LP experiments

Each of five representations receives the same uncapped peak-minimization LP and the same peak-minimization integer model with an externally fixed upper bound. Their common lower bound is zero. All 50 solver calls have a two-second solver-only limit. The [protocol](formulation_protocol.json) defines the imposed caps and order. These are standalone stages, independent of the production routing calls above. They receive no starting route. `Directed OD` pools all requests with the same ordered terminal pair, constructs one whole shortest-path network per such pair, and assigns its decoded integral traversals to the individual copies. It uses the same whole-demand network representation as `Per-demand` before pooling.

[Stage results](formulations.csv) give matrix dimensions, solver status, bound provenance, objective, verified integer route peak and individual stage timings. The total clock runs from input generation through independent checking. LP timings include computing an integer-price witness from the capacity marginals and replaying it, when available. Integer incumbents are checked against the original constraints, decoded, and checked against graph distances, edges and the entire load vector. Records store every nonzero arc value needed for replay, plus the prices when available. LP optimal status and fractional-vector feasibility retain the solver's floating-point tolerances. The raw `numerical_dual` field contains SciPy’s `mip_dual_bound`. Use it only for integer solves. Some LP records carry SciPy’s default zero here. The LP columns with interpretive meaning are the objective at optimal solver status and the independently recomputed `verified_price_lower`, which bounds the integer optimum. Input generation, preparation and verification can take substantially longer than the solver call on pooled models.

| Formulation | Common sink | Shared middle layers | Two tracks in mixed directions |
|---|---:|---:|---:|
| Per-demand | 5,168 | 29,569 | 1,665 |
| Directed OD | 5,168 | 7,393 | 417 |
| **Destination** | **467** | 7,057 | 385 |
| Ordered block | 5,167 | 721 | 53 |
| **Reversible block** | 5,167 | **697** | **27** |

Counts include the peak variable. The common-sink and shared-middle workloads reproduce the first seeded common-sink example and the largest repeated shared-block example from the earlier formulation study. The shared-middle instance has 168 distinct terminal pairs and 672 requests. Relative to ordered pooling, reversal alone removes 24 of 721 columns (3.33%). In the mixed-direction tracks it removes 26 of 53 columns (49.06%). On the shared-middle case all pooled LPs attained objective 84 and all pooled integer models returned a verified peak of 84 at cap 84. The per-demand solver reached both time limits without an incumbent. On the common-sink instance all five LPs returned 15.5 and the five integer solves returned peak 16. These observations support different representation choices in different workload structures.

## Exact optima for the controlled examples

The gap family joins copies of the paper's eight-vertex example in a chain by bridges between their first sources. Each request stays within one copy. Leaving it and returning would traverse the same bridge twice. Each of the two demand types has two possible internal tuples. Regard the four transit vertices as a 2 × 2 array. One type chooses between rows and the other between columns. With multiplicity `m` for each type in each gadget, the total of `4m` visits gives a fractional lower bound `m` within each copy. Splitting each type equally between its options attains it. The integer peak is the largest row count plus the largest column count, exactly `2 ceil(m/2)` after balanced assignments. Thus the 4-copy instance with `m = 1` and the 24-copy instance with `m = 3` have fractional/integer optima 1/2 and 3/4, respectively. In the 24-copy standalone experiment, all five LPs returned 3 and all five capped integer calls reported infeasibility at 3.

The overlap workload joins eight copies of the paper's graph with two multilayer types sharing an entrance, using the same bridge construction. Each copy has fractional optimum 3/2 and integer optimum 2. In the two-track example, the tracks each have twelve vertices. Sixteen distinct pairs have access to both tracks in opposite directions for alternate pairs, with four copies of each pair. Every shortest path uses one entire track. Splitting the 64 requests equally between them attains the unavoidable peak 32. The executable checker enumerates each relevant local shortest-path set in the connected graphs and checks the attained loads.

## Reproduce

Use the versions in the repository requirements. From the release root, these checks regenerate inputs, validate the saved solutions and reproduce both CSV summaries without rerunning the timed solvers.

```bash
python diagnostics/stress_witnesses.py
python diagnostics/stress_formulations.py --verify --out data/review_stress
python diagnostics/stress_routing.py --verify --out data/review_stress
```

To collect fresh measurements, use a fresh directory and an available logical CPU.

```bash
python diagnostics/stress_formulations.py --cpu 2 --out new-stress
python diagnostics/stress_routing.py --cpu 2 --out new-stress
```
