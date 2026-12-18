"""Time the existing confirmation controls with and without the planner's checkable bounds."""
import argparse
import csv
import gzip
import hashlib
import json
import os
import platform
import sys
import warnings
from collections import Counter
from pathlib import Path
from random import Random
from statistics import mean, median
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vertex_forwarding import runtime, search
from vertex_forwarding.audit import check_case

LP = 'LP + rounding'
GREEDY = 'Greedy+local'
PRICE_LP = 'LP rounding with integer prices'
HALL_GREEDY = 'Greedy with matching certificate'
METHODS = (runtime.NAME, LP, PRICE_LP, GREEDY, HALL_GREEDY)
CASE_KEYS = ('seed', 'nodes', 'topology', 'traffic')
DEFAULT = ROOT / 'data' / 'review_controls'


def run_condition(planner, method):
    if method == HALL_GREEDY:
        runtime.dispatch(planner, GREEDY)
        if not planner.closed():
            planner.stage('matching certificate')
            search._matching(planner)  # Discard the assignment and keep the original greedy route.
    elif method == PRICE_LP:
        solve = runtime.core.solve

        def solve_with_prices(*args, **kwargs):
            result = solve(*args, **kwargs)
            if result.success:
                search._record_prices(planner, -result.ineqlin.marginals)
            return result

        # LP rounding calls the raw per-demand LP once. Its existing early stop,
        # randomized decompositions and local passes continue to use the same code.
        with patch.object(runtime.core, 'solve', solve_with_prices):
            runtime.dispatch(planner, LP)
    else:
        runtime.dispatch(planner, method)


def inputs():
    result = {}
    with gzip.open(ROOT/'data/confirmation.jsonl.gz', 'rt') as stream:
        for record in map(json.loads, stream):
            case = record['case']
            key = tuple(case[k] for k in CASE_KEYS)
            if key in result:
                raise ValueError('Duplicate confirmation workload')
            result[key] = case, record['runs']
    assert len(result) == 64
    return result


def filehash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect(folder, cpu):
    import scipy
    import numba
    os.sched_setaffinity(0, {cpu})
    warnings.filterwarnings('ignore', message='Unrecognized options detected.*')
    folder.mkdir(parents=True, exist_ok=False)
    cases = inputs()
    keys = list(cases)
    Random(281147).shuffle(keys)
    schedule = []
    for i, key in enumerate(keys):
        methods = list(METHODS)
        Random(432027+i).shuffle(methods)
        schedule.append(dict(workload=dict(zip(CASE_KEYS, key)), methods=methods))
    frozen = json.loads((ROOT/'data/confirmation.jsonl.freeze.json').read_text())['sources']
    for name, checksum in frozen.items():
        assert filehash(ROOT/name) == checksum, name
    sources = dict(frozen)
    for path in (Path(__file__), ROOT/'data/confirmation.jsonl.gz'):
        sources[path.relative_to(ROOT).as_posix()] = filehash(path)
    protocol = dict(cpu=cpu, seconds=2.0, python=sys.version, platform=platform.platform(),
                    numpy=runtime.np.__version__, networkx=runtime.nx.__version__,
                    scipy=scipy.__version__, numba=numba.__version__, sources=sources,
                    case_order_seed=281147, method_seed_base=432027, schedule=schedule)
    (folder/'protocol.json').write_text(json.dumps(protocol, indent=2)+'\n')
    runtime.warm()
    with patch.object(runtime.Planner, 'run', run_condition), gzip.open(folder/'runs.jsonl.gz','xt') as stream:
        for i, entry in enumerate(schedule):
            key = tuple(entry['workload'][k] for k in CASE_KEYS)
            runs = [runtime.one_run(cases[key][0], method, protocol['seconds']) for method in entry['methods']]
            assert all(r['outcome'] in ('finished','cutoff') for r in runs), runs
            stream.write(json.dumps(dict(workload=entry['workload'], runs=runs), separators=(',',':'),allow_nan=False)+'\n')
            if (i+1)%16 == 0:
                print('Completed', i+1, 'of', len(schedule), flush=True)


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def audit(folder, output):
    protocol = json.loads((folder/'protocol.json').read_text())
    for name, expected in protocol['sources'].items():
        assert filehash(ROOT/name) == expected, name
    cases = inputs()
    summaries = []
    recorded = []
    with gzip.open(folder/'runs.jsonl.gz','rt') as stream:
        for i, rec in enumerate(map(json.loads,stream)):
            key = tuple(rec['workload'][k] for k in CASE_KEYS)
            scheduled = protocol['schedule'][i]
            assert rec['workload'] == scheduled['workload']
            assert [r['method'] for r in rec['runs']] == scheduled['methods']
            assert set(scheduled['methods']) == set(METHODS)
            case, archived = cases.pop(key)
            ref, _ = check_case(case,[next(r for r in archived if r['method'] == runtime.NAME)])
            assert ref[0]['integer_verified']
            optimum = ref[0]['peak']
            checked, _ = check_case(case,rec['runs'])
            for row, run in zip(checked,rec['runs']):
                assert run['budget_s'] == protocol['seconds']
                assert row['lower'] <= optimum and (row['peak'] is None or row['peak'] >= optimum)
                proof = dict(average=0, prices=0, matching=0)
                for e in run['history']:
                    if e['event'] == 'matching_witness':
                        proof['matching'] = max(proof['matching'],e['lower'])
                    elif e['event'] == 'price_witness':
                        proof['prices'] = max(proof['prices'],e['lower'])
                    elif e['event'] == 'bound' and e['origin'] == 'average':
                        proof['average'] = e['lower']
                exact = max(proof.values())
                assert exact == 0 or exact <= optimum
                assert row['integer_verified'] == (row['peak'] == exact)
                recorded.append(dict(**rec['workload'],method=row['method'],peak=row['peak'],
                                     reference_optimum=optimum,independent_lower=exact,reported_lower=row['lower'],
                                     optimal=int(row['peak']==optimum),exact=int(row['integer_verified']),
                                     numerical_only=int(row['certified'] and not row['integer_verified']),
                                     elapsed_s=row['elapsed_s'],outcome=run['outcome']))
    assert not cases and len(recorded)==320
    for method in METHODS:
        subset=[r for r in recorded if r['method']==method]
        times=sorted(r['elapsed_s'] for r in subset)
        summaries.append(dict(method=method,cases=len(subset),routes=sum(r['peak'] is not None for r in subset),
                              optimal=sum(r['optimal'] for r in subset),exact=sum(r['exact'] for r in subset),
                              numerical_only=sum(r['numerical_only'] for r in subset),mean_s=mean(times),
                              median_s=median(times),p95_s=times[60],max_s=times[-1],
                              cutoffs=sum(r['outcome']=='cutoff' for r in subset)))
    output.mkdir(exist_ok=True, parents=True)
    write_csv(output/'certification_runs.csv', recorded)
    write_csv(output/'certification_summary.csv', summaries)
    for row in summaries:
        print(row)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record', type=Path, help='collect a fresh session in a new directory')
    parser.add_argument('--cpu', type=int, default=0)
    parser.add_argument('--data', type=Path, default=DEFAULT)
    parser.add_argument('--out', type=Path, required=True, help='destination of regenerated CSVs')
    args=parser.parse_args()
    if not __debug__:
        parser.error('Run with assertions enabled')
    if args.record:
        collect(args.record,args.cpu)
    audit(args.record or args.data,args.out)


if __name__ == '__main__':
    main()
