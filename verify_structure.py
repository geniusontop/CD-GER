#!/usr/bin/env python3
"""Exhaustively check shortest-path factorization and the four load projections.

Run with Python, NetworkX, NumPy and SciPy. The program needs no input files.
"""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain, combinations, combinations_with_replacement, permutations, product

import networkx as nx
import numpy as np
from scipy.linalg import block_diag
from scipy.optimize import linprog
from scipy.spatial import ConvexHull

TOL = 1e-7


def layers(distance, source, target):
    length = distance[source][target]
    return tuple(tuple(sorted(v for v, a in distance[source].items()
                             if a == i and a + distance[v][target] == length))
                 for i in range(1, length))


def blocks(graph, levels):
    start = 0
    pieces = []
    for i, (left, right) in enumerate(zip(levels, levels[1:]), 1):
        if all(graph.has_edge(u, v) for u, v in product(left, right)):
            pieces.append(levels[start:i])
            start = i
    if start < len(levels):
        pieces.append(levels[start:])
    return tuple(pieces)


def pair_check(graph, distance, s, t):
    levels = layers(distance, s, t)
    actual = {tuple(path) for path in nx.all_shortest_paths(graph, s, t)}
    assert all(set(level) == {path[i] for path in actual}
               for i, level in enumerate(levels, 1))
    counts = Counter()
    for i, (left, right) in enumerate(zip(levels, levels[1:]), 1):
        complete = all(graph.has_edge(u, v) for u, v in product(left, right))
        prefixes = {path[:i+1] for path in actual}
        suffixes = {path[i+1:] for path in actual}
        arbitrary = all(a+b in actual for a, b in product(prefixes, suffixes))
        assert complete == arbitrary
        counts[complete] += 1
    options = []
    for block in blocks(graph, levels):
        options.append([seq for seq in product(*block)
                        if all(graph.has_edge(u, v) for u, v in zip(seq, seq[1:]))])
    unrestricted = {(s, *chain.from_iterable(parts), t) for parts in product(*options)}
    assert unrestricted == actual
    return counts


@dataclass(frozen=True)
class FlowNetwork:
    nodes: tuple             # topological order, including the terminal
    injections: tuple        # nonnegative local supplies, excluding sink absorption
    arcs: tuple              # (tail, head, internal vertex charged or None)


def demand_network(graph, distance, demands, t):
    supply = Counter(s for s, _ in demands)
    nodes = {t}
    arcs = set()
    for s, _ in demands:
        levels = ((s,), *layers(distance,s,t), (t,))
        for left, right in zip(levels, levels[1:]):
            for u, v in product(left,right):
                if graph.has_edge(u,v):
                    nodes.update((u,v))
                    arcs.add((u,v,None if v==t else v))
    order = tuple(sorted(nodes, key=lambda v: (-distance[t][v],v)))
    return FlowNetwork(order,tuple(supply[v] for v in order),tuple(sorted(arcs)))


def block_network(graph, signature, multiplicity):
    source, sink = -2, -1
    if len(signature)==1:
        # One parallel arc for each possible visit in an independent layer.
        return FlowNetwork((source,sink),(multiplicity,0),
                           tuple((source,sink,v) for v in signature[0]))
    order = (source,*chain.from_iterable(signature),sink)
    arcs = [(source,v,v) for v in signature[0]]
    arcs.extend((u,v,v) for left,right in zip(signature,signature[1:])
                for u,v in product(left,right) if graph.has_edge(u,v))
    arcs.extend((u,sink,None) for u in signature[-1])
    return FlowNetwork(order,(multiplicity,)+(0,)*(len(order)-1),tuple(arcs))


def formulations(graph,distance,demands):
    common = {}
    signatures = []
    for s,t in demands:
        common.setdefault(t,[]).append((s,t))
        signatures.extend(blocks(graph,layers(distance,s,t)))
    raw = tuple(demand_network(graph,distance,[(s,t)],t) for s,t in demands)
    by_target = tuple(demand_network(graph,distance,requests,t) for t,requests in common.items())
    def pooled(items):
        return tuple(block_network(graph,b,k) for b,k in Counter(items).items())
    return (raw,by_target,pooled(signatures),pooled(min(b,b[::-1]) for b in signatures))


def vectors_from_paths(graph, demands):
    paths = [nx.all_shortest_paths(graph,s,t) for s,t in demands]
    image = set()
    for routes in product(*paths):
        visits = Counter(v for p in routes for v in p[1:-1])
        image.add(tuple(visits[i] for i in range(len(graph))))
    return image


def matrices(net,n):
    m = len(net.arcs)
    incidence = np.zeros((len(net.nodes)-1,m),int)
    loads = np.zeros((n,m),int)
    index = {v:i for i,v in enumerate(net.nodes)}
    for j,(u,v,charged) in enumerate(net.arcs):
        incidence[index[u],j] = 1
        if index[v] < len(net.nodes)-1:
            incidence[index[v],j] -= 1
        if charged is not None:
            loads[charged,j] = 1
    return incidence, np.asarray(net.injections[:-1]), loads


def allocations(total,count):
    if count==1:
        yield (total,)
    else:
        for k in range(total+1):
            for tail in allocations(total-k,count-1):
                yield (k,*tail)


