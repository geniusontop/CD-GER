"""Measure block structure, exact relaxation gaps and archived timings on the confirmation cohort."""
import argparse
from collections import Counter, defaultdict
from itertools import chain
from math import ceil
from pathlib import Path
from statistics import mean, median
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diagnostics.certified_controls import CASE_KEYS, inputs, write_csv
from diagnostics.structural_examples import shared_first
from verify_structure import blocks, layers
from vertex_forwarding import runtime
from vertex_forwarding.audit import check_case
import networkx as nx


def matching_value(layer_counts, optimum):
    """Find the least feasible uniform layer cap with an independent integer max flow."""
    network = nx.DiGraph()
    source, sink = 's', 't'
    total = sum(layer_counts.values())
    if not total:
        return 0
    vertices = set()
    for j, (allowed, amount) in enumerate(layer_counts.items()):
        occurrence = ('layer', j)
        network.add_edge(source, occurrence, capacity=amount)
        for vertex in allowed:
            network.add_edge(occurrence, vertex, capacity=amount)
            vertices.add(vertex)

    def feasible(cap):
        for vertex in vertices:
            network.add_edge(vertex, sink, capacity=cap)
        return nx.maximum_flow_value(network, source, sink) == total

    low, high = 0, optimum
    while low < high:
        mid = (low+high)//2
        if feasible(mid):
            high = mid
        else:
            low = mid+1
    assert feasible(low) and (low==0 or not feasible(low-1))
    return low


def structural_record(case, history, exact_peak):
    graph = nx.Graph()
    graph.add_nodes_from(range(case['nodes']))
    graph.add_edges_from(case['edges'])
    distances = dict(nx.all_pairs_shortest_path_length(graph))
    layer_counts, signatures = Counter(), Counter()
    for s,t in case['demands']:
        eligible = layers(distances,s,t)
        layer_counts.update(eligible)
        signatures.update(blocks(graph,eligible))
    canonical = Counter()
    for sig, amount in signatures.items():
        canonical[min(sig,sig[::-1])] += amount
    memberships = Counter(v for sig in canonical for v in chain.from_iterable(sig))
    multi = sum(amount for sig,amount in signatures.items() if len(sig)>1)
    reverse_merges = sum(sig!=sig[::-1] and sig[::-1] in signatures for sig in signatures)//2
    assert reverse_merges == len(signatures)-len(canonical)
    B = matching_value(layer_counts,exact_peak)
    # The ceiling of a lower bound on the fractional optimum can equal the
    # integer optimum even when the fractional optimum itself is nonintegral.
    # Every admissible proof kind below is valid as a rounded fractional bound.
    fractional_lower = set()
    for e in history:
        if e['event']=='price_witness' and e['lower']==exact_peak:
            fractional_lower.add('prices')
        if e['event']=='matching_witness' and e['lower']==exact_peak:
            fractional_lower.add('matching')
        if e['event']=='bound' and e['origin']=='average' and e['lower']==exact_peak:
            fractional_lower.add('average')
    if B==exact_peak:
        fractional_lower.add('exact layer bound')
    assert fractional_lower, 'An instance needs an independent rounding lower bound before scoring its LP gap'
    return dict(**{k:case[k] for k in CASE_KEYS}, occurrences=sum(signatures.values()),
                multilayer_occurrences=multi, ordered_types=len(signatures), canonical_types=len(canonical),
                repeated_ordered_types=sum(m>1 for m in signatures.values()),
                repeat_occurrences=sum(m-1 for m in signatures.values()),
                reversal_pairs=reverse_merges, canonical_multilayer_types=sum(len(sig)>1 for sig in canonical),
                types_share_any_vertex=int(any(v>1 for v in memberships.values())),
                shared_entrance=int(shared_first(canonical) is not None), optimum=exact_peak,
                layer_bound=B, gap_matching=exact_peak-B, ceiling_fractional=exact_peak,
                gap_fractional_ceiling=0, rounded_fractional_witness=' | '.join(sorted(fractional_lower)))


def groups(rows):
    result=defaultdict(list)
    for r in rows:
        for topology,nodes in ((r['topology'],r['nodes']), (r['topology'],'all'),
                               ('all',r['nodes']), ('all','all')):
            result[topology,nodes].append(r)
    return result


def quantile(sorted_values, p):
    return sorted_values[ceil(len(sorted_values)*p)-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    out = parser.parse_args().out
    if not __debug__:
        parser.error('Run with assertions enabled')
    workload_rows = []
    method_rows = defaultdict(list)
    for key, (case, runs) in inputs().items():
        checked, _ = check_case(case,runs)
        frozen = next(r for r in checked if r['method']==runtime.NAME)
        assert frozen['integer_verified'] and frozen['peak']==frozen['lower']
        trace = next(r['history'] for r in runs if r['method']==runtime.NAME)
        workload_rows.append(structural_record(case,trace,frozen['peak']))
        for row in checked:
            method_rows[row['method']].append(dict(**row, optimum=frozen['peak']))
    metrics = ('occurrences','multilayer_occurrences','ordered_types','canonical_types',
               'repeated_ordered_types','repeat_occurrences','reversal_pairs','canonical_multilayer_types',
               'types_share_any_vertex','shared_entrance')
    summary = []
    for (family,n), items in groups(workload_rows).items():
        counts={m:sum(r[m] for r in items) for m in metrics}
        gh=Counter(r['gap_matching'] for r in items)
        assert sum(gh.values())==len(items)
        summary.append(dict(topology=family,nodes=n,cases=len(items),**counts,
                            multilayer_cases=sum(r['multilayer_occurrences']>0 for r in items),
                            reversed_cases=sum(r['reversal_pairs']>0 for r in items),
                            qualifying_multilayer=sum(r['shared_entrance'] and r['multilayer_occurrences']>0 for r in items),
                            gap_matching_frequencies=' '.join(f'{k}:{v}' for k,v in sorted(gh.items())),
                            zero_rounded_fractional_gap=sum(r['gap_fractional_ceiling']==0 for r in items)))
    timings = []
    for method, rows in method_rows.items():
        for (family,n), items in groups(rows).items():
            times=sorted(r['elapsed_s'] for r in items)
            timings.append(dict(method=method,topology=family,nodes=n,cases=len(items),
                                optimal=sum(r['peak']==r['optimum'] for r in items),
                                exact=sum(r['integer_verified'] for r in items),
                                mean_s=mean(times),median_s=median(times),p75_s=quantile(times,.75),
                                p95_s=quantile(times,.95),max_s=times[-1]))
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out/'structure_by_workload.csv', workload_rows)
    write_csv(out/'structure_by_group.csv', summary)
    write_csv(out/'archived_times_by_group.csv', timings)
    for r in summary:
        if r['nodes']=='all':
            print(r)


if __name__ == '__main__':
    main()
