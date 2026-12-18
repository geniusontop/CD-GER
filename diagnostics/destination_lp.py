"""Common-destination LP rounding and paired repeated timings on the confirmation cases."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys
import warnings
from random import Random
from statistics import mean, median
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diagnostics import certified_controls as controls
from vertex_forwarding import formulations, runtime
from vertex_forwarding.audit import check_case

DESTINATION = "Destination LP rounding with integer prices"
METHODS = (runtime.NAME, controls.PRICE_LP, DESTINATION)
DATA = ROOT / "data" / "repeated_lp"
REPEATS = 3


def outgoing_choices(matrix, x, demands, distance, layers):
    """Recover each destination's positive, normalized outgoing arc flows from its LP."""
    eq, rhs, loads, _, _, m, _ = matrix
    heads = loads[:, :m].tocsc()
    assert (runtime.np.diff(heads.indptr) == 1).all() and (heads.data == 1).all()
    by_target = defaultdict(list)
    for i, (s, t) in enumerate(demands):
        by_target[int(t)].append((i, int(s)))
    # Destination flow rows follow insertion order of destinations, then sorted tails.
    choices = {}
    row = 0
    for t, sources in by_target.items():
        supplies = Counter(s for _, s in sources)
        tails = {s for _, s in sources if distance[s, t] >= 2}
        for i, _ in sources:
            for layer in layers[i][:-1]:
                tails.update(layer)
        for u in sorted(tails):
            assert rhs[row] == supplies[u]
            start, stop = eq.indptr[row:row+2]
            columns = eq.indices[start:stop][eq.data[start:stop] == 1]
            neighbors = heads.indices[columns]
            assert all(distance[v, t] + 1 == distance[u, t] for v in neighbors)
            positive = x[columns] > 0
            if positive.any():
                weights = x[columns[positive]]
                choices[t, u] = (neighbors[positive], weights / weights.sum())
            row += 1
    assert row == len(rhs)
    return choices


def draw_routes(choices, demands, distance, rng):
    """Independently draw one downhill path per indexed demand; the last hop is implicit."""
    paths = []
    for s, t in demands:
        path = [int(s)]
        while distance[path[-1], t] > 1:
            neighbors, weights = choices[t, path[-1]]
            path.append(int(rng.choice(neighbors, p=weights)))
        path.append(int(t))
        paths.append(path)
    return paths


def run_method(planner, method):
    if method != DESTINATION:
        return controls.run_condition(planner, method)

    def build(_kind, *args):
        return formulations.build_formulation("destination", *args)

    choices = None
    def sample(matrix, x, demands, blocks, rng, integer):
        nonlocal choices
        assert not integer
        if choices is None:
            choices = outgoing_choices(matrix, x, demands, planner.D, planner.L)
        return draw_routes(choices, demands, planner.D, rng)

    original_emit = planner.emit
    def emit(event):
        if event["event"] == "model":
            event = dict(event, kind="destination")
        original_emit(event)

    # Only the matrix and its path sampler differ from the published price-equipped LP.
    # The ordinary control retains the solver clock, early exits, four repair attempts
    # and price conversion, along with the same initial route and RNG.
    with patch.object(runtime, "build_formulation", build), patch.object(runtime.core, "decode", sample), \
            patch.object(planner, "emit", emit):
        controls.run_condition(planner, controls.PRICE_LP)


