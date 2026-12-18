"""Price-guided shortest-path routing with checkable bounds and an exact fallback."""
from collections import Counter
import math
import time

import numpy as np
from numba import njit
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_flow, breadth_first_order

from . import runtime as benchmark
from .prices import price_bound
from .residual import residual_flow

core = benchmark.core


def _matching(p):
    """Test the incumbent minus one first and extract a Hall witness on failure."""
    counts = Counter(group for row in p.L for group in row)
    groups = list(counts)
    g = len(groups)
    total = sum(counts.values())
    sink = g + p.n + 1
    rows = [0]*g
    cols = list(range(1, g+1))
    capacities = list(counts.values())
    for j, group in enumerate(groups, 1):
        for v in group:
            rows.append(j)
            cols.append(g+1+v)
            # Strictly above possible group flow, so a residual min-cut
            # cannot divide an accessible group from an eligible vertex.
            capacities.append(counts[group]+1)
    rows.extend(range(g+1, sink))
    cols.extend([sink]*p.n)
    capacities.extend([0]*p.n)
    rows, cols, capacities = map(np.asarray, (rows, cols, capacities))

    lower, upper = p.lower, p.upper
    best_flow, witness = None, None
    while lower < upper:
        cap = upper-1 if best_flow is None else (upper+lower)//2
        capacities[-p.n:] = cap
        network = csr_matrix((capacities, (rows, cols)), shape=(sink+1,sink+1))
        flow = maximum_flow(network, 0, sink)
        if flow.flow_value == total:
            upper, best_flow = cap, flow.flow.tocsr()
        else:
            lower = cap+1
            residual = network - flow.flow
            residual.eliminate_zeros()
            reachable = breadth_first_order(residual, 0, directed=True, return_predecessors=False)
            witness = sorted(int(v-g-1) for v in reachable if g+1 <= v < sink)
    if witness is not None:
        p.emit(dict(event='matching_witness', vertices=witness, lower=lower))
    p.bound(lower, 'matching')
    if p.closed():
        return None
    assigned = {}
    for idx, group in enumerate(groups,1):
        start, end = best_flow.indptr[idx:idx+2]
        assigned[group] = [int(v-g-1) for v, amount in
                           zip(best_flow.indices[start:end], best_flow.data[start:end])
                           if g+1<=v<sink and amount>0 for _ in range(int(amount))]
    return [[assigned[group].pop() for group in row] for row in p.L]


@njit(cache=True)
def _repair(demands, adj, distances, order, prefs, initial, target, permutations, noise):
    """Escape routing plateaus by increasing the cost of repeatedly overloaded vertices."""
    paths = initial.copy()
    n = len(adj)
    loads = np.zeros(n, np.int32)
    for i, (s, t) in enumerate(demands):
        for v in paths[i, 1:distances[s,t]]:
            loads[v] += 1
    penalties = np.ones(n, np.float64)
    best = paths.copy()
    best_peak = loads.max()
    for k, perm in enumerate(permutations):
        if best_peak <= target:
            break
        for i in perm:
            s, t = demands[i]
            d = distances[s,t]
            for v in paths[i, 1:d]:
                loads[v] -= 1
            weights = ((2. * loads + 1.) / (2. * (target + 1))
                       + noise[k] + 64. * penalties * np.maximum(0, loads + 1 - target))
            new = core.route(s, t, adj, distances, order, weights, prefs[i])
            paths[i, :d+1] = new
            for v in new[1:d]:
                loads[v] += 1
        peak = loads.max()
        if peak < best_peak:
            best_peak = peak
            best = paths.copy()
        penalties += np.maximum(0, loads - target)
    return best


def _repair_candidate(p, paths, target, passes):
    permutations = np.asarray([p.rng.permutation(len(p.dem)) for _ in range(passes)], dtype=np.int32)
    noise = p.rng.uniform(0., 1., (passes, p.n))
    return core.lists(_repair(p.dem, p.adj, p.D, p.order, p.prefs, core.pad(paths,p.D),
                              target, permutations, noise))


def warm_kernels(planner):
    """Compile the additional kernel on a separate tiny fixture before timed comparisons."""
    paths = planner.construct(planner.blank)
    _repair_candidate(planner, paths, max(1, planner.lower), 1)


def _remaining(p):
    return (p.deadline-time.monotonic_ns()) / 1e9


def _solve(p, form, integer, lower=0, upper=np.inf):
    remaining = _remaining(p)
    reserve = min(.100, max(.002, .15 * remaining))
    if remaining <= reserve:
        return None
    core.LIMIT = remaining - reserve
    res = core.solve(form.matrix, integer, lower, upper)
    dual = getattr(res, 'mip_dual_bound', None)
    p.emit(dict(event='solver', status=int(res.status), message=str(res.message),
                time_limit=core.LIMIT, objective=None if res.fun is None else float(res.fun),
                dual=None if dual is None else float(dual)))
    return res


def _record_prices(p, raw):
    # Only the recomputed integer inequality can raise the lower bound.
    weights = np.rint(np.maximum(0., raw) * 1_000_000).astype(np.int64)
    if weights.any():
        value = price_bound(p, weights)
        if value > p.lower:
            p.emit(dict(event='price_witness', prices=weights.tolist(), lower=value))
            p.bound(value, 'integer prices')
