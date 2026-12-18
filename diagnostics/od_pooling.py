"""Compare pooling by directed and unordered terminal pairs on fixed graph workloads."""
import argparse
from collections import defaultdict
import csv
import gzip
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from random import Random
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diagnostics.formulations import block_form, independent_check
from diagnostics.stress_cases import case_data, graph_and_pairs
from diagnostics.stress_formulations import by_pair
from vertex_forwarding import core, formulations

import networkx as nx
import numpy as np
import scipy

DATA = ROOT / "data/od_pooling"
CASES = ("common-sink", "shared-1024", "reversed", "all-pairs-36", "air-single", "air-return")
KINDS = ("Per-demand", "Directed OD", "Unordered OD", "Destination", "Ordered block", "Reversible block")
LIMIT = 2.0
AIR_SEED = 731419


def workload(name):
    if not name.startswith("air-"):
        return graph_and_pairs(case_data(name))
    with (DATA / "us_airports_dec2010.csv").open() as stream:
        rows = csv.DictReader(stream)
        full = nx.from_edgelist((r["airport_a"], r["airport_b"]) for r in rows)
    airports = sorted(max(nx.connected_components(full), key=len))
    rank = {v: i for i, v in enumerate(airports)}
    graph = nx.Graph()
    graph.add_nodes_from(range(len(rank)))
    graph.add_edges_from(sorted((rank[u], rank[v]) for u, v in full.subgraph(airports).edges()))
    rng = Random(AIR_SEED)
    requests = []
    for source in graph:
        offset = rng.randrange(1, len(graph))
        requests.append((source, (source + offset) % len(graph)))
    if name == "air-return":
        requests += [(t, s) for s, t in requests]
    return graph, np.asarray(requests, dtype=np.int32)


def pair_model(graph, requests, neighbors, layers, unordered):
    """Orient whole requests, apply the directed-pair model, then undo the orientation."""
    flips = (requests[:, 0] > requests[:, 1]) if unordered else np.zeros(len(requests), dtype=bool)
    canonical = requests.copy()
    canonical[flips] = requests[flips, ::-1]
    chains = [row[::-1] if reverse else row for row, reverse in zip(layers, flips)]
    form = by_pair(graph, canonical, neighbors, chains)

    def decode(solution):
        routes = form.decode(solution)
        return [path[::-1] if reverse else path for path, reverse in zip(routes, flips)]

    return formulations.Formulation(form.matrix, decode), flips


def witness_flow(graph, requests, paths, form, flips):
    """Encode a known integral routing, decode it and independently compare all vertex loads."""
    eq, rhs, load, upper, entries, variables, _ = form.matrix
    reference = independent_check(graph, requests, paths)
    x = np.zeros(variables + 1, dtype=np.int64)
    x[-1] = max(reference, default=0)
    for occurrences, block, arcs in entries:
        columns = {(u, v): j for u, v, j in arcs}
        for index, _ in occurrences:
            route = paths[index][::-1] if flips[index] else paths[index]
            visits = route[1:-1]
            assert len(block) == len(visits)
            x[columns[-1, visits[0]]] += 1
            if len(visits) > 1:
                for u, v in zip(visits, visits[1:]):
                    x[columns[u, v]] += 1
                x[columns[visits[-1], -2]] += 1
    assert np.array_equal(eq @ x, rhs) and np.all(load @ x <= 0) and np.all(x <= upper)
    assert np.array_equal(independent_check(graph, requests, form.decode(x)), reference)
    return int(x[-1])


def signature_summary(graph, requests, layers):
    from verify_structure import blocks
    groups = defaultdict(set)
    for pair, levels in zip(requests, layers):
        endpoints = tuple(sorted(map(int, pair)))
        for block in blocks(graph, levels):
            groups[min(block, block[::-1])].add(endpoints)
    return sum(len(pairs) > 1 for pairs in groups.values()), sum(
        len(block) > 1 and len(pairs) > 1 for block, pairs in groups.items())


def source_hashes():
    names = ["diagnostics/od_pooling.py", "diagnostics/stress_formulations.py",
             "diagnostics/formulations.py", "diagnostics/stress_cases.py",
             "vertex_forwarding/formulations.py", "vertex_forwarding/core.py",
             "vertex_forwarding/runtime.py", "verify_structure.py", "data/od_pooling/us_airports_dec2010.csv"]
    return {name: sha256((ROOT/name).read_bytes()).hexdigest() for name in names}


def check_solver(form, graph, requests, record, cap):
    eq, rhs, load, upper, _, variables, _ = form.matrix
    assert record["status"] in (0, 1)  # The constructed integral route is feasible at cap.
    if record["entries"] is None:
        assert record["status"] == 1 and record["objective"] is None
        return None
    x = np.zeros(variables + 1, dtype=np.int64)
    stored = record["entries"]
    assert len({j for j, _ in stored}) == len(stored)
    for j, value in stored:
        assert 0 <= j <= variables and type(value) == int and value > 0
        x[j] = value
    assert x[-1] <= cap and np.all(x <= upper) and np.array_equal(eq @ x, rhs) and np.all(load @ x <= 0)
    assert abs(x[-1] - record["objective"]) <= 1e-5
    loads = independent_check(graph, requests, form.decode(x))
    assert np.array_equal(load[:, :-1] @ x[:-1], loads)
    peak = int(loads.max(initial=0))
    assert peak <= x[-1]
    if record["status"] == 0:
        assert peak == x[-1]
    return peak