def sampling_fixture():
    """Exercise nonintegral shared flows, a local injection and a direct-edge request."""
    graph = runtime.nx.Graph([(0, 2), (1, 2), (2, 3), (2, 4), (3, 5), (4, 5)])
    demands = runtime.np.array([(0, 5), (1, 5), (2, 5), (3, 5), (5, 0)], dtype=runtime.np.int32)
    distance, neighbors, _, _, layers = runtime.core.prepare(graph, demands)
    matrix = formulations.build_formulation("destination", graph, demands, distance, neighbors, layers).matrix
    eq, rhs, _, _, _, m, _ = matrix
    # For destination 5, the first two source units enter 2, joined by a local unit.
    # Destination 0 has a separate flow which passes through the same vertices in reverse.
    x = runtime.np.array([1, 1, .75, 2.25, .4, .6, .4, .6, 10.])
    # D=0's tails are 3,4,5: their arcs go to 2,2,(3,4), respectively.
    assert m == len(x)-1 and runtime.np.allclose(eq @ x, rhs)
    choices = outgoing_choices(matrix, x, demands, distance, layers)
    assert list(choices[5, 2][0]) == [3, 4]
    assert runtime.np.allclose(choices[5, 2][1], [.25, .75])
    assert runtime.np.allclose(choices[0, 5][1], [.4, .6])
    rng = runtime.np.random.default_rng(77156)
    visited = set()
    for _ in range(20):
        paths = draw_routes(choices, demands, distance, rng)
        runtime.core.verify(graph, demands, distance, paths)
        assert paths[3] == [3, 5]
        visited.add(paths[0][2])
    assert visited == {3, 4}


def schedule(cases):
    jobs = []
    for rep in range(REPEATS):
        keys = list(cases)
        Random(741946 + rep).shuffle(keys)
        for i, key in enumerate(keys):
            methods = list(METHODS)
            Random(935081 + 64 * rep + i).shuffle(methods)
            jobs.append(dict(repeat=rep + 1, workload=dict(zip(controls.CASE_KEYS, key)), methods=methods))
    return jobs


def sources():
    frozen = json.loads((ROOT / "data/confirmation.jsonl.freeze.json").read_text())["sources"]
    for name, expected in frozen.items():
        assert controls.filehash(ROOT / name) == expected
    result = dict(frozen)
    for other in (Path(__file__), ROOT / "diagnostics/certified_controls.py", ROOT / "data/confirmation.jsonl.gz"):
        result[other.relative_to(ROOT).as_posix()] = controls.filehash(other)
    return result


