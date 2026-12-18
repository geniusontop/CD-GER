# Repeated timing and the common-destination LP control

All 64 original confirmation workloads were reused in this follow-up. Each of three methods ran on each workload three times, for 576 runs. The methods were vertex-price routing, the per-demand LP rounding comparator with integer prices, and a common-destination LP rounding comparator with the same price check. Each fresh worker shared a single logical CPU with its supervisor, with separate warm-up excluded. The two-second deadline includes case-specific preprocessing, model assembly, solving, rounding and local repair, route and witness calculation, and delivery to the supervisor. The LP call reserves any remaining allowance according to the original control's rule. Replaying the saved evidence is outside the clock.

The runner writes the complete workload and within-workload method order to `protocol.json` before warm-up and collection. Each repetition uses a new deterministic shuffle. All three methods receive the same graph and original indexed request order. For each case and method the routing seed is held fixed across repetitions. This design measures elapsed-time variation on the same inputs and stochastic choices. It reuses the previously identified confirmation cases and the same host for three repetitions.

## Paired results

| Method | Optimal routings / 192 trials | Integer-exact optima / 192 trials | Workloads certified in all three runs / 64 | Median of workload medians (ms) |
| --- | ---: | ---: | ---: | ---: |
| **Vertex-price routing** | **192** | **192** | **64** | **21.6** |
| Per-demand LP rounding with prices | 186 | 162 | 54 | 69.3 |
| Common-destination LP rounding with prices | 183 | 167 | 55 | 61.2 |

The common-destination LP certified 55, 56 and 56 cases in consecutive repetitions. It found 61 optimal routes in each. The per-demand LP certified 54 and found 62 in each. One per-demand trial reached the external deadline. All 576 trials delivered a feasible route. Across the 64 workload-specific median times, the interquartile intervals in table order were 10.6–31.8, 31.4–340.7 and 34.4–120.8 ms. The median of the within-workload time ranges was 2.6, 4.5 and 5.3 ms in the same order.

## Rounding pooled fractional flows

The destination formulation pools all injections sharing a destination in a directed acyclic graph of hops decreasing the distance to that destination. For each indexed request the sampler starts at its original source. At a reached tail with positive outgoing flow, it chooses a downhill arc with probability equal to the arc's fractional flow divided by the total outgoing flow there. Requests are sampled independently. In descending hop-distance order, the expected number of visits reaching each tail, together with its source injections, equals its total outgoing flow by conservation. Thus the expected flow on each represented arc equals its fractional LP flow. Each realized path is a shortest path and the final deterministic hop into the destination is appended. The caller may repair the resulting routes.

The positive arcs and normalized distributions are prepared on the first required sampling attempt. The two price-equipped LP methods share the initial greedy solution, uncapped LP objective, price extraction and integer check, four-attempt rounding policy, repair, incumbent validation and deadline rules. The destination control uses the existing common-destination matrix and the sampler just described. This control computes the exact integer price bound whenever the LP reports an optimum; an exact lower bound equal to a verified route peak proves optimality. A separate fixture with eight represented LP arcs exercises nonuniform fractional choices, an intermediate source injection, a reverse request and a direct hop.

## Files and reproduction

- `protocol.json` records all 192 ordered workload-repetitions, CPU, dependency versions and source hashes.
- `runs.jsonl.gz` records the three complete timed histories for each workload-repetition. A cutoff includes only events delivered within two seconds.
- `trials.csv` records the returned peak, independently proved reference optimum, exact and numerical closures, and elapsed time for every trial.
- `case_repetitions.csv` reports how often each workload was solved or certified, its three-run median time, and its minimum, maximum and range.
- `summary.csv` aggregates optimal routings and exact certificates. Its central timing statistic is the median of the 64 workload-specific medians. Q25, Q75 and P95 use nearest rank across those 64 medians. The final column is the median of the 64 within-workload time ranges.

From the release root, the first command checks the fractional sampler fixture. The second verifies the archived reference optima, received paths, integer witnesses, provenance and budget for each repeated run, then regenerates all three CSVs.

```bash
python diagnostics/destination_lp.py --fixture
python diagnostics/destination_lp.py --out regenerated-repeated-lp
```

To collect a new single-CPU timing session, choose a fresh record directory and an available logical CPU.

```bash
python diagnostics/destination_lp.py --cpu 0 --record my-repeated-lp --out my-repeated-lp
```
