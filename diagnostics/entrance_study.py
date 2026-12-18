"""Verify load-profile examples and measure shared-entrance scope on fixed topologies."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from functools import lru_cache
import csv
import hashlib
import io
from itertools import combinations, product
from math import ceil
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import networkx as nx
from diagnostics.class_checks import exact_uniform_cap
from diagnostics.structural_examples import (
    block_occurrences, exact_fractional_routes, hit_ratio, network_at_cap, shared_first,
)
from verify_structure import blocks, layers

DIRECTORY = ROOT / 'data/entrance_study'
COUNTS = ('workloads', 'has_multilayer', 'same_multilayer_across_requests',
          'qualifies', 'qualifies_with_multilayer', 'qualifies_shared_multilayer',
          'qualifies_two_shared_multilayers')
SAMPLES_PER_STRATUM = 8


def examples():
    for counterexample in (False, True):
        graph = nx.Graph()
        descriptions = [('s1', 't1', [('a', 'x'), ('b', 'y')])]
        alternatives = [('a',), ('x',)] if counterexample else [('a', 'x'), ('y', 'b')]
        descriptions.append(('s2', 't2', alternatives))
        requests = [(s, t) for s, t, _ in descriptions]
        for s, t, options in descriptions:
            for option in options:
                nx.add_path(graph, (s, *option, t))
        supports = []
        for s, t, options in descriptions:
            tuples = {tuple(p[1:-1]) for p in nx.all_shortest_paths(graph, s, t)}
            assert tuples == set(options)
            supports.append({frozenset(row) for row in tuples})
        distances = dict(nx.all_pairs_shortest_path_length(graph))
        groups = block_occurrences(graph, distances, requests)
        assert len(groups) == 2 and shared_first(groups) is None
        if counterexample:
            assert hit_ratio(graph, groups)[0] == Fraction(2, 3)
            # Every route assignment makes three visits inside the four vertices.
            weighted = [(('a', 'x'), Fraction(1, 4)), (('b', 'y'), Fraction(3, 4)),
                        (('a',), Fraction(1, 2)), (('x',), Fraction(1, 2))]
            loads = Counter()
            for row, weight in weighted:
                for v in row:
                    loads[v] += weight
            assert set(loads) == {'a', 'b', 'x', 'y'} and set(loads.values()) == {Fraction(3, 4)}
            assert min(max(Counter(v for row in routes for v in row).values())
                       for routes in product(*supports)) == 1
        else:
            assert supports[0] == supports[1] == {frozenset('ax'), frozenset('by')}
            # All pooled integer assignments disentangle to the original tuple choices.
            for left, right in ((1, 1), (2, 1), (1, 3)):
                def visit_totals(options):
                    return {tuple(sum(v in row for row in routes) for v in 'abxy')
                            for routes in product(*options)}
                assert visit_totals([supports[0]] * left + [supports[1]] * right) == visit_totals(
                    [supports[0]] * (left + right))


def all_root_interfaces(graph, distances, root):
    """Check predecessor-set identities without building any individual root-target interval."""
    predecessors = {v: tuple(sorted(u for u in graph[v] if distances[u] + 1 == distances[v]))
                    for v in graph}
    ids = {}
    names = {v: ids.setdefault(row, len(ids)) for v, row in predecessors.items()}
    return all(len({names[u] for u in row}) <= 1 for row in predecessors.values())


def check_recognition():
    rows = []
    for n in range(2, 8):
        counts = Counter()
        for graph in nx.graph_atlas_g():
            if len(graph) != n or not nx.is_connected(graph):
                continue
            distance = dict(nx.all_pairs_shortest_path_length(graph))
            passes = []
            for s in graph:
                complete = True
                for t in graph:
                    if s != t:
                        chain = layers(distance, s, t)
                        complete &= all(graph.has_edge(u, v) for left, right in zip(chain, chain[1:])
                                        for u, v in product(left, right))
                assert complete == all_root_interfaces(graph, distance[s], s)
                passes.append(complete)
            counts['graphs'] += 1
            counts['complete'] += all(passes)
            counts['roots'] += len(passes)
            counts['complete_roots'] += sum(passes)
        rows.append(dict(vertices=n, **counts))
    return rows


def inputs():
    for index, graph in enumerate(nx.graph_atlas_g()):
        if len(graph) in (6, 7) and nx.is_connected(graph):
            yield f'atlas-{len(graph)}', f'G{index}', graph
    for name, generator in [('karate', nx.karate_club_graph), ('davis', nx.davis_southern_women_graph),
                            ('florentine', nx.florentine_families_graph)]:
        graph = nx.convert_node_labels_to_integers(generator(), ordering='sorted')
        yield name, name, graph


def profile(graph, namespace, name, counts, candidates):
    distance = dict(nx.all_pairs_shortest_path_length(graph))
    domains = {}
    for pair in combinations(sorted(graph), 2):
        signatures = blocks(graph, layers(distance, *pair))
        domains[pair] = tuple(sorted(min(b, b[::-1]) for b in signatures))

    @lru_cache(maxsize=None)
    def classify(first, second):
        signatures = set(first + second)
        multi = {b for b in signatures if len(b) > 1}
        repeated = bool(multi.intersection(first, second))
        if not multi:
            return (1, 0, 0, 1, 0, 0, 0)
        eligible = shared_first(dict.fromkeys(signatures, 1)) is not None
        if not eligible:
            return (1, 1, repeated, 0, 0, 0, 0)
        vertices = {b: {v for row in b for v in row} for b in signatures}
        intersections = [(b, c) for b, c in combinations(signatures, 2)
                         if (b in multi or c in multi) and vertices[b] & vertices[c]]
        two_multi = any(b in multi and c in multi for b, c in intersections)
        return (1, 1, repeated, 1, 1, bool(intersections), two_multi)

    for left, right in combinations(domains, 2):
        result = classify(domains[left], domains[right])
        counts.update(key for key, yes in zip(COUNTS, result) if yes)
        if result[-2]:
            stratum = 'multi-multi' if result[-1] else 'multi-single'
            ticket = hashlib.sha256(f'{name}/{left}/{right}'.encode()).hexdigest()
            pool = candidates[namespace, stratum]
            candidate = (ticket, name, left, right)
            if len(pool) < SAMPLES_PER_STRATUM or candidate < pool[-1]:
                pool.append(candidate)
                pool.sort()
                del pool[SAMPLES_PER_STRATUM:]


def verify_case(graph, requests):
    distance = dict(nx.all_pairs_shortest_path_length(graph))
    shortest = {(s, t): list(nx.all_shortest_paths(graph, s, t)) for s, t in requests}
    groups = shared_first(block_occurrences(graph, distance, requests))
    assert groups and any(len(b) > 1 for b in groups)
    vertices = sorted({v for block in groups for row in block for v in row})
    optimum = exact_uniform_cap(graph, groups, vertices)
    below = optimum - Fraction(1, 2 * len(graph)**2)
    network, source, sink = network_at_cap(graph, groups, below.numerator, below.denominator)
    cut, (left, right) = nx.minimum_cut(network, source, sink)
    assert cut < below.denominator * sum(groups.values())
    witness = {v for v in vertices if ('in', v) in left and ('out', v) in right}

    # Evaluate this candidate price on full original paths, independently of the cut.
    numerator = sum(min(sum(v in witness for v in path[1:-1]) for path in shortest[s, t])
                    for s, t in requests)
    assert witness and Fraction(numerator, len(witness)) == optimum
    for cap in (optimum, Fraction(ceil(optimum))):
        exact_fractional_routes(graph, groups, requests, shortest, distance, cap)
    layer_groups = Counter((row,) for s, t in requests for row in layers(distance, s, t))
    layer_cap = exact_uniform_cap(graph, layer_groups, vertices)
    assert layer_cap <= optimum
    return optimum, sorted(witness), layer_cap


def render(rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='write regenerated CSVs in this directory')
    args = parser.parse_args()
    if not __debug__:
        parser.error('verification requires Python assertions')
    examples()
    totals = defaultdict(Counter)
    candidates = defaultdict(list)
    graphs = {}
    for namespace, name, graph in inputs():
        graphs[name] = graph
        counts = totals[namespace]
        counts['graphs'] += 1
        profile(graph, namespace, name, counts, candidates)
    summaries = [dict(collection=family, graphs=counts['graphs'], **{k: counts[k] for k in COUNTS})
                 for family, counts in totals.items()]
    samples = []
    for (namespace, stratum), choices in sorted(candidates.items()):
        for _, name, first, second in choices:
            for m1, m2 in ((1, 1), (3, 2)):
                demand = [first] * m1 + [second] * m2
                value, witness, layer_cap = verify_case(graphs[name], demand)
                samples.append(dict(collection=namespace, graph=name, shared=stratum,
                                    s1=first[0], t1=first[1], s2=second[0], t2=second[1],
                                    m1=m1, m2=m2, layer_fractional=str(layer_cap),
                                    matching_bound=ceil(layer_cap), fractional=str(value), integral=ceil(value),
                                    price_vertices=' '.join(map(str, witness))))
    recognition = check_recognition()
    for filename, rows in [('coverage.csv', summaries), ('exact_checks.csv', samples),
                           ('recognition.csv', recognition)]:
        data = render(rows)
        if args.out is None:
            assert (DIRECTORY / filename).read_text() == data, filename
        else:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / filename).write_text(data)
    print(render(summaries), end='')
    print(render(recognition), end='')
    print(f'{len(samples)} fractional and integral route checks, including repeated requests.')


if __name__ == '__main__':
    main()
