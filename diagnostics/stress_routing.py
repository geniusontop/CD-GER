"""Run or independently replay the follow-up routing workloads and matrix-choice diagnostic."""
import argparse
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
from random import Random
import sys
import warnings
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diagnostics.stress_cases import ROUTING_CASES, case_data
from diagnostics.formulations import block_form
from diagnostics.scale import check
from vertex_forwarding import runtime

MATRIX_CASES = ("all-pairs-36", "gap-24", "overlap-8", "grid-400", "sparse-512")
MATRICES = ("Destination", "Ordered block", "Reversible block")


def jobs():
    schedule = [(name, seconds, "Destination") for name in ROUTING_CASES for seconds in (2, 6)]
    schedule.extend((name, 2, matrix) for name in MATRIX_CASES for matrix in MATRICES[1:])
    Random(241133).shuffle(schedule)
    return schedule


def run(case, seconds, matrix):
    if matrix == "Destination":
        return runtime.one_run(case, runtime.NAME, seconds)

    def make(kind, graph, demands, distances, neighbors, layers):
        assert kind == "destination"
        return block_form(matrix, graph, demands, neighbors, layers)

    # The normal dispatcher and algorithm are used. Only the matrix builder is
    # replaced, in the forked worker. Every LP/residual/integer decode uses it.
    with patch.object(runtime, "build_formulation", make):
        return runtime.one_run(case, runtime.NAME, seconds)


def sources():
    files = [Path(__file__), ROOT/"diagnostics/stress_cases.py", ROOT/"diagnostics/scale.py",
             ROOT/"diagnostics/formulations.py", ROOT/"verify_structure.py",
             *sorted((ROOT/"vertex_forwarding").glob("*.py"))]
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def check_record(case, record, seconds, matrix):
    assert record["budget_s"] == seconds and record["outcome"] in ("cutoff", "finished")
    result = check(case, record)
    lower = result["lower"]
    upper = result["peak"]
    known = {"gap-4": 2, "gap-24": 4, "overlap-8": 2, "reversed": 32}.get(case["topology"])
    if known is not None:
        assert lower <= known and (upper is None or known <= upper)
    model = next((e for e in record["history"] if e["event"] == "model"), {})
    statuses = [str(e["status"]) for e in record["history"] if e["event"] == "solver"]
    return dict(case=case["topology"], vertices=case["nodes"], demands=len(case["demands"]), seconds=seconds,
                matrix=matrix, lower=lower, peak=upper, exact_certificate=result["independently_certified"],
                numerical_lower=result["numerical_bound"], known=known, elapsed_s=record["elapsed_s"],
                outcome=record["outcome"], model_columns=(model["variables"] + 1 if model else None),
                solver_statuses="/".join(statuses))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", type=int, default=2)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Verification requires Python assertions")
    warnings.filterwarnings("ignore", message="Unrecognized options detected.*")
    order = jobs()
    protocol = args.out / "routing_protocol.json"
    if args.verify:
        frozen = json.loads(protocol.read_text())
        assert frozen["schedule"] == [list(r) for r in order] and frozen["sources"] == sources()
    else:
        os.sched_setaffinity(0, {args.cpu})
        args.out.mkdir(exist_ok=True, parents=True)
        with protocol.open("x") as stream:
            import scipy
            json.dump(dict(cpu=args.cpu, schedule=order, sources=sources(), python=sys.version,
                           numpy=runtime.np.__version__, scipy=scipy.__version__, networkx=runtime.nx.__version__),
                      stream, indent=2)
        runtime.warm()

    rows = []
    for i, (name, seconds, matrix) in enumerate(order):
        case = case_data(name)
        target = args.out / f"routing-{i:02d}.json.gz"
        if not args.verify:
            trial = run(case, seconds, matrix)
            # The production event label is a fixed string, so store the actual
            # matrix explicitly at record level for all settings.
            with gzip.open(target, "xt") as stream:
                json.dump(dict(matrix=matrix, case=case, trial=trial), stream, separators=(",", ":"), allow_nan=False)
        with gzip.open(target, "rt") as stream:
            stored = json.load(stream)
        assert case == stored["case"] and matrix == stored["matrix"]
        row = check_record(case, stored["trial"], seconds, matrix)
        rows.append(row)
        print(i+1, name, seconds, matrix, row["lower"], row["peak"], row["outcome"], flush=True)
    target = args.out / "routing.csv"
    if args.verify:
        from io import StringIO
        output = StringIO(newline="")
    else:
        output = target.open("x", newline="")
    with output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        if args.verify:
            assert target.read_bytes() == output.getvalue().encode()


if __name__ == "__main__":
    main()
