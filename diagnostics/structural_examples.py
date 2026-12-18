"""Check the shared-boundary flow corollary and the paper's two price examples."""
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import chain, combinations, combinations_with_replacement, permutations, product
from pathlib import Path
import sys

import networkx as nx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verify_structure import blocks, layers


def block_occurrences(graph, distances, demands):
    groups = Counter()
    for s, t in demands:
        for signature in blocks(graph, layers(distances, s, t)):
            groups[min(signature, signature[::-1])] += 1
    return groups


def shared_first(groups):
    """Orient each distinct type so that all its shared vertices are in its first layer."""
    memberships = Counter(v for b in groups for v in chain.from_iterable(b))
    oriented = {}
    for b, count in groups.items():
        shared = {v for level in b for v in level if memberships[v] > 1}
        if shared <= set(b[0]):
            oriented[b] = count
        elif shared <= set(b[-1]):
            oriented[b[::-1]] = count
        else:
            return None
    return oriented


def network_at_cap(graph, oriented, z, scale=1):
    """Build a split network at vertex capacity z and type supplies scaled by scale."""
    source, sink = ("source",), ("sink",)
    network = nx.DiGraph()
    network.add_nodes_from((source, sink))
    limit = scale * sum(oriented.values()) + 1
    for j, (levels, count) in enumerate(oriented.items()):
        terminal = ("type", j)
        for level in levels:
            for v in level:
                network.add_edge(("in", v), ("out", v), capacity=z)
        for v in levels[0]:
            network.add_edge(source, ("in", v), capacity=limit)
        for left, right in zip(levels, levels[1:]):
            for v, w in product(left, right):
                if graph.has_edge(v, w):
                    network.add_edge(("out", v), ("in", w), capacity=limit)
        for v in levels[-1]:
            network.add_edge(("out", v), terminal, capacity=limit)
        network.add_edge(terminal, sink, capacity=scale*count)
    return network, source, sink


def cap_test(graph, oriented, z):
    """Return the maximum dispatch and the physical vertex set of a minimum cut."""
    network, source, sink = network_at_cap(graph, oriented, z)
    value, (reachable, other) = nx.minimum_cut(network, source, sink)
    cut = {v for v in graph if ("in", v) in reachable and ("out", v) in other}
    return value, cut


def hit_ratio(graph, groups):
    """Enumerate physical vertex subsets and block tuples without any flow solver."""
    routes = {}
    for block in groups:
        options = [frozenset(seq) for seq in product(*block)
                   if all(graph.has_edge(a, b) for a, b in zip(seq, seq[1:]))]
        assert options
        routes[block] = options
    vertices = sorted({v for block in groups for layer in block for v in layer})
    best = Fraction(0)
    witness = frozenset([next(iter(graph))])
    # Adding unused vertices leaves H unchanged and only enlarges the denominator.
    for size in range(1, len(vertices)+1):
        for chosen in combinations(vertices, size):
            subset = frozenset(chosen)
            hit = sum(mult for block, mult in groups.items()
                      if all(subset & option for option in routes[block]))
            ratio = Fraction(hit, size)
            if ratio > best:
                best, witness = ratio, subset
    return best, witness


def exact_fractional_routes(graph, oriented, demands, shortest, distances, value):
    """Decompose a denominator-scaled integer flow and verify every reconstructed route."""
    top, scale = value.numerator, value.denominator
    network, source, sink = network_at_cap(graph, oriented, top, scale)
    volume, arcs = nx.maximum_flow(network, source, sink)
    required = scale*sum(oriented.values())
    assert volume == required
    types = list(oriented)
    pieces = defaultdict(list)
    for _ in range(volume):
        u = source
        vertices = []
        while u != sink:
            v = next(v for v, amount in arcs[u].items() if amount > 0)
            arcs[u][v] -= 1
            if v[0] == "in":
                vertices.append(v[1])
            if v[0] == "type":
                signature = types[v[1]]
                assert len(vertices) == len(signature)
                assert all(x in layer for x, layer in zip(vertices, signature))
                assert all(graph.has_edge(a,b) for a,b in zip(vertices, vertices[1:]))
                pieces[signature].append(tuple(vertices))
            u = v
    assert all(not any(outgoing.values()) for outgoing in arcs.values())
    assert all(len(pieces[key]) == scale*m for key,m in oriented.items())

    visits = Counter()
    for s,t in demands:
        original = blocks(graph, layers(distances, s, t))
        for _ in range(scale):
            path = [s]
            for signature in original:
                if signature in pieces and pieces[signature]:
                    path.extend(pieces[signature].pop())
                else:
                    path.extend(reversed(pieces[signature[::-1]].pop()))
            path.append(t)
            assert path in shortest[s,t]
            visits.update(path[1:-1])
    assert not any(pieces.values())
    assert Fraction(max(visits.values(),default=0),scale) == value


