"""Fixed inputs for the follow-up stress and representation studies."""
from itertools import permutations
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vertex_forwarding import runtime
from diagnostics.formulations import inputs

nx, np = runtime.nx, runtime.np
SEED = 731401
ROUTING_CASES = (
    "grid-400", "grid-900", "sparse-512", "sparse-1024",
    "all-pairs-36", "all-pairs-64", "gap-4", "gap-24", "overlap-8", "reversed",
)
STAGE_CAPS = {"common-sink": 16, "shared-1024": 84, "reversed": 32, "gap-24": 3, "overlap-8": 2}


def reversal_case():
    """Two disjoint twelve-vertex tracks and sixteen distinct terminal pairs."""
    g = nx.Graph()
    for first in (0, 12):
        nx.add_path(g, range(first, first + 12))
    demands = []
    for i in range(16):
        s, t = 24 + 2*i, 25 + 2*i
        g.add_edges_from(((s, 0), (s, 12), (t, 11), (t, 23)))
        demands.append((t, s) if i % 2 else (s, t))
    return g, demands * 4


def joined_gadgets(count, overlap):
    """Join pre-existing fixtures by a chain of bridges between their first sources."""
    g = nx.Graph()
    demands = []
    multiplicity = 1 if count == 4 else 3
    if overlap:
        # Separate sources 0,2 and destinations 1,3. The shared entrance is 6.
        tuples = (((4, 8), (5, 8), (6, 9), (6, 10)), ((6, 11), (7, 12)))
        width, copies = 13, (3, 1)
    else:
        # Rows (4,5), (6,7) and columns (4,6), (5,7).
        tuples = (((4, 5), (6, 7)), ((4, 6), (5, 7)))
        width, copies = 8, (multiplicity, multiplicity)
    for i in range(count):
        offset = width * i
        if i:
            g.add_edge(offset - width, offset)
        for (s, t), options, m in zip(((0, 1), (2, 3)), tuples, copies):
            for left, right in options:
                nx.add_path(g, (offset+s, offset+left, offset+right, offset+t))
            demands.extend([(offset+s, offset+t)] * m)
    return g, demands


def case_data(name):
    if name == "common-sink":
        graph, pairs = inputs(("common sink", 256, 1, 475633))
    elif name == "shared-1024":
        graph, pairs = inputs(("shared branches", 1024, 4, 0))
    elif name == "reversed":
        graph, pairs = reversal_case()
    elif name.startswith(("gap-", "overlap-")):
        family, count = name.split("-")
        graph, pairs = joined_gadgets(int(count), family == "overlap")
    elif name.startswith("all-pairs-"):
        n = int(name.split("-")[-1])
        graph = runtime.core.graph(n, SEED, "grid")
        pairs = list(permutations(range(n), 2))
    else:
        family, size = name.split("-")
        raw = runtime.generate(int(size), family, "uniform", SEED)
        graph = nx.Graph()
        graph.add_nodes_from(range(int(size)))
        graph.add_edges_from(raw["edges"])
        pairs = raw["demands"] * 3
    demands = np.asarray(pairs, dtype=np.int32)
    order = np.random.default_rng([127923, len(graph), len(demands), SEED]).permutation(len(demands))
    return dict(nodes=len(graph), topology=name, traffic="uniform", seed=SEED,
                edges=[list(map(int, e)) for e in graph.edges],
                demands=demands.tolist(), order=order.tolist())


def graph_and_pairs(case):
    graph = nx.Graph()
    graph.add_nodes_from(range(case["nodes"]))
    graph.add_edges_from(case["edges"])
    return graph, np.asarray(case["demands"], dtype=np.int32)
