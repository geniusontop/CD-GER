"""Direct minimax integer-flow comparison with independent verification of incumbents."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
from itertools import product
import json
import math
import os
from pathlib import Path
import platform
from random import Random
import sys
from time import perf_counter
import warnings

for setting in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                "NUMBA_NUM_THREADS", "VERTEX_FLOW_SOLVER_THREADS"):
    os.environ[setting] = "1"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import networkx as nx
import numpy as np
import scipy
from vertex_forwarding import core, formulations
from vertex_forwarding.runtime import generate
from verify_structure import blocks

NAMES = ("Per-demand", "Destination", "Ordered block", "Reversible block")
FAMILIES = ("uniform grid", "common sink", "uniform sparse", "shared branches")


def cases():
    result = []
    for seed in (475633, 475634):
        for family, n, m in [("uniform grid",64,1), ("uniform grid",64,4),
                             ("uniform grid",144,1), ("common sink",256,1),
                             ("uniform sparse",256,1)]:
            result.append((family,n,m,seed))
    result.extend(("shared branches",n,m,0) for n,m in product((256,1024),(1,4)))
    return result


def limits(case):
    family,n,m,seed=case
    if ((family=="uniform grid" and n==144 and seed==475633) or
        (family=="shared branches" and n==1024 and m==4)):
        return (2,10,30)
    return (2,)


def inputs(case):
    family,n,m,seed=case
    if family=="shared branches":
        # Each pair has two private endpoint layers and the same pair of
        # eight-vertex middle layers, joined by a perfect matching.
        graph=nx.Graph()
        graph.add_nodes_from(range(n))
        left,right=range(8),range(8,16)
        graph.add_edges_from(zip(left,right))
        pairs=[]
        for i,start in enumerate(range(16,n,6)):
            s,x,y,a,b,t=range(start,start+6)
            graph.add_edges_from([(s,x),(s,y),(a,t),(b,t)])
            graph.add_edges_from(product((x,y),left))
            graph.add_edges_from(product(right,(a,b)))
            pairs.append((t,s) if i%2 else (s,t))
    else:
        topology="sparse" if family=="uniform sparse" else "grid"
        baseline=generate(n,topology,"uniform",seed)
        graph=nx.Graph()
        graph.add_nodes_from(range(n))
        graph.add_edges_from(baseline["edges"])
        if family=="common sink":
            # 32 different sources share a single corner destination.
            sources=np.random.default_rng(seed).choice(np.arange(1,n),32,replace=False)
            pairs=[(int(s),0) for s in sources]
        else:
            pairs=baseline["demands"][:64] if family=="uniform sparse" else baseline["demands"]
    return graph, np.asarray(pairs*m,np.int32)


def block_form(kind,graph,demands,neighbors,layers):
    original=[blocks(graph,chain) for chain in layers]
    signatures=original
    if kind=="Reversible block":
        signatures=[[min(b,b[::-1]) for b in chain] for chain in original]
    groups=defaultdict(list)
    for i,chain in enumerate(signatures):
        for j,signature in enumerate(chain):
            groups[signature].append((i,j))
    # Use the same low-level arc builder as the baseline. Build one unit
    # network per distinct block, then set its source supply and arc bounds
    # to the occurrence count. Attach original request positions for decoding.
    matrix=core.model([[signature] for signature in groups],neighbors,len(graph))
    _,rhs,_,upper,entries,_,_=matrix
    supplies=np.flatnonzero(rhs==1)
    assert len(supplies)==len(groups)
    for index,(signature,occurrences) in enumerate(groups.items()):
        _,signature_b,arcs=entries[index]
        assert signature==signature_b
        multiplicity=len(occurrences)
        rhs[supplies[index]]=multiplicity
        for _,_,column in arcs:
            upper[column]=multiplicity
        entries[index]=(occurrences,signature,arcs)

    def decode(x):
        routes=core.decode(matrix,x,demands,signatures,None,True)
        if kind=="Reversible block":
            for route,chain,canonical in zip(routes,original,signatures):
                pos=1
                for old,new in zip(chain,canonical):
                    end=pos+len(old)
                    if old!=new:
                        route[pos:end]=reversed(route[pos:end])
                    pos=end
        return routes
    return formulations.Formulation(matrix,decode)


def independent_check(graph,requests,paths):
    if len(paths)!=len(requests):
        raise ValueError("Missing route")
    distances={}
    loads=Counter()
    for (s,t),path in zip(requests,paths):
        if t not in distances:
            distances[t]=dict(nx.single_source_shortest_path_length(graph,int(t)))
        if (path[0]!=s or path[-1]!=t or len(path)-1!=distances[t][s]
                or any(not graph.has_edge(a,b) for a,b in zip(path,path[1:]))):
            raise ValueError("Invalid shortest route")
        loads.update(path[1:-1])
    return np.array([loads[v] for v in range(len(graph))],dtype=int)


def trial(case,kind,limit):
    start=perf_counter()
    family,n,m,seed=case
    graph,requests=inputs(case)
    start_prep=perf_counter()
    distance,neighbors,_,_,layers=core.prepare(graph,requests)
    lower=(sum(map(len,layers))+n-1)//n
    started_model=perf_counter()
    if kind in NAMES[:2]:
        form=formulations.build_formulation("raw" if kind=="Per-demand" else "destination",
                                           graph,requests,distance,neighbors,layers)
    else:
        form=block_form(kind,graph,requests,neighbors,layers)
    eq,rhs,capacity,upper,_,variables,matrix_bytes=form.matrix
    solver_start=perf_counter()
    core.LIMIT=limit
    res=core.solve(form.matrix,True,lower,np.inf)
    verify_start=perf_counter()
    paths=None
    peak=None
    if res.x is not None:
        x=np.rint(res.x)
        if np.max(np.abs(res.x-x))>1e-5 or np.any(x<0) or np.any(x>upper):
            raise ValueError("Solver incumbent violates integrality or its bounds")
        if not np.array_equal(eq@x,rhs) or np.any(capacity@x>0):
            raise ValueError("Rounded incumbent violates an integer constraint")
        paths=form.decode(x)
        verified=independent_check(graph,requests,paths)
        assert np.array_equal(verified,(capacity[:,:-1]@x[:-1]))
        peak=int(verified.max())
        if peak>round(res.fun):
            raise ValueError("Decoded route exceeds solver objective")
        if res.status==0 and peak!=round(res.fun):
            raise ValueError("Optimal objective disagrees with decoded peak")
    end=perf_counter()
    dual=getattr(res,"mip_dual_bound",None)
    solver_bound=(max(lower,math.ceil(dual-1e-7)) if dual is not None and np.isfinite(dual) else lower)
    assert peak is None or solver_bound<=peak
    known=(max((len(requests)+7)//8,(m+1)//2) if family=="shared branches" else None)
    assert known is None or ((peak is None or peak>=known) and solver_bound<=known)
    same_optimum=known is not None and peak==known
    result=dict(family=family,n=n,multiplicity=m,seed=seed,requests=len(requests),
                destinations=len(set(requests[:,1])),method=kind,limit_s=limit,
                variables=variables+1,rows=eq.shape[0]+capacity.shape[0],nnz=eq.nnz+capacity.nnz,
                csr_bytes=matrix_bytes,input_s=start_prep-start,prep_s=started_model-start_prep,
                model_s=solver_start-started_model,solver_s=verify_start-solver_start,
                decode_check_s=end-verify_start,model_solver_s=verify_start-started_model,
                result_status=int(res.status),result_message=str(res.message),peak=peak,
                lower=solver_bound,solver_optimal=bool(res.status==0),bound_matched=bool(peak is not None and peak==solver_bound),
                known_optimum=known,meets_known_optimum=bool(same_optimum))
    return dict(result=result,paths=paths)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu",type=int,default=2)
    parser.add_argument("--out",type=Path,default=ROOT/"data/formulations")
    args=parser.parse_args()
    if not __debug__:raise RuntimeError("Run with Python assertions enabled")
    os.sched_setaffinity(0,{args.cpu})
    warnings.filterwarnings("ignore",message="Unrecognized options detected.*")
    args.out.mkdir(parents=True,exist_ok=True)
    schedule=[(case,kind,limit) for case in cases() for limit in limits(case) for kind in NAMES]
    Random(731932).shuffle(schedule)
    files=[Path(__file__),ROOT/"vertex_forwarding/core.py",ROOT/"vertex_forwarding/formulations.py",
           ROOT/"vertex_forwarding/runtime.py",ROOT/"verify_structure.py"]
    manifest=dict(cpu=args.cpu,python=sys.version,numpy=np.__version__,scipy=scipy.__version__,
                  networkx=nx.__version__,os=platform.platform(),schedule=schedule,
                  sources={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files})
    saved=args.out/"protocol.json"
    settings=json.dumps(manifest,sort_keys=True,indent=2)+"\n"
    if saved.exists() and saved.read_text()!=settings:
        raise ValueError("Protocol or source changed. Choose a new output directory.")
    saved.write_text(settings)
    # Initialize HiGHS on a tiny, unrelated example. Timings exclude interpreter startup.
    warm_graph=nx.path_graph(4)
    warm_dem=np.array([[0,3]],np.int32)
    d,nb,_,_,ll=core.prepare(warm_graph,warm_dem)
    core.solve(formulations.build_formulation("raw",warm_graph,warm_dem,d,nb,ll).matrix,True)
    rows=[]
    for i,(case,kind,limit) in enumerate(schedule):
        path=args.out/f"run-{i:03d}.json.gz"
        if not path.exists():
            record=trial(case,kind,limit)
            temp=path.with_suffix(".partial")
            with gzip.open(temp,"wt") as stream:json.dump(record,stream,allow_nan=False)
            temp.replace(path)
        with gzip.open(path,"rt") as stream:record=json.load(stream)
        row=record["result"]
        assert list(case)==[row[k] for k in ("family","n","multiplicity","seed")] and row["method"]==kind and row["limit_s"]==limit
        if record["paths"] is not None:
            G,req=inputs(case)
            assert int(independent_check(G,req,record["paths"]).max())==row["peak"]
        rows.append(row)
        print(i+1,len(schedule),case,kind,limit,row["peak"],row["result_status"],flush=True)
    with (args.out/"runs.csv").open("w",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

if __name__=="__main__":
    main()