def check(graph, demands, shortest, distances):
    groups = shared_first(block_occurrences(graph, distances, demands))
    if groups is None:
        return False
    options = [shortest[s, t] for s, t in demands]
    optimum = min(max(Counter(v for path in assignment for v in path[1:-1]).values(), default=0)
                  for assignment in product(*options))
    rational, witness = hit_ratio(graph, groups)
    exact_fractional_routes(graph, groups, demands, shortest, distances, rational)
    assert -(-rational.numerator // rational.denominator) == optimum
    binary_cost = sum(min(sum(v in witness for v in path[1:-1]) for path in routes)
                      for routes in options)
    assert Fraction(binary_cost, len(witness)) == rational
    count = sum(groups.values())
    assert cap_test(graph, groups, optimum)[0] == count
    if optimum:
        value, witness = cap_test(graph, groups, optimum-1)
        assert value < count and witness
        cost = sum(min(sum(v in witness for v in path[1:-1]) for path in routes)
                   for routes in options)
        assert (cost+len(witness)-1)//len(witness) == optimum
    return True


def distances_and_routes(graph):
    d = dict(nx.all_pairs_shortest_path_length(graph))
    paths = {(s, t):list(nx.all_shortest_paths(graph, s, t)) for s, t in permutations(graph, 2)}
    return d, paths


def check_gap():
    paths = (("s1","a","b","t1"), ("s1","c","d","t1"),
             ("s2","a","c","t2"), ("s2","b","d","t2"))
    graph = nx.Graph()
    for path in paths:
        nx.add_path(graph, path)
    demands = [("s1","t1"),("s2","t2")]
    choices = [list(nx.all_shortest_paths(graph,s,t)) for s,t in demands]
    assert [{tuple(p) for p in routes} for routes in choices] == [set(paths[:2]), set(paths[2:])]
    assert all(len(set(p[1:-1]) & set(q[1:-1]))==1 for p,q in product(*choices))
    # Twice the fractional loads for a half-half split, plus an explicit layer matching.
    assert Counter(v for p in paths for v in p[1:-1]) == {v:2 for v in "abcd"}
    independently_chosen = (("a","d"),("b","c"))
    assert sorted(chain.from_iterable(independently_chosen)) == list("abcd")
    for routes,pair in zip(choices, independently_chosen):
        assert all(any(p[i]==v for p in routes) for i,v in enumerate(pair,1))
    d = dict(nx.all_pairs_shortest_path_length(graph))
    groups = block_occurrences(graph,d,demands)
    assert shared_first(groups) is None
    assert hit_ratio(graph,groups)[0] == 1
    # All four integral assignments have peak two, although the hitting ratio
    # and the explicit half-half fractional routing attain only one.
    assert min(max(Counter(v for p in picked for v in p[1:-1]).values())
               for picked in product(*choices)) == 2



def check_compression():
    from vertex_forwarding import core
    from vertex_forwarding.formulations import build_formulation
    import numpy as np
    for h, q in ((2,2),(4,3),(7,5)):
        g = nx.Graph()
        g.add_nodes_from(range(2*h+2*q))
        nx.add_path(g,range(h))
        nx.add_path(g,range(h,2*h))
        demands = []
        for i in range(q):
            source, target = 2*h+2*i, 2*h+2*i+1
            g.add_edges_from(((source,0),(source,h),(h-1,target),(2*h-1,target)))
            demands.append((source,target))
        d, routes = distances_and_routes(g)
        for oriented in (demands,[(t,s) if i % 2 else (s,t) for i,(s,t) in enumerate(demands)]):
            forward = Counter(block for s,t in oriented for block in blocks(g,layers(d,s,t)))
            canon = block_occurrences(g,d,oriented)
            assert len(canon)==1 and len(forward)==(1 if oriented==demands else 2)
            sig = next(iter(canon))
            arcs = len(sig[0])+len(sig[-1])+sum(g.has_edge(u,v) for a,b in zip(sig,sig[1:]) for u,v in product(a,b))
            assert arcs == 2*h+2
            assert check(g,oriented,routes,d)
            dem = np.asarray(oriented,dtype=np.int32)
            D,nb,_,_,L = core.prepare(g,dem)
            for kind, expected in (("raw",q*(2*h+2)),("destination",2*h*q)):
                form = build_formulation(kind,g,dem,D,nb,L)
                assert form.matrix[5] == expected


def check_shared_example():
    graph = nx.Graph()
    first = (("a","x"),("b","x"),("c","y"),("c","z"))
    second = (("c","u"),("d","v"))
    for s,t,options in (("s1","t1",first),("s2","t2",second)):
        for a,b in options:
            nx.add_path(graph,[s,a,b,t])
    d,routes = distances_and_routes(graph)
    for pair,expected in [(("s1","t1"),first),(("s2","t2"),second)]:
        assert {tuple(p[1:-1]) for p in routes[pair]} == set(expected)
    demands = [("s1","t1")]*3+[("s2","t2")]
    groups = shared_first(block_occurrences(graph,d,demands))
    assert groups is not None and len(groups)==2 and all(len(block)==2 for block in groups)
    for block in groups:
        assert "c" in block[0]
    assert hit_ratio(graph,groups)[0] == Fraction(3,2)
    assert check(graph,demands,routes,d)

    # Three quarters on each first-type tuple; one unit on the second-type dv.
    fractional = Counter()
    for pair,amount in [(p,Fraction(3,4)) for p in first]+[(("d","v"),Fraction(1))]:
        for v in pair:
            fractional[v] += amount
    assert fractional["c"] == fractional["x"] == max(fractional.values()) == Fraction(3,2)
    integer = Counter(chain.from_iterable([first[0],first[1],first[2],second[1]]))
    assert max(integer.values()) == 2
    # Independent layer assignments at capacity one can use a,b,c,d and x,y,z,v.
    independent = [("a","x"),("b","y"),("c","z"),("d","v")]
    assert len(set(chain.from_iterable(independent)))==8
    for (s,t),choices in zip(demands,independent):
        assert all(v in level for v,level in zip(choices,layers(d,s,t)))


def main():
    check_gap()
    check_shared_example()
    check_compression()
    categories = Counter()
    tested = covered = 0
    for graph in nx.graph_atlas_g():
        if not 2 <= len(graph) <= 5 or not nx.is_connected(graph):
            continue
        d, routes = distances_and_routes(graph)
        for requests in combinations_with_replacement(routes, 2):
            tested += 1
            qualifies = check(graph, requests, routes, d)
            covered += qualifies
            signatures = block_occurrences(graph,d,requests)
            memberships = Counter(v for sig in signatures for v in chain.from_iterable(sig))
            shared = any(k>1 for k in memberships.values())
            multilayer = any(len(sig)>1 for sig in signatures)
            categories[qualifies,shared,multilayer] += 1
    # Two different multi-layer types with a shared entrance and disjoint exits.
    graph = nx.Graph()
    for path in (("s1","a","c","t1"),("s1","b","d","t1"),("s2","a","e","t2"),("s2","b","f","t2")):
        nx.add_path(graph,path)
    d, routes = distances_and_routes(graph)
    for k in range(1,5):
        requests = [("s1","t1")]*k + [("t2","s2")]*2
        types = shared_first(block_occurrences(graph,d,requests))
        assert types is not None and len(types)==2 and all(len(b)==2 for b in types)
        assert check(graph,requests,routes,d)
    graph = nx.Graph()
    for path in (("s","a","x","t"),("s","b","x","t"),("s","c","y","t"),("s","c","z","t")):
        nx.add_path(graph,path)
    d, routes = distances_and_routes(graph)
    assert check(graph,[("s","t")]*3,routes,d)
    assert categories == {(True,False,False):4875, (True,True,False):48}
    print(f"Shared entrance: {covered}/{tested} atlas multisets; 48 share vertices across types,"
          " 0 contain a multilayer type, and 0 have both.")
    print("Exact rational min-max values match reconstructed fractional routes and binary prices."
          " Two overlapping multilayer types give matching bound 1, fractional optimum 3/2,"
          " and integer optimum 2. Outside the condition the eight-vertex example has values 1,1,2.")


if __name__ == "__main__":
    main()
