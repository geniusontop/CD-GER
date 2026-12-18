#!/usr/bin/env python3
"""Plan unit-demand shortest paths on a connected simple undirected graph."""
import argparse
import gzip
import json
import math
import os
from pathlib import Path
import sys
import time
import warnings

from vertex_forwarding import runtime as bench


def parse_case(case):
    n, edges, demands = case["nodes"], case["edges"], case["demands"]
    if type(n) is not int or n < 2:
        raise ValueError("nodes must be an integer of at least two")
    def pair_ok(pair):
        return (isinstance(pair, (tuple, list)) and len(pair) == 2 and pair[0] != pair[1]
                and all(type(v) is int and 0 <= v < n for v in pair))
    if not all(pair_ok(pair) for pair in [*edges, *demands]):
        raise ValueError("Each edge or demand requires two distinct vertices in range(nodes)")
    if len({tuple(sorted(pair)) for pair in edges}) != len(edges):
        raise ValueError("The graph must be simple, with each undirected edge listed once")
    graph = bench.nx.Graph()
    graph.add_nodes_from(range(n))
    graph.add_edges_from(edges)
    if not bench.nx.is_connected(graph):
        raise ValueError("The graph must be connected")
    order = case.get("order", list(range(len(demands))))
    if sorted(order) != list(range(len(demands))) or any(type(v) is not int for v in order):
        raise ValueError("order must permute the request indices")
    seed = case.get("seed", 0)
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a nonnegative integer")
    return dict(nodes=n, edges=edges, demands=demands, order=order, seed=seed,
                traffic=case.get("traffic", "custom"), topology=case.get("topology", "custom"))


def summarize(case, trial, verify):
    """Keep the best checkable and solver-dependent bounds received before the deadline."""
    from vertex_forwarding.audit import check_case

    exact, exact_origin, witness = 0, "zero", None
    numerical, numerical_origin = None, None
    incumbent = {}
    evidence = []
    planner_solves = 0
    for event in trial["history"]:
        kind = event["event"]
        assert 0 <= event["receipt_s"] <= trial["budget_s"]
        if kind == "incumbent":
            incumbent = event
            continue
        if kind in ("matching_witness", "price_witness") or (
                kind == "bound" and event["origin"] == "average"):
            evidence.append(event)
            if event["lower"] > exact:
                exact = event["lower"]
                exact_origin = {"matching_witness": "matching", "price_witness": "integer prices",
                                "bound": "average"}[kind]
                witness = event if kind != "bound" else None
            continue

        candidate = None
        origin = None
        if kind == "bound" and event["origin"] not in ("matching", "integer prices"):
            candidate, origin = event["lower"], event["origin"]
        elif kind == "solver" and trial["method"] == bench.NAME:
            # The planner emits solver events only for the full LP and capped full MILP.
            # Restricted rounding subproblems do not establish a global lower bound.
            planner_solves += 1
            dual = event.get("dual")
            objective = event.get("objective")
            if planner_solves == 1:
                # SciPy may populate MILP metadata with zeros on a continuous LP.
                if event["status"] == 0 and objective is not None and math.isfinite(objective):
                    candidate, origin = math.ceil(objective - 1e-7), "optimal LP objective"
            elif planner_solves == 2 and event["status"] == 2 and incumbent:
                candidate, origin = incumbent["upper"], "infeasible capped MILP"
            elif planner_solves == 2 and dual is not None and math.isfinite(dual):
                candidate, origin = math.ceil(dual - 1e-7), "MILP dual bound"
                if incumbent:
                    candidate = min(candidate, incumbent["upper"])
            elif planner_solves == 2 and event["status"] == 0 and objective is not None and math.isfinite(objective):
                candidate, origin = math.ceil(objective - 1e-7), "optimal MILP objective"
        if candidate is not None and (numerical is None or candidate > numerical):
            numerical, numerical_origin = candidate, origin

    # The independent verifier checks averages from graph distances, Hall witnesses
    # from eligible layers, and integer prices by a separate shortest-path routine.
    if verify or evidence:
        check_case(case, [trial if verify else dict(trial, history=evidence)])
    peak = incumbent.get("upper")
    lower = max(exact, numerical) if numerical is not None else exact
    if peak is not None and lower > peak:
        raise ValueError("A reported lower bound exceeds the verified route peak")
    closed = peak is not None and peak == lower
    arithmetic = peak is not None and peak == exact
    report = dict(paths=incumbent.get("paths"), peak=peak, lower=lower,
                  certified=closed, certification_kind=("integer" if arithmetic else
                      "numerical_solver" if closed else "open"),
                  origin=exact_origin if lower == exact else numerical_origin,
                  witness=witness if lower == exact else None, verified_lower=exact,
                  verified_origin=exact_origin, verified_witness=witness,
                  solver_lower=numerical, solver_origin=numerical_origin,
                  elapsed_s=trial["elapsed_s"], outcome=trial["outcome"])
    if verify:
        report["independently_verified_route"] = peak is not None
        report["independently_verified_integer_optimum"] = arithmetic
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", type=Path)
    p.add_argument("--trace", type=Path, help="Save the input and timed event history (.json or .json.gz)")
    p.add_argument("--seconds", type=float, default=2.0, help="Warmed, end-to-end planning allowance")
    p.add_argument("--verify", action="store_true", help="Independently replay the route and integer evidence after timing")
    p.add_argument("--cpu", type=int, default=None, help="A logical CPU in the current affinity set")
    args = p.parse_args()
    if not __debug__:
        p.error("Enable Python assertions for route verification")
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        p.error("--seconds must be positive and finite")
    case = parse_case(json.loads(args.case.read_text()))
    if not case["demands"]:
        trial = dict(method=bench.NAME, budget_s=args.seconds, elapsed_s=0., outcome="finished",
                     history=[dict(event="incumbent", paths=[], upper=0, origin="empty workload", receipt_s=0.)])
    else:
        cpu = min(os.sched_getaffinity(0)) if args.cpu is None else args.cpu
        os.sched_setaffinity(0,{cpu})
        warnings.filterwarnings("ignore", message="Unrecognized options detected.*")
        bench.warm()
        trial = bench.one_run(case, bench.NAME, args.seconds)
    if trial["outcome"] not in ("finished", "cutoff"):
        raise RuntimeError(trial["history"][-1])
    if args.trace:
        record = json.dumps(dict(case=case, runs=[trial]), separators=(",", ":"))
        if args.trace.suffix == ".gz":
            with gzip.open(args.trace, "wt") as stream:
                stream.write(record)
        else:
            args.trace.write_text(record + "\n")
    print(json.dumps(summarize(case, trial, args.verify)))


if __name__ == "__main__":
    main()
