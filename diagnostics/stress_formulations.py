"""Compare standalone LP and capped integer stages of five equivalent flow representations."""
import argparse
from collections import defaultdict
import csv
import gzip
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
from random import Random
import sys
from time import perf_counter
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diagnostics.formulations import block_form, independent_check
from diagnostics.stress_cases import STAGE_CAPS, case_data, graph_and_pairs
from vertex_forwarding import core, formulations
from vertex_forwarding.prices import verify_price_bound
import numpy as np

KINDS = ("Per-demand", "Directed OD", "Destination", "Ordered block", "Reversible block")
SOLVER_SECONDS = 2.0


def by_pair(graph, requests, neighbors, layers):
    """Pool equal directed endpoint pairs without looking for internal factorizations."""
    groups = defaultdict(list)
    for index, pair in enumerate(requests):
        groups[tuple(pair)].append(index)
    occurrences = list(groups.values())
    whole = [[chain] if chain else [] for chain in layers]
    representatives = [whole[indices[0]] for indices in occurrences]
    matrix = core.model(representatives, neighbors, len(graph))
    _, rhs, _, upper, entries, _, _ = matrix
    supply_rows = np.flatnonzero(rhs == 1)
    assert len(supply_rows) == len(entries)
    for j, (old, chain, arcs) in enumerate(entries):
        group_index, block_index = old[0]
        assert block_index == 0 and len(old) == 1
        indices = occurrences[group_index]
        rhs[supply_rows[j]] = len(indices)
        for _, _, arc in arcs:
            upper[arc] = len(indices)
        entries[j] = ([(i, 0) for i in indices], chain, arcs)
    def decode(x):
        return core.decode(matrix, x, requests, whole, None, True)
    return formulations.Formulation(matrix, decode)


def build(graph, requests, kind):
    distance, neighbors, _, _, layers = core.prepare(graph, requests)
    start = perf_counter()
    if kind == "Directed OD":
        form = by_pair(graph, requests, neighbors, layers)
    elif kind in KINDS[:3]:
        mode = "raw" if kind == "Per-demand" else "destination"
        form = formulations.build_formulation(mode, graph, requests, distance, neighbors, layers)
    else:
        form = block_form(kind, graph, requests, neighbors, layers)
    return form, start


def check_solution(form, graph, demands, record):
    eq, rhs, load, hi, _, variables, _ = form.matrix
    assert record["status"] in (0, 1, 2) and record["columns"] == variables + 1
    assert record["rows"] == eq.shape[0]+load.shape[0] and record["nonzeros"] == eq.nnz+load.nnz
    evidence = record["solution"]
    if evidence is None:
        assert record["objective"] is None and record["status"] != 0
        return None
    assert record["status"] in (0, 1)
    x = np.zeros(variables + 1)
    indices = evidence["indices"]
    assert len(set(indices)) == len(indices) and all(0 <= j <= variables for j in indices)
    x[indices] = evidence["values"]
    assert abs(x[-1] - record["objective"]) < 1e-6
    assert np.min(x) >= -1e-6 and np.max(x-hi) <= 1e-6
    assert np.max(np.abs(eq @ x - rhs), initial=0) <= 1e-6 and np.max(load @ x) <= 1e-6
    if record["stage"] == "LP":
        weights = evidence["prices"]
        if weights is not None:
            assert verify_price_bound(graph, demands, weights) == evidence["price_lower"]
        return None
    assert x[-1] <= record["cap"] + 1e-6
    integral = np.rint(x)
    assert np.max(abs(integral-x)) <= 1e-6
    assert np.array_equal(eq @ integral, rhs) and np.all(load @ integral <= 0)
    paths = form.decode(integral)
    visits = independent_check(graph, demands, paths)
    assert np.array_equal(load[:, :-1] @ integral[:-1], visits)
    assert int(visits.max()) <= round(x[-1])
    assert record["status"] != 0 or int(visits.max()) == round(x[-1])
    return int(visits.max())


