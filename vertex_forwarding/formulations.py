from collections import Counter,defaultdict
from dataclasses import dataclass
from typing import Callable
import numpy as np
from scipy.sparse import coo_matrix
from . import core

@dataclass
class Formulation:
    matrix: tuple
    decode: Callable

def _destination(graph, demands, distance, neighbors, layers):
    """Uncapacitated downhill flow. Final, deterministic hops into t are implicit."""
    n = len(graph)
    by_target = defaultdict(list)
    for i, (s, t) in enumerate(demands):
        by_target[int(t)].append((i, int(s)))
    eq_row, eq_col, signs = [], [], []
    rhs, heads, upper = [], [], []
    adjacency = {}
    for t, requests in by_target.items():
        sources = Counter(s for _, s in requests)
        tails = {s for s in sources if distance[s, t] >= 2}
        for i, _ in requests:
            for layer in layers[i][:-1]:
                tails.update(layer)
        row_for = {u: len(rhs) + k for k, u in enumerate(sorted(tails))}
        rhs.extend(sources[u] for u in row_for)
        outgoing = {}
        for u in row_for:
            outgoing[u] = []
            for v in sorted(neighbors[u]):
                if distance[v,t] != distance[u,t] - 1:
                    continue
                j = len(heads)
                heads.append(v)
                upper.append(len(requests))
                outgoing[u].append((v,j))
                eq_row.append(row_for[u]); eq_col.append(j); signs.append(1)
                if v in row_for:
                    eq_row.append(row_for[v]); eq_col.append(j); signs.append(-1)
        adjacency[t] = outgoing
    m = len(heads)
    eq = coo_matrix((signs,(eq_row,eq_col)),shape=(len(rhs),m+1)).tocsr()
    loads = coo_matrix((np.r_[np.ones(m),-np.ones(n)],
                        (np.r_[np.array(heads,int),np.arange(n)],np.r_[np.arange(m),np.full(n,m)])),
                       shape=(n,m+1)).tocsr()
    storage = sum(a.nbytes for mat in (eq, loads) for a in (mat.data,mat.indices,mat.indptr))
    matrix = (eq,np.asarray(rhs,float),loads,np.r_[upper,np.inf],None,m,storage)

    def decode(x):
        flow = np.rint(x[:m]).astype(np.int64)
        if np.any(flow < 0) or np.max(np.abs(x[:m]-flow), initial=0.) > 1e-5:
            raise ValueError('An integer flow is required')
        paths = []
        for s, t in demands:
            path = [int(s)]
            while distance[path[-1],t] >= 2:
                for v, j in adjacency[t][path[-1]]:
                    if flow[j] > 0:
                        path.append(v)
                        flow[j] -= 1
                        break
                else:
                    raise ValueError('Flow cannot be decomposed at this source')
            path.append(int(t))
            paths.append(path)
        if np.any(flow):
            raise ValueError('Unused positive flow after decomposition')
        return paths
    return Formulation(matrix, decode)

def build_formulation(kind,graph,demands,distances,neighbors,layers):
    if kind == "destination":
        return _destination(graph,demands,distances,neighbors,layers)
    if kind != "raw":
        raise ValueError(kind)
    blocks = [[layer] if layer else [] for layer in layers]
    matrix = core.model(blocks,neighbors,len(graph))
    def decode(x):
        return core.decode(matrix,x,demands,blocks,None,True)
    return Formulation(matrix,decode)
