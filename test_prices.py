"""Small exact checks against direct enumeration of shortest-path choices."""
import itertools
import unittest
from types import SimpleNamespace

import networkx as nx
import numpy as np

from vertex_forwarding.prices import price_bound, verify_price_bound


def planner_for(graph, demands):
    distances = np.asarray([[nx.shortest_path_length(graph, s, t) for t in graph]
                            for s in graph])
    return SimpleNamespace(n=len(graph), D=distances, order=np.argsort(distances),
                           nb=[list(graph[v]) for v in graph], dem=demands)


class PriceChecks(unittest.TestCase):
    def test_against_enumeration(self):
        for graph in nx.graph_atlas_g():
            if not 2 <= len(graph) <= 5 or not nx.is_connected(graph):
                continue
            pairs = list(itertools.permutations(range(len(graph)), 2))
            demands = pairs + [pairs[0]] * 2
            plan = planner_for(graph, demands)
            path_options = [list(nx.all_shortest_paths(graph, s, t)) for s, t in demands]
            for prices in ([1] * len(graph),
                           [13**i if i % 2 == 0 else 0 for i in graph],
                           [10**100] + [1] * (len(graph) - 1)):
                cost = sum(min(sum(prices[v] for v in route[1:-1]) for route in routes)
                           for routes in path_options)
                W = sum(prices)
                expected = (cost + W - 1) // W
                self.assertEqual(price_bound(plan, prices), expected)
                self.assertEqual(verify_price_bound(graph, demands, prices), expected)

    def test_nonadjacent_choices(self):
        # Paths 0-1-3-5 and 0-2-4-5. Extra leaf pairs force a visit at 1 and 4.
        graph = nx.Graph()
        graph.add_nodes_from(range(10))
        graph.add_edges_from([(0,1),(1,3),(3,5),(0,2),(2,4),(4,5),
                              (6,1),(1,7),(8,4),(4,9)])
        demands = [(0,5),(6,7),(8,9)]
        weights = [int(v in (1,4)) for v in graph]
        self.assertEqual(price_bound(planner_for(graph, demands), weights), 2)
        self.assertEqual(verify_price_bound(graph, demands, weights), 2)

    def test_invalid_prices(self):
        graph = nx.path_graph(3)
        plan = planner_for(graph, [(0,2)])
        for weights in ([1,-1,1], [0]*3, [1], [0.25,0,1]):
            with self.assertRaises((ValueError, TypeError)):
                price_bound(plan, weights)
