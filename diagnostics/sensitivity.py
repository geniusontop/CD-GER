"""One-factor sensitivity of the archived planner, with paired cases and checked traces."""
import argparse
import csv
import gzip
import hashlib
import inspect
import json
import os
from pathlib import Path
from random import Random
from statistics import mean
import sys
import time
from types import FunctionType
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vertex_forwarding import runtime, planner
from vertex_forwarding.audit import check_case
from numba import njit

SETTINGS = ("Published settings", "Overload penalty 100", "Four construction passes",
            "Half displacement slices")
SECONDS = 2.0


def cases():
    with gzip.open(ROOT / "data/confirmation.jsonl.gz", "rt") as f:
        return [json.loads(line)["case"] for line in f]


def schedule(inputs):
    rng = Random(326143)
    indices = list(range(len(inputs)))
    rng.shuffle(indices)
    jobs = []
    for index in indices:
        settings = list(SETTINGS)
        rng.shuffle(settings)
        jobs.extend((index, setting) for setting in settings)
    return jobs


def with_parameters():
    # Use the archived constructor body so that only the two penalty occurrences change.
    original = inspect.getsource(runtime.core.construct.py_func)
    body = original[original.index("def construct("):]
    assert body.count("1e4") == 2 and body.count("initial,passes):") == 1
    body = body.replace("initial,passes):", "initial,passes,penalty):").replace("1e4", "penalty")
    local = dict(runtime.core.construct.py_func.__globals__)
    exec(compile(body, "<sensitivity-constructor>", "exec"), local)
    kernel = njit(local["construct"])

    def construct(p, initial, passes, penalty):
        routes = kernel(p.dem, p.adj, p.D, p.order, p.prefs, p.perm,
                        p.lower, initial, passes, penalty)
        return runtime.core.lists(routes)

    eject = planner._eject
    altered = dict(planner.run.__globals__, _eject=lambda p, paths, seconds: eject(p, paths, seconds / 2))
    half_time = FunctionType(planner.run.__code__, altered)
    warm_case = runtime.generate(16, "grid", "uniform", 8377)
    warm = runtime.Planner(lambda e: None, time.monotonic_ns() + 15 * runtime.NS, warm_case)
    assert construct(warm, warm.blank, 8, 10000.0) == warm.construct(warm.blank)

    def dispatch(p, setting):
        if setting == SETTINGS[1]:
            p.construct = lambda initial: construct(p, initial, 8, 100.0)
        elif setting == SETTINGS[2]:
            p.construct = lambda initial: runtime.core.lists(runtime.core.construct(
                p.dem, p.adj, p.D, p.order, p.prefs, p.perm, p.lower, initial, 4))
        return (half_time if setting == SETTINGS[3] else planner.run)(p)
    return dispatch


def sources():
    freeze = json.loads((ROOT / "data/confirmation.jsonl.freeze.json").read_text())
    paths = list(freeze["sources"]) + ["diagnostics/sensitivity.py", "data/confirmation.jsonl.gz"]
    result = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}
    assert all(result[p] == v for p, v in freeze["sources"].items())
    return result


def replay(folder, inputs):
    protocol = json.loads((folder / "protocol.json").read_text())
    assert protocol["sources"] == sources()
    jobs = schedule(inputs)
    assert protocol["jobs"] == [list(job) for job in jobs]
    results = {setting: [] for setting in SETTINGS}
    with gzip.open(folder / "trials.jsonl.gz", "rt") as f:
        for (index, setting), line in zip(jobs, f, strict=True):
            record = json.loads(line)
            assert [index, setting] == [record["index"], record["setting"]]
            trial = record["trial"]
            assert trial["method"] == runtime.NAME and trial["budget_s"] == SECONDS
            audited, _ = check_case(inputs[index], [trial])
            results[setting].append(audited[0])
    with (ROOT / "tables/runs.csv").open() as table:
        optima = {(int(r["nodes"]), int(r["seed"]), r["topology"], r["traffic"]): int(r["peak"])
                  for r in csv.DictReader(table) if r["cohort"] == "confirmation"
                  and r["method"] == runtime.NAME and r["integer_verified"] == "True"}
    summary = []
    for setting, runs in results.items():
        assert len(runs) == len(optima) == 64
        optimal = sum(r["peak"] == optima[r["nodes"], r["seed"], r["topology"], r["traffic"]] for r in runs)
        summary.append(dict(setting=setting, cases=len(runs), optimal=optimal,
                            exact=sum(r["integer_verified"] for r in runs),
                            cutoff=sum(r["outcome"] == "cutoff" for r in runs),
                            mean_seconds=mean(r["elapsed_s"] for r in runs)))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", action="store_true", help="Collect new timings in a new directory")
    parser.add_argument("--cpu", type=int, default=None)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions to verify the routes and certificates")
    inputs = cases()
    if args.run:
        cpu = min(os.sched_getaffinity(0)) if args.cpu is None else args.cpu
        os.sched_setaffinity(0, {cpu})
        args.output.mkdir(parents=True, exist_ok=False)
        jobs = schedule(inputs)
        protocol = dict(cpu=cpu, seconds=SECONDS, seed=326143, sources=sources(), jobs=jobs)
        (args.output / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
        warnings.filterwarnings("ignore", message="Unrecognized options detected.*")
        runtime.warm()
        runtime.Planner.run = with_parameters()
        with gzip.open(args.output / "trials.jsonl.gz", "xt") as f:
            for index, setting in jobs:
                trial = runtime.one_run(inputs[index], setting, SECONDS)
                trial["method"] = runtime.NAME
                assert trial["outcome"] in ("finished", "cutoff"), trial["history"][-1:]
                f.write(json.dumps(dict(index=index, setting=setting, trial=trial), separators=(",", ":")) + "\n")
    rows = replay(args.output, inputs)
    if args.run:
        with (args.output / "summary.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
    else:
        with (args.output / "summary.csv").open() as f:
            assert list(csv.DictReader(f)) == [{k: str(v) for k, v in row.items()} for row in rows]
    for row in rows:
        print(row)


if __name__ == "__main__":
    main()