def run_case(name, order, output, measure):
    graph, requests = workload(name)
    distances, neighbors, _, _, layers = core.prepare(graph, requests)
    paths = [nx.shortest_path(graph, int(s), int(t)) for s, t in requests]
    shared, shared_multi = signature_summary(graph, requests, layers)
    directed = set(map(tuple, requests))
    row = dict(case=name, vertices=len(graph), edges=graph.number_of_edges(), requests=len(requests),
               directed_pairs=len(directed), unordered_pairs=len({tuple(sorted(p)) for p in directed}),
               shared_types=shared, shared_multilayer_types=shared_multi)
    for kind in order:
        if kind in ("Per-demand", "Destination"):
            form = formulations.build_formulation("raw" if kind == "Per-demand" else "destination",
                                                  graph, requests, distances, neighbors, layers)
        elif kind in ("Directed OD", "Unordered OD"):
            form, flips = pair_model(graph, requests, neighbors, layers, kind == "Unordered OD")
            cap = witness_flow(graph, requests, paths, form, flips)
            path = output / (name + ("-unordered.json.gz" if kind == "Unordered OD" else "-directed.json.gz"))
            if measure:
                core.LIMIT = LIMIT
                result = core.solve(form.matrix, True, 0, cap)
                record = dict(case=name, kind=kind, cap=cap, status=int(result.status), entries=None,
                              objective=None if result.fun is None else float(result.fun))
                if result.x is not None:
                    integral = np.rint(result.x)
                    assert np.max(abs(integral - result.x)) <= 1e-5
                    record["entries"] = [[int(j), int(integral[j])] for j in np.flatnonzero(integral)]
                with gzip.open(path, "xt") as stream:
                    json.dump(record, stream, separators=(",", ":"), allow_nan=False)
            with gzip.open(path, "rt") as stream:
                record = json.load(stream)
            assert (record["case"], record["kind"], record["cap"]) == (name, kind, cap)
            row[kind + " solver status"] = record["status"]
            row[kind + " returned peak"] = check_solver(form, graph, requests, record, cap)
        else:
            form = block_form(kind, graph, requests, neighbors, layers)
        row[kind + " columns"] = form.matrix[5] + 1
    assert row["Unordered OD columns"] <= row["Directed OD columns"] <= row["Per-demand columns"]
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, help="collect in a directory without a previous protocol")
    parser.add_argument("--data", type=Path, default=DATA, help="directory containing saved measurements")
    parser.add_argument("--cpu", type=int, default=2)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions to validate the models and routes")
    output = args.record or args.data
    rng = Random(173419)
    schedule = [(name, rng.sample(KINDS, len(KINDS))) for name in rng.sample(CASES, len(CASES))]
    protocol = output/"protocol.json"
    if args.record:
        os.sched_setaffinity(0, {args.cpu})
        output.mkdir(exist_ok=True, parents=True)
        with protocol.open("x") as stream:
            json.dump(dict(sources=source_hashes(), schedule=schedule, solver_seconds=LIMIT, cpu=args.cpu,
                           python=sys.version, scipy=scipy.__version__, numpy=np.__version__,
                           networkx=nx.__version__, air_seed=AIR_SEED), stream, indent=2)
        warnings.filterwarnings("ignore", message="Unrecognized options detected.*")
        # Warm up HiGHS on an unrelated four-vertex path.
        graph = nx.path_graph(4)
        req = np.array([[0, 3]], dtype=np.int32)
        d, adj, _, _, levels = core.prepare(graph, req)
        warm, _ = pair_model(graph, req, adj, levels, True)
        core.solve(warm.matrix, True)
    stored = json.loads(protocol.read_text())
    assert stored["sources"] == source_hashes() and stored["schedule"] == [list(s) for s in schedule]
    rows = [run_case(name, order, output, args.record is not None) for name, order in schedule]
    result = StringIO(newline="")
    keys = list(rows[0])[:8] + [k + " columns" for k in KINDS]
    for k in ("Directed OD", "Unordered OD"):
        keys.extend((k + " solver status", k + " returned peak"))
    writer = csv.DictWriter(result, fieldnames=keys, lineterminator="\n")
    writer.writeheader()
    writer.writerows(sorted(rows, key=lambda r: CASES.index(r["case"])))
    data = result.getvalue().encode()
    if args.record:
        (output/"summary.csv").write_bytes(data)
    assert (output/"summary.csv").read_bytes() == data
    print(data.decode(), end="")


if __name__ == "__main__":
    main()