@lru_cache(maxsize=4096)
def integer_image(net,n):
    incidence,rhs,loads = matrices(net,n)
    index = {v:i for i,v in enumerate(net.nodes)}
    outgoing = [[] for _ in net.nodes]
    for j,(u,v,_) in enumerate(net.arcs):
        outgoing[index[u]].append((j,index[v]))
    flow=np.zeros(len(net.arcs),int)
    balance=list(net.injections)
    result=set()
    def visit(i):
        if i==len(net.nodes)-1:
            assert balance[i]==sum(net.injections) and np.array_equal(incidence@flow,rhs)
            result.add(tuple((loads@flow).tolist()))
            return
        for assigned in allocations(balance[i],len(outgoing[i])):
            for k,(j,v) in zip(assigned,outgoing[i]):
                flow[j]=k
                balance[v]+=k
            visit(i+1)
            for k,(_,v) in zip(assigned,outgoing[i]):
                balance[v]-=k
    visit(0)
    return result


def directions(expected):
    pts=np.asarray(sorted(expected),float)
    centered=pts-pts[0]
    _,sigma,axes=np.linalg.svd(centered,full_matrices=True)
    rank=sum(sigma>TOL)
    rows=[normal for v in axes[rank:] for normal in (v,-v)]
    if rank==1:
        rows.extend([axes[0],-axes[0]])
    elif rank>=2:
        hull=ConvexHull(centered@axes[:rank].T)
        rows.extend(face[:-1]@axes[:rank] for face in hull.equations)
    # Each facet and each sign of an affine-hull equality must be tested.
    return {tuple(v.round(10)):v for v in rows}.values()


def check_image(networks,n,expected,normals):
    image={(0,)*n}
    for net in networks:
        image={tuple(x+y for x,y in zip(a,b)) for a,b in product(image,integer_image(net,n))}
    assert image==expected
    if not networks:
        return 0
    pieces=[matrices(net,n) for net in networks]
    A=block_diag(*(eq for eq,_,_ in pieces))
    b=np.concatenate([rhs for _,rhs,_ in pieces])
    H=np.hstack([load for _,_,load in pieces])
    points=np.asarray(sorted(expected))
    inverse=np.linalg.pinv(A.T)
    solved=0
    for norm in normals:
        objective=norm@H
        multiplier=inverse@objective
        if np.max(np.abs(A.T@multiplier-objective))<1e-10:
            support=multiplier@b
        else:
            opt=linprog(-objective,A_eq=A,b_eq=b,bounds=(0,None),method="highs")
            assert opt.success,opt.message
            support=-opt.fun
            solved+=1
        assert abs(support-(points@norm).max()) < TOL
    return solved


def check_hall(graph,levels):
    counts=Counter(layer for demand in levels for layer in demand)
    if not counts:
        return
    subsets=(set(sel) for k in range(1,len(graph)+1) for sel in combinations(graph,k))
    cap=max((sum(k for group,k in counts.items() if s.issuperset(group))+len(s)-1)//len(s)
            for s in subsets)
    network=nx.DiGraph()
    for i,(group,k) in enumerate(counts.items()):
        node=("layer",i)
        network.add_edge("start",node,capacity=k)
        for v in group:
            network.add_edge(node,v,capacity=k)
    for trial in (cap-1,cap):
        network.add_edges_from((v,"finish",{"capacity":trial}) for v in graph)
        flow=nx.maximum_flow_value(network,"start","finish")
        assert (flow==sum(counts.values()))==(trial==cap)


def example():
    g=nx.Graph()
    for s,t,X,Y in [(0,1,(4,5),(6,7)),(2,3,(8,9),(10,11))]:
        g.add_edges_from((s,v) for v in X)
        g.add_edges_from(product(X,(12,13)))
        g.add_edges_from(product((14,15),Y))
        g.add_edges_from((v,t) for v in Y)
    g.add_edges_from([(12,14),(13,15)])
    dist=dict(nx.all_pairs_shortest_path_length(g))
    forward=vectors_from_paths(g,[(0,1),(2,3)])
    assert len(forward)==48 and min(map(max,forward))==1
    for demands in ([(0,1),(2,3)],[(0,1),(3,2)]):
        assert vectors_from_paths(g,demands)==forward
        models=formulations(g,dist,demands)
        assert sum(len(net.arcs)for net in models[0])==28
        assert sum(len(net.arcs)for net in models[3])==14
        for nets in models:
            check_image(nets,len(g),forward,list(directions(forward)))


def main():
    if not __debug__:
        raise RuntimeError("Run with Python assertions enabled.")
    pairs=cases=graphs=solves=0
    counts=Counter()
    for graph in nx.graph_atlas_g():
        n=len(graph)
        if not 2<=n<=6 or not nx.is_connected(graph):
            continue
        distance=dict(nx.all_pairs_shortest_path_length(graph))
        for s,t in combinations(graph,2):
            counts.update(pair_check(graph,distance,s,t))
            pairs+=1
        if n>5:
            continue
        graphs+=1
        for dem in combinations_with_replacement(permutations(graph,2),2):
            expected=vectors_from_paths(graph,dem)
            normals=list(directions(expected))
            for nets in formulations(graph,distance,dem):
                solves+=check_image(nets,n,expected,normals)
            check_hall(graph,[layers(distance,s,t) for s,t in dem])
            cases+=1
    assert (pairs,counts[True],counts[False])==(1933,138,9)
    assert (graphs,cases)==(30,4923)
    example()
    print(f"{pairs} endpoint pairs, {counts[True]} complete and {counts[False]} incomplete internal boundaries.")
    print(f"{cases} two-demand multisets on {graphs} graphs. Four integer and fractional projections checked.")
    print(f"{solves} nonconstant support LPs on atlas graphs. Hall bounds verified.")
    print("The two-request example has 48 load vectors in both orientations and minimum peak one.")

if __name__=="__main__":
    main()
