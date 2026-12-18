"""Exact checks for shared-entrance load constraints and distance-hereditary intervals."""
from collections import Counter
from fractions import Fraction
from itertools import combinations, product

import networkx as nx

if __package__:
    from .structural_examples import block_occurrences, network_at_cap, shared_first
else:
    from structural_examples import block_occurrences, network_at_cap, shared_first
from verify_structure import layers


def is_distance_hereditary(graph, distances):
    """Enumerate induced paths, independently of the interval-layer criterion."""
    for source in graph:
        stack = [(source,)]
        while stack:
            path = stack.pop()
            if len(path) - 1 != distances[source][path[-1]]:
                return False
            for v in graph[path[-1]]:
                if v not in path and all(v not in graph[u] for u in path[:-1]):
                    stack.append((*path, v))
    return True


def check_distance_hereditary_atlas():
    graphs = pairs = boundaries = branching = 0
    for graph in nx.graph_atlas_g():
        if len(graph) < 2 or not nx.is_connected(graph):
            continue
        distances = dict(nx.all_pairs_shortest_path_length(graph))
        if not is_distance_hereditary(graph, distances):
            continue
        graphs += 1
        for source, target in combinations(graph, 2):
            pairs += 1
            chain = layers(distances, source, target)
            for left, right in zip(chain, chain[1:]):
                assert all(graph.has_edge(a, b) for a, b in product(left, right))
                boundaries += 1
                branching += min(len(left), len(right)) > 1
    assert branching > 0
    print(f'Distance-hereditary atlas, orders 2–7: {graphs} connected graphs, {pairs} pairs, '
          f'{boundaries} complete internal interfaces, {branching} with choices on both sides.')


def overlapping_blocks():
    graph = nx.Graph()
    for s, a, b, t in (("s1", "a", "x", "t1"), ("s1", "b", "y", "t1"),
                       ("s2", "a", "u", "t2"), ("s2", "c", "v", "t2")):
        nx.add_path(graph, (s, a, b, t))
    requests = [("s1", "t1"), ("s2", "t2")]
    groups = shared_first(block_occurrences(graph, dict(nx.all_pairs_shortest_path_length(graph)), requests))
    assert groups is not None and len(groups) == 2 and all(len(b) == 2 for b in groups)
    route_sets = [list(nx.all_shortest_paths(graph, s, t)) for s, t in requests]
    vertices = sorted({v for paths in route_sets for path in paths for v in path[1:-1]})
    return graph, groups, route_sets, vertices


def forced_counts(graph, groups, vertices):
    """Tabulate the nontrivial subset inequalities by enumerating admissible tuples."""
    paths = {block: [set(p) for p in product(*block)
                     if all(graph.has_edge(a, b) for a, b in zip(p, p[1:]))]
             for block in groups}
    inequalities = []
    for size in range(1, len(vertices) + 1):
        for indices in combinations(range(len(vertices)), size):
            subset = {vertices[i] for i in indices}
            hit = sum(mult for block, mult in groups.items()
                      if all(route & subset for route in paths[block]))
            if hit:
                inequalities.append((indices, hit))
    return inequalities


def enumerate_scaled_loads(route_sets, vertices, scale):
    loads = set()
    for assignment in product(*(route_sets * scale)):
        totals = Counter(v for path in assignment for v in path[1:-1])
        loads.add(tuple(totals[v] for v in vertices))
    return loads


def vectors_of_total(total, dimension):
    if dimension == 1:
        yield (total,)
        return
    for first in range(total + 1):
        for suffix in vectors_of_total(total - first, dimension - 1):
            yield (first, *suffix)


def network_feasible(graph, groups, vertices, caps, scale):
    # A half-integral vector is tested by multiplying all capacities and supplies by two.
    network, source, sink = network_at_cap(graph, groups, 0, scale)
    for vertex, capacity in zip(vertices, caps):
        network[("in", vertex)][("out", vertex)]["capacity"] = capacity
    return nx.maximum_flow_value(network, source, sink) == scale * sum(groups.values())


def exact_uniform_cap(graph, groups, vertices):
    """Recover the fractional maximum density using only integer maximum-flow queries."""
    n = len(graph)
    lo, hi = Fraction(0), Fraction(sum(groups.values()))
    if network_feasible(graph, groups, vertices, [0] * len(vertices), 1):
        return lo
    while (hi - lo) * n * n >= 1:
        mid = (lo + hi) / 2
        if network_feasible(graph, groups, vertices, [mid.numerator] * len(vertices), mid.denominator):
            hi = mid
        else:
            lo = mid
    candidates = {Fraction((k * hi.numerator) // hi.denominator, k) for k in range(1, n + 1)}
    result, = (value for value in candidates if lo < value <= hi)
    return result


def check_load_sets():
    graph, groups, route_sets, vertices = overlapping_blocks()
    inequalities = forced_counts(graph, groups, vertices)
    optimum = max(Fraction(hit, len(indices)) for indices, hit in inequalities)
    assert exact_uniform_cap(graph, groups, vertices) == optimum
    for scale in (1, 2):
        attainable = enumerate_scaled_loads(route_sets, vertices, scale)
        total = sum(next(iter(attainable)))

        def satisfies(caps):
            return all(sum(caps[i] for i in subset) >= scale * hit for subset, hit in inequalities)

        checked = 0
        for loads in vectors_of_total(total, len(vertices)):
            assert satisfies(loads) == (loads in attainable)
            checked += 1
        # Capacities above individual loads are allowed. Include zeros and capacities
        # with slack, and check subset inequalities against both independent oracles.
        for caps in product((0, scale, scale + 1), repeat=len(vertices)):
            oracle = any(all(value <= cap for value, cap in zip(loads, caps)) for loads in attainable)
            assert oracle == satisfies(caps) == network_feasible(graph, groups, vertices, caps, scale)
        print(f'Scale {scale}: {len(attainable)} attainable vectors among {checked} fixed-total '
              f'candidates and {3 ** len(vertices)} heterogeneous capacity tests.')
    print(f'Exact fractional peak recovered by capacity bisection: {optimum}.')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run this verification with assertions enabled.')
    check_distance_hereditary_atlas()
    check_load_sets()
