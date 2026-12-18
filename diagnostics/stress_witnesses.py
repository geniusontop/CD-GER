"""Check the exact analytic optima on the controlled stress graphs."""
from collections import Counter
from fractions import Fraction
from itertools import product
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diagnostics.stress_cases import case_data, graph_and_pairs
import networkx as nx


def shortest_options(graph, pair):
    return {tuple(p[1:-1]) for p in nx.all_shortest_paths(graph, *pair)}


def check_gap(name, copies, multiplicity):
    graph, requests = graph_and_pairs(case_data(name))
    groups = Counter(map(tuple, requests))
    assert len(groups) == 2*copies
    for i in range(copies):
        start = 8*i
        rows = shortest_options(graph, (start, start+1))
        cols = shortest_options(graph, (start+2, start+3))
        assert groups[start, start+1] == groups[start+2, start+3] == multiplicity
        assert len(rows) == len(cols) == 2
        assert {v for route in rows for v in route} == set(range(start+4, start+8))
        assert all(len(p) == 2 for p in rows | cols)
        assert all(len(set(p) & set(q)) == 1 for p,q in product(rows,cols))
        assert set.intersection(*map(set,rows)) == set.intersection(*map(set,cols)) == set()
        # Half-and-half splits put m units on each of the four visited vertices.
        frac = Counter()
        for pair in list(rows) + list(cols):
            for v in pair:
                frac[v] += Fraction(multiplicity, 2)
        assert sorted(frac.values()) == [multiplicity]*4
        # Enumerate all local integer allocations via their two route counts.
        row1, row2 = rows
        col1, col2 = cols
        peaks = []
        for a, b in product(range(multiplicity+1), repeat=2):
            counts = Counter()
            for path, amount in ((row1,a),(row2,multiplicity-a),(col1,b),(col2,multiplicity-b)):
                for v in path:
                    counts[v] += amount
            peaks.append(max(counts.values()))
        assert min(peaks) == 2*((multiplicity+1)//2)
    return multiplicity, 2*((multiplicity+1)//2)


def check_overlap():
    graph, requests = graph_and_pairs(case_data("overlap-8"))
    groups = Counter(map(tuple, requests))
    assert len(groups) == 16
    for i in range(8):
        off = 13*i
        first = shortest_options(graph,(off,off+1))
        second = shortest_options(graph,(off+2,off+3))
        assert groups[off,off+1] == 3 and groups[off+2,off+3] == 1
        assert first == {(off+a,off+b) for a,b in ((4,8),(5,8),(6,9),(6,10))}
        assert second == {(off+6,off+11),(off+7,off+12)}
        cut = {off+6, off+8}
        assert all(cut.intersection(p) for p in first)
        fractional = Counter({off+7:1,off+12:1})
        for p in first:
            for v in p:
                fractional[v] += Fraction(3,4)
        assert max(fractional.values()) == Fraction(3,2)
        assert min(max(Counter(v for p in chosen for v in p).values())
                   for chosen in product(first,first,first,second)) == 2


def check_reversal():
    graph, requests = graph_and_pairs(case_data("reversed"))
    groups = Counter(map(tuple, requests))
    tracks = (tuple(range(12)),tuple(range(12,24)))
    assert len(groups) == 16 and all(k == 4 for k in groups.values())
    for (s,t) in groups:
        choices = tracks if s<t else tuple(tuple(reversed(x)) for x in tracks)
        assert shortest_options(graph,(s,t)) == set(choices)
    # Every path traverses one whole track. Assign two copies of every pair
    # to each track. Its vertices then receive exactly half of all requests.
    assert 2*len(groups) == len(requests)//2 == 32


if __name__ == "__main__":
    assert check_gap("gap-4",4,1) == (1,2)
    assert check_gap("gap-24",24,3) == (3,4)
    check_overlap()
    check_reversal()
    print("Verified local shortest-path sets, attainable peaks and analytic stress fixtures.")
