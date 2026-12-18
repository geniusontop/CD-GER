"""Check tiny instances against explicit enumeration of shortest-path tuples."""
from collections import Counter
from itertools import product
import time
import unittest

import networkx as nx

from vertex_forwarding import planner, runtime


class ExactRouting(unittest.TestCase):
    def test_connected_graph_atlas(self):
        count=0
        for g in nx.graph_atlas_g():
            n=len(g)
            if not 2<=n<=5 or not nx.is_connected(g):
                continue
            pairs=[(0,n-1),(n-1,0),(0,1),(0,n-1)]
            options=[list(nx.all_shortest_paths(g,s,t)) for s,t in pairs]
            optimum=min(max(Counter(v for path in assignment for v in path[1:-1]).values(),default=0)
                        for assignment in product(*options))
            case=dict(nodes=n,edges=list(g.edges),demands=pairs,seed=37,traffic="uniform",order=list(range(len(pairs))))
            p=runtime.Planner(lambda event:None,time.monotonic_ns()+30*10**9,case)
            planner.run(p)
            self.assertLessEqual(p.lower,optimum)
            self.assertGreaterEqual(p.upper,optimum)
            self.assertEqual(p.upper,p.lower)
            count+=1
        self.assertEqual(count,30)


if __name__=="__main__":
    unittest.main()