def test_job(name, kind, stage):
    start = perf_counter()
    graph, requests = graph_and_pairs(case_data(name))
    prep = perf_counter()
    form, model = build(graph, requests, kind)
    solve = perf_counter()
    core.LIMIT = SOLVER_SECONDS
    cap = STAGE_CAPS[name] if stage == "Capped integer" else None
    res = core.solve(form.matrix, bool(cap is not None), 0, np.inf if cap is None else cap)
    check = perf_counter()
    eq, _, load, _, _, variables, _ = form.matrix
    record = dict(case=name, kind=kind, stage=stage, cap=cap, vertices=len(graph), requests=len(requests),
                  columns=variables+1, rows=eq.shape[0]+load.shape[0], nonzeros=eq.nnz+load.nnz,
                  status=int(res.status), objective=None if res.fun is None else float(res.fun),
                  numerical_dual=getattr(res, "mip_dual_bound", None), message=str(res.message), solution=None)
    if res.x is not None:
        indices = np.flatnonzero(res.x)
        evidence = dict(indices=indices.tolist(), values=res.x[indices].tolist())
        record["solution"] = evidence
        if stage == "LP":
            prices = np.rint(1_000_000 * np.maximum(0., -res.ineqlin.marginals)).astype(int).tolist()
            evidence["prices"] = prices if any(prices) else None
            evidence["price_lower"] = verify_price_bound(graph, requests, prices) if any(prices) else None
    record["peak"] = check_solution(form, graph, requests, record)
    end = perf_counter()
    record.update(input_s=prep-start, prep_s=model-prep, model_s=solve-model, solver_s=check-solve,
                  verify_s=end-check, total_s=end-start)
    return record


def settings():
    order = [(name, kind, stage) for name in STAGE_CAPS for kind in KINDS for stage in ("LP","Capped integer")]
    Random(346178).shuffle(order)
    paths = [Path(__file__), ROOT/"diagnostics/stress_cases.py", ROOT/"diagnostics/formulations.py",
             ROOT/"vertex_forwarding/core.py", ROOT/"vertex_forwarding/formulations.py",
             ROOT/"vertex_forwarding/prices.py", ROOT/"vertex_forwarding/runtime.py", ROOT/"verify_structure.py"]
    hashes = {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    return order, hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--verify", action="store_true")
    a = parser.parse_args()
    if not __debug__:
        parser.error("Verification requires Python assertions")
    warnings.filterwarnings("ignore", message="Unrecognized options detected.*")
    order, hashes = settings()
    config = a.out / "formulation_protocol.json"
    if a.verify:
        frozen = json.loads(config.read_text())
        assert frozen["order"] == [list(x) for x in order] and frozen["sources"] == hashes
    else:
        os.sched_setaffinity(0, {a.cpu})
        a.out.mkdir(exist_ok=True, parents=True)
        import networkx, scipy
        with config.open("x") as stream:
            json.dump(dict(order=order, sources=hashes, cpu=a.cpu, solver_seconds=SOLVER_SECONDS,
                           caps=STAGE_CAPS, python=sys.version, scipy=scipy.__version__,
                           numpy=np.__version__, networkx=networkx.__version__), stream, indent=2)
        g, d = graph_and_pairs(case_data("gap-4"))
        warm, _ = build(g, d, "Destination")
        for integer in (False, True):
            core.solve(warm.matrix, integer)
    rows = []
    for i, (name, kind, stage) in enumerate(order):
        path = a.out / f"formulation-{i:02d}.json.gz"
        if not a.verify:
            record = test_job(name, kind, stage)
            with gzip.open(path, "xt") as f:
                json.dump(record, f, allow_nan=False, separators=(",", ":"))
        with gzip.open(path, "rt") as f:
            record = json.load(f)
        assert [record[k] for k in ("case", "kind", "stage")] == [name, kind, stage]
        if a.verify:
            graph, requests = graph_and_pairs(case_data(name))
            form, _ = build(graph, requests, kind)
            assert check_solution(form, graph, requests, record) == record["peak"]
        row = {k:v for k,v in record.items() if k not in ("message","solution")}
        solution = record["solution"] or {}
        row["verified_price_lower"] = solution.get("price_lower")
        rows.append(row)
        print(i+1, name, kind, stage, record["columns"], record["status"], record["peak"], flush=True)
    target = a.out / "formulations.csv"
    with (StringIO(newline="") if a.verify else target.open("x",newline="")) as stream:
        writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        if a.verify:
            assert target.read_bytes() == stream.getvalue().encode()


if __name__ == "__main__":
    main()
