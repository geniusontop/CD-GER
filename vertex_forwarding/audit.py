#!/usr/bin/env python3
"""Independently replay predeadline route and integer-bound events, then compare."""
import argparse
import csv
import gzip
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

HERE = Path(__file__).resolve().parent
CANDIDATE = "Vertex-price routing"


def read(path):
    with gzip.open(path, "rt") as f:
        return json.load(f)


def check_case(case, runs):
    g = nx.Graph()
    g.add_nodes_from(range(case["nodes"]))
    g.add_edges_from(case["edges"])
    demands = case["demands"]
    n = len(g)
    d = dict(nx.all_pairs_shortest_path_length(g))
    visits = sum(d[s][t] - 1 for s, t in demands)
    average_bound = (visits + n - 1) // n
    matching_caps = {}
    layers = Counter()
    for source, target in demands:
        grouped = defaultdict(list)
        for vertex in g:
            if vertex not in (source, target) and d[source][vertex] + d[vertex][target] == d[source][target]:
                grouped[d[source][vertex]].append(vertex)
        layers.update(tuple(vertices) for vertices in grouped.values())
    rows = []
    price_events = 0

    def confirm_matching_bound(value):
        if value in matching_caps:
            return matching_caps[value]
        if value <= 0:
            return True
        network = nx.DiGraph()
        for j, (vertices, count) in enumerate(layers.items()):
            layer = ("layer", j)
            network.add_edge("source", layer, capacity=count)
            for vertex in vertices:
                network.add_edge(layer, vertex, capacity=count)
        for v in g:
            network.add_edge(v, "sink", capacity=value - 1)
        matching_caps[value] = nx.maximum_flow_value(network, "source", "sink") < visits
        return matching_caps[value]

    for run in runs:
        peak, lower, integer_lower = None, 0, 0
        bound_origin = None
        last_solver = None
        matching_witness = 0
        for e in run["history"]:
            assert 0 <= e["receipt_s"] <= run["budget_s"]
            if e["event"] == "incumbent":
                load = Counter()
                assert len(e["paths"]) == len(demands)
                for (s, t), path in zip(demands, e["paths"]):
                    assert (path[0], path[-1]) == (s, t)
                    assert len(path) - 1 == d[s][t]
                    assert all(g.has_edge(u, v) for u, v in zip(path, path[1:]))
                    load.update(path[1:-1])
                verified = max(load.values(), default=0)
                assert verified == e["upper"] and (peak is None or verified < peak)
                peak = verified
            elif e["event"] == "bound":
                value, origin = e["lower"], e["origin"]
                assert value > lower
                lower, bound_origin = value, origin
                if origin == "average":
                    assert value == average_bound
                    integer_lower = max(integer_lower, value)
                elif origin == "integer prices":
                    assert integer_lower >= value, "An integer price bound requires its predeadline witness"
                elif origin == "infeasible capped MILP":
                    assert last_solver is not None and last_solver["status"] == 2 and peak == value
                elif origin == "matching":
                    if run["method"] == CANDIDATE:
                        assert matching_witness >= value
                    assert confirm_matching_bound(value)
                    integer_lower = max(integer_lower, value)
            elif e["event"] == "solver":
                last_solver = e
            elif e["event"] == "matching_witness":
                vertices = set(e["vertices"])
                assert vertices and vertices <= set(g)
                forced = sum(count for eligible, count in layers.items() if vertices.issuperset(eligible))
                assert forced > (e["lower"] - 1) * len(vertices)
                matching_witness = e["lower"]
            elif e["event"] == "price_witness":
                from .prices import verify_price_bound
                value = verify_price_bound(g, demands, e["prices"])
                assert value == e["lower"]
                price_events += 1
                integer_lower = max(integer_lower, value)
        assert peak is None or max(lower, integer_lower) <= peak
        assert run["outcome"] in ("finished", "cutoff")
        key = {k: case[k] for k in ("nodes", "seed", "topology", "traffic")}
        rows.append(dict(**key, method=run["method"], peak=peak, lower=lower,
                         certified=peak is not None and peak == lower,
                         integer_verified=peak is not None and peak == integer_lower and peak == lower,
                         bound_origin=bound_origin, elapsed_s=run["elapsed_s"], outcome=run["outcome"]))
    available = [r['peak'] for r in rows if r['peak'] is not None]
    if available:
        assert max(r['lower'] for r in rows) <= min(available)
    return rows, price_events


