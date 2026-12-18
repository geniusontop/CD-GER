# Routing larger and repeated demand lists

The [schedule](protocol.json) lists 20 runs of the production planner. All 14 workloads from the [formulation study](../formulations/README.md) receive two seconds each. Two of those workloads also receive ten seconds. Two further grid workloads, described below, each receive separate two- and ten-second runs. Every repeated request carries one unit and can choose its own shortest path.

## Larger grids

Let `a = floor(sqrt(n))` and `b = ceil(n/a)`. Start with the four-neighbor grid of `a` rows and `b` columns, with no wrap-around. Give vertex `(row, col)` the zero-based integer label `row*b + col`. Retain exactly labels `0` through `n - 1` and the edges between them.

| Vertices | Bounding grid | Rows retained | Edges | Distinct ordered demands | Copies per demand | Unit requests |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 512 | 22 × 24 | 21 full rows and the first 8 vertices in the last row | 978 | 512 | 5 | 2,560 |
| 1,024 | 32 × 32 | All 32 rows | 1,984 | 1,024 | 2 | 2,048 |

The 512-vertex construction deletes labels 512 through 527 from the original 528-vertex rectangle. The grid edges are deterministic. For each size, the demand generator visits sources `s = 0, ..., n - 1` in order and draws one integer offset uniformly from 1 through `n - 1`. Its destination is `(s + offset) % n`. The distinct sources give distinct ordered pairs, although destinations can repeat. The complete list is then repeated with multiplicity `m` as shown above.

Both grids use seed 184761. [The runner](../../diagnostics/scale.py) specifies that seed and both limits, shuffles the 20 job entries with Python's `Random(97038)`, and writes the schedule and source hashes before warm-up or timed runs. This was a follow-up to the earlier studies. The seed was fixed for these recorded measurements before the corresponding results were generated. For exact reproduction, NumPy 2.2.6 seeds the destination draws with `SeedSequence([120626, n, 184761, 0])` and `default_rng`. A separate `default_rng([621351, n, m, 184761])` permutes the `n*m` request indices for processing. The problem instance and request order are identical at the two deadlines.

## Measurements and proofs

On the 512-vertex grid, at both deadlines the planner returned peak 77 and an integer Hall lower bound of 75. On the 1,024-vertex grid it returned peak 45 and a Hall lower bound of 44. All four runs reached their external deadline. Paths and lower-bound witnesses arrived before the cutoff, leaving the true optima in [75, 77] and [44, 45], respectively. A separate constructed graph also has 1,024 vertices. For its 168 distinct requests repeated four times, greedy routing attained peak 84 and matching proved 84 optimal.

The clock starts after input generation, compilation on a fixed warm-up case and the worker readiness handshake. It includes case-specific preprocessing, routing, bound and witness computation, route verification and delivery to the supervising process. A worker and supervisor share one logical CPU. Each workload and time limit has one timed observation. [The results table](runs.csv) records the last available bound, peak, timing and termination outcome. Peak worker memory is available only after normal completion and includes the inherited interpreter and libraries.

## Reproduce the inputs and check the saved runs

With the dependencies installed, run the following from the repository root. It regenerates the inputs and request orders, then checks the saved routes, loads and integer evidence. It does not call the routing solver.

```bash
python - <<'PY'
import gzip
import json
from pathlib import Path
from diagnostics.scale import check, make_case

directory = Path("data/routing_scale")
schedule = json.loads((directory / "protocol.json").read_text())["order"]
for index, (key, seconds) in enumerate(schedule):
    with gzip.open(directory / f"run-{index:02d}.json.gz", "rt") as stream:
        saved = json.load(stream)
    case = make_case(key)
    assert saved["case"] == case
    assert saved["run"]["budget_s"] == seconds
    result = check(case, saved["run"])
    print(key, seconds, result["lower"], result["peak"], saved["run"]["outcome"])
PY
```

To collect new timings, choose a fresh output directory and run `python diagnostics/scale.py --cpu 2 --out my-scale-runs`. CPU 2 was used for the archived measurements. Select a permitted logical CPU on another host. The new directory receives its own protocol, run records and results table. Hardware, library versions and operating-system scheduling can change timed results.
