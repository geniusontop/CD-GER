"""Integer lower bounds from nonnegative prices on internal vertex visits."""
from collections import Counter
from operator import index


def _prices(values, n):
    weights = tuple(index(value) for value in values)
    if len(weights) != n or min(weights, default=0) < 0 or not any(weights):
        raise ValueError("Supply a nonzero vector of nonnegative integer vertex prices")
    return weights


def price_bound(planner, prices):
    """Bound the optimum using the minimum cost of each shortest route.

    For total price W and minimum route costs c_r, every routing of peak U
    satisfies sum(c_r) <= sum_v w_v * load_v <= W * U. The directed sweep
    counts exactly one price per internal visit. Python integers preserve
    the inequality for arbitrary price magnitudes.
    """
    w = _prices(prices, planner.n)
    by_sink = {}
    for source, target in planner.dem:
        by_sink.setdefault(int(target), Counter())[int(source)] += 1
    total = 0
    for t, sources in by_sink.items():
        dist = planner.D[t].tolist()
        cost = [0] * planner.n
        for node in planner.order[t, 1:]:
            u = int(node)
            cost[u] = min(cost[v] + (0 if v == t else w[v])
                          for v in planner.nb[u] if dist[v] == dist[u] - 1)
        total += sum(cost[s] * count for s, count in sources.items())
    W = sum(w)
    return (total + W - 1) // W


def verify_price_bound(graph, demands, prices):
    """Independent checker using lexicographic hop count and price, via Dijkstra."""
    import networkx as nx

    w = _prices(prices, len(graph))
    W = sum(w)
    # Every simple path costs at most W in prices, so one extra hop dominates.
    step = W + 1
    groups = {}
    for source, target in demands:
        groups.setdefault(int(source), Counter())[int(target)] += 1
    total = 0
    for source, targets in groups.items():
        def edge_cost(u, v, data):
            return step + (0 if u == source else w[u])
        best = nx.single_source_dijkstra_path_length(graph, source, weight=edge_cost)
        total += sum((best[t] % step) * count for t, count in targets.items())
    return (total + W - 1) // W