def collect(folder, cpu):
    import numba
    import scipy
    os.sched_setaffinity(0, {cpu})
    warnings.filterwarnings("ignore", message="Unrecognized options detected.*")
    cases = controls.inputs()
    jobs = schedule(cases)
    folder.mkdir(parents=True, exist_ok=False)
    protocol = dict(cpu=cpu, seconds=2.0, repeats=REPEATS, python=sys.version, platform=platform.platform(),
                    scipy=scipy.__version__, networkx=runtime.nx.__version__, numpy=runtime.np.__version__,
                    numba=numba.__version__, sources=sources(), schedule=jobs)
    (folder / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    runtime.warm()
    with patch.object(runtime.Planner, "run", run_method), gzip.open(folder / "runs.jsonl.gz", "xt") as stream:
        for i, job in enumerate(jobs):
            key = tuple(job["workload"][k] for k in controls.CASE_KEYS)
            runs = [runtime.one_run(cases[key][0], method, protocol["seconds"]) for method in job["methods"]]
            assert all(r["outcome"] in ("cutoff", "finished") for r in runs), runs
            stream.write(json.dumps(dict(repeat=job["repeat"], workload=job["workload"], runs=runs),
                                    separators=(",", ":"), allow_nan=False) + "\n")
            if (i+1) % 32 == 0:
                print(f"Completed {i+1} of {len(jobs)} workload-repetitions", flush=True)


def quartile(values, fraction):
    values = sorted(values)
    return values[math.ceil(len(values) * fraction) - 1]


def audit(folder, output):
    cases = controls.inputs()
    protocol = json.loads((folder / "protocol.json").read_text())
    assert protocol["sources"] == sources() and protocol["schedule"] == schedule(cases)
    reference = {}
    for key, (case, archived) in cases.items():
        prior = next(r for r in archived if r["method"] == runtime.NAME)
        (row,), _ = check_case(case, [prior])
        assert row["integer_verified"]
        reference[key] = row["peak"]

    detail = []
    grouped = defaultdict(list)
    with gzip.open(folder / "runs.jsonl.gz", "rt") as stream:
        for job, item in zip(protocol["schedule"], map(json.loads, stream), strict=True):
            assert item["workload"] == job["workload"] and item["repeat"] == job["repeat"]
            key = tuple(job["workload"][k] for k in controls.CASE_KEYS)
            runs = item["runs"]
            assert [r["method"] for r in runs] == job["methods"]
            audited, _ = check_case(cases[key][0], runs)
            for checked, run in zip(audited, runs):
                assert run["budget_s"] == protocol["seconds"] and 0 <= checked["elapsed_s"] <= run["budget_s"]
                assert checked["lower"] <= reference[key]
                assert checked["peak"] is None or checked["peak"] >= reference[key]
                method = checked["method"]
                if method in (DESTINATION, controls.PRICE_LP):
                    kind = "destination" if method == DESTINATION else "raw"
                    assert all(e["kind"] == kind for e in run["history"] if e["event"] == "model")
                row = dict(**job["workload"], method=method, repeat=job["repeat"],
                           optimum=reference[key], peak=checked["peak"], lower=checked["lower"],
                           optimal=int(checked["peak"] == reference[key]), exact=int(checked["integer_verified"]),
                           numerical_only=int(checked["certified"] and not checked["integer_verified"]),
                           cutoff=int(checked["outcome"] == "cutoff"), elapsed_s=checked["elapsed_s"])
                detail.append(row)
                grouped[key, method].append(row)
    assert len(detail) == REPEATS * len(METHODS) * len(cases)
    summary = []
    per_case = []
    for method in METHODS:
        rows = [r for r in detail if r["method"] == method]
        for key in cases:
            samples = grouped[key, method]
            assert sorted(s["repeat"] for s in samples) == list(range(1, REPEATS+1))
            times = [s["elapsed_s"] for s in samples]
            per_case.append(dict(**dict(zip(controls.CASE_KEYS, key)), method=method,
                                 optimal_repeats=sum(s["optimal"] for s in samples),
                                 exact_repeats=sum(s["exact"] for s in samples),
                                 median_s=median(times), min_s=min(times), max_s=max(times),
                                 range_s=max(times)-min(times)))
        per = [r for r in per_case if r["method"] == method]
        medians = [r["median_s"] for r in per]
        summary.append(dict(method=method, trials=len(rows), optimal=sum(r["optimal"] for r in rows),
                            exact=sum(r["exact"] for r in rows), numerical_only=sum(r["numerical_only"] for r in rows),
                            cutoff=sum(r["cutoff"] for r in rows),
                            optimal_every_repeat=sum(r["optimal_repeats"] == REPEATS for r in per),
                            exact_every_repeat=sum(r["exact_repeats"] == REPEATS for r in per),
                            median_of_case_medians_s=median(medians), q25_s=quartile(medians, .25),
                            q75_s=quartile(medians, .75), p95_s=quartile(medians, .95),
                            median_within_case_range_s=median(r["range_s"] for r in per)))
    output.mkdir(exist_ok=True, parents=True)
    for name, rows in (("trials.csv", detail), ("case_repetitions.csv", per_case), ("summary.csv", summary)):
        controls.write_csv(output / name, rows)
    for row in summary:
        print(row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, help="collect timings into a fresh directory")
    parser.add_argument("--cpu", type=int, default=0)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, help="destination of regenerated tables")
    parser.add_argument("--fixture", action="store_true", help="run only the fractional sampler check")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions for the replay.")
    sampling_fixture()
    if args.fixture:
        return
    if args.out is None:
        parser.error("--out is required for collection and replay")
    if args.record:
        collect(args.record, args.cpu)
    audit(args.record or args.data, args.out)


if __name__ == "__main__":
    main()
