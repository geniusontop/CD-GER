"""Measure the production planner under hard deadlines on replicated unit workloads."""
import argparse
from collections import Counter
import csv
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
from random import Random
import sys
import warnings

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from vertex_forwarding import runtime
from vertex_forwarding.prices import verify_price_bound
from diagnostics.formulations import cases, inputs, limits

nx=runtime.nx
np=runtime.np


def make_case(key):
    family,n,m,seed=key
    if family=="large grid":
        original=runtime.generate(n,"grid","uniform",seed)
        original["demands"]=original["demands"]*m
        graph=nx.Graph()
        graph.add_nodes_from(range(n))
        graph.add_edges_from(original["edges"])
        requests=original["demands"]
    else:
        graph,pairs=inputs(key)
        requests=pairs.tolist()
    order=np.random.default_rng([621351,n,m,seed]).permutation(len(requests)).tolist()
    return dict(nodes=n,seed=seed,topology=family,traffic="uniform",edges=[list(edge) for edge in graph.edges],
                demands=requests,order=order)


def check(case,result):
    n=case["nodes"]
    g=nx.Graph()
    g.add_nodes_from(range(n))
    g.add_edges_from(case["edges"])
    unique=Counter(map(tuple,case["demands"]))
    needed={v for pair in unique for v in pair}
    distances={}
    for v in needed:
        d=np.empty(n,np.int32)
        for u,k in nx.single_source_shortest_path_length(g,v).items():
            d[u]=k
        distances[v]=d
    hops=sum(m*(int(distances[s][t])-1) for (s,t),m in unique.items())
    average=(hops+n-1)//n

    def forced(vertices):
        outside=np.ones(n,bool)
        outside[list(vertices)]=False
        total=0
        for (s,t),multiplicity in unique.items():
            distance=int(distances[s][t])
            # A layer is forced inside the cut if no outside vertex qualifies.
            outside_levels=distances[s][outside & (distances[s]+distances[t]==distance)]
            excluded=len(set(int(a) for a in outside_levels if 0<a<distance))
            total+=multiplicity*(distance-1-excluded)
        return total

    peak=None
    lower=0
    hall=0
    price=0
    numerical=0
    last_solver=None
    stage=None
    rss=None
    first_route=None
    assert result['outcome'] in ('finished','cutoff')
    assert result['method']==runtime.NAME
    for e in result['history']:
        assert 0<=e['receipt_s']<=result['budget_s']
        if e['event']=='incumbent':
            assert len(e['paths'])==len(case['demands'])
            counts=Counter()
            for (s,t),path in zip(case['demands'],e['paths']):
                assert path[0]==s and path[-1]==t and len(path)-1==distances[s][t]
                assert all(g.has_edge(u,v) for u,v in zip(path,path[1:]))
                counts.update(path[1:-1])
            value=max(counts.values(),default=0)
            assert value==e['upper'] and (peak is None or value<peak)
            peak=value
            if first_route is None:first_route=e['receipt_s']
        elif e['event']=='matching_witness':
            vertices=set(e['vertices'])
            assert vertices and vertices<=set(range(n))
            assert forced(vertices)>(e['lower']-1)*len(vertices)
            hall=max(hall,e['lower'])
        elif e['event']=='price_witness':
            bound=verify_price_bound(g,case['demands'],e['prices'])
            assert bound==e['lower']
            price=max(price,bound)
        elif e['event']=='solver':
            last_solver=e
        elif e['event']=='bound':
            value=e['lower']
            origin=e['origin']
            assert value>lower
            if origin=='average':assert value==average
            elif origin=='matching':assert value<=hall
            elif origin=='integer prices':assert value<=price
            elif origin=='infeasible capped MILP':
                assert peak==value and last_solver and last_solver['status']==2
                numerical=value
            elif origin=='integer solver':
                assert last_solver is not None and last_solver['dual'] is not None
                assert value<=math.ceil(last_solver['dual']-1e-7)
                numerical=value
            else:raise ValueError(origin)
            lower=value
        elif e['event']=='stage':stage=e['stage']
        elif e['event']=='finished':rss=e['rss_kib']
    assert peak is None or max(lower,average,hall,price)<=peak
    return dict(peak=peak,lower=lower,certified=peak is not None and peak==lower,
                independently_certified=peak is not None and peak==lower and peak==max(average,hall,price),
                numerical_bound=numerical,last_stage=stage,first_route_s=first_route,
                worker_rss_kib=rss,distinct_pairs=len(unique))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu",type=int,default=2)
    parser.add_argument("--out",type=Path,default=ROOT/"data/routing_scale")
    args=parser.parse_args()
    if not __debug__:raise RuntimeError("Enable Python assertions for verification")
    os.sched_setaffinity(0,{args.cpu})
    warnings.filterwarnings("ignore",message="Unrecognized options detected.*")
    args.out.mkdir(exist_ok=True,parents=True)
    jobs=[(case,t) for case in cases() for t in limits(case) if t<=10]
    jobs.extend((("large grid",n,m,184761),t) for n,m in ((512,5),(1024,2)) for t in (2,10))
    Random(97038).shuffle(jobs)
    sources=[Path(__file__),ROOT/"diagnostics/formulations.py",ROOT/"verify_structure.py",
             *sorted((ROOT/"vertex_forwarding").glob("*.py"))]
    manifest=dict(cpu=args.cpu,order=jobs,python=sys.version,numpy=np.__version__,
                  scipy=__import__('scipy').__version__,networkx=nx.__version__,
                  sources={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in sources})
    data=json.dumps(manifest,indent=2,sort_keys=True)+"\n"
    lock=args.out/"protocol.json"
    if lock.exists() and lock.read_text()!=data:raise ValueError("Protocol changed. Use a new output directory.")
    lock.write_text(data)
    runtime.warm()
    summary=[]
    for i,(key,deadline) in enumerate(jobs):
        c=make_case(key)
        target=args.out/f"run-{i:02d}.json.gz"
        if not target.exists():
            record=runtime.one_run(c,runtime.NAME,deadline)
            temp=target.with_suffix(".partial")
            with gzip.open(temp,"wt") as f:json.dump({"case":c,"run":record},f,allow_nan=False)
            temp.replace(target)
        with gzip.open(target,"rt") as f:stored=json.load(f)
        assert stored["case"]==c and stored["run"]["budget_s"]==deadline
        run=stored["run"]
        verify=check(c,run)
        row=dict(family=key[0],n=key[1],multiplicity=key[2],seed=key[3],requests=len(c["demands"]),
                 budget_s=deadline,elapsed_s=run["elapsed_s"],outcome=run["outcome"],**verify)
        if key[0]=="shared branches":
            known=max((len(c["demands"])+7)//8,(key[2]+1)//2)
            assert row['lower']<=known and (row['peak'] is None or known<=row['peak'])
        summary.append(row)
        print(i+1,len(jobs),key,deadline,row["peak"],row["lower"],run["outcome"],flush=True)
    with (args.out/"runs.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)

if __name__=="__main__":
    main()
