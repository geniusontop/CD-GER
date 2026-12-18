"""Shared one-core wall-clock supervisor and route validation."""
import multiprocessing as mp
import os
import time
import math
import warnings
import resource
import traceback

for name in ("OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","NUMBA_NUM_THREADS","VERTEX_FLOW_SOLVER_THREADS","MKL_NUM_THREADS"):
    os.environ[name]="1"
import numpy as np
import networkx as nx
from . import core
from .formulations import build_formulation
NAME="Vertex-price routing"
CONTROLS=("Raw MILP","Destination MILP","LP + rounding","Dijkstra","ECMP","Greedy+local")
NS=10**9

def generate(n,family,traffic,seed):
    graph=core.graph(n,seed,family)
    rng=np.random.default_rng(np.random.SeedSequence([120626,n,seed,int(traffic=="hotspot")]))
    sources=np.arange(n)
    targets=(sources+rng.integers(1,n,n))%n
    if traffic=="hotspot":
        sinks=rng.choice(n,max(2,n//5),replace=False)
        targets=rng.choice(sinks,n)
        invalid=targets==sources
        while invalid.any():
            targets[invalid]=rng.choice(sinks,invalid.sum())
            invalid=targets==sources
    return dict(nodes=n,seed=seed,topology=family,traffic=traffic,
                edges=[list(map(int,e)) for e in graph.edges],
                demands=np.column_stack([sources,targets]).tolist(),order=rng.permutation(n).tolist())

class Planner:
    def __init__(self, emit, deadline, case):
        self.emit=emit
        self.deadline=deadline
        self.lower=0
        self.upper=None
        self.stage("preprocessing")
        self.graph=nx.Graph()
        self.graph.add_nodes_from(range(case["nodes"]))
        self.graph.add_edges_from(case["edges"])
        self.dem=np.asarray(case["demands"],dtype=np.int32)
        self.perm=np.asarray(case["order"],dtype=np.int32)
        self.rng=np.random.default_rng([97511,case["seed"],case["nodes"],int(case["traffic"]=="hotspot")])
        self.D,self.nb,self.adj,self.order,self.L=core.prepare(self.graph,self.dem)
        self.n=len(self.graph)
        self.prefs=np.full((len(self.dem),int(self.D.max())+1),-1,np.int32)
        self.blank=np.empty((0,0),np.int32)
        self.bound((sum(map(len,self.L))+self.n-1)//self.n,"average")

    def stage(self,name):
        self.emit(dict(event="stage",stage=name))

    def bound(self,value,origin):
        value=int(value)
        if self.upper is not None and value>self.upper:
            raise ValueError(("invalid lower bound",value,self.upper,origin))
        if value>self.lower:
            self.lower=value
            self.emit(dict(event="bound",lower=value,origin=origin))

    def consider(self,paths,origin):
        peak=core.verify(self.graph,self.dem,self.D,paths)
        if peak<self.lower:
            raise ValueError(("invalid incumbent/bound",peak,self.lower,origin))
        if self.upper is None or peak<self.upper:
            self.upper=peak
            self.emit(dict(event="incumbent",upper=peak,origin=origin,paths=paths))

    def closed(self):
        return self.upper==self.lower

    def construct(self,initial):
        return core.lists(core.construct(self.dem,self.adj,self.D,self.order,self.prefs,self.perm,
                                          self.lower,initial,8))

    def run(self,method):
        return dispatch(self,method)

    def solve_control(self,method):
        self.stage("greedy and verification")
        self.consider(self.construct(self.blank),"greedy")
        if self.closed():
            return
        self.stage("model construction")
        kind="destination" if method=="Destination MILP" else "raw"
        fm=build_formulation(kind,self.graph,self.dem,self.D,self.nb,self.L)
        self.emit(dict(event="model",kind=kind,variables=fm.matrix[5],matrix_bytes=fm.matrix[6]))
        self.stage("solver")
        available=(self.deadline-time.monotonic_ns())/NS
        reserve=min(.100,max(.002,.15*available))
        if available<=reserve:
            return
        core.LIMIT=available-reserve
        if method=="LP + rounding":
            res=core.solve(fm.matrix,False)
        else:
            res=core.solve(fm.matrix,True,self.lower,self.upper)
        self.emit(dict(event="solver",status=int(res.status),message=str(res.message),
                       time_limit=core.LIMIT,objective=None if res.fun is None else float(res.fun),
                       dual=None if getattr(res,"mip_dual_bound",None) is None else float(res.mip_dual_bound)))
        if method=="LP + rounding":
            if res.status!=0:
                return
            self.bound(math.ceil(res.fun-1e-7),"optimal LP")
            if self.closed():
                return
            self.stage("rounding, local search and verification")
            raw=[[layers] if layers else [] for layers in self.L]
            for i in range(4):
                path=core.decode(fm.matrix,res.x,self.dem,raw,self.rng,False)
                self.consider(self.construct(core.pad(path,self.D)),f"LP sample {i+1}")
                if self.closed():
                    return
        else:
            self.bound(core.dual(res,self.lower),"integer solver")
            if self.closed() or res.x is None:
                return
            self.stage("integer decoding and verification")
            self.consider(fm.decode(res.x),"integer solver")

def worker(pipe,case,method):
    try:
        pipe.send({"event":"ready"})
        deadline=pipe.recv()
        planner=Planner(pipe.send,deadline,case)
        planner.run(method)
        pipe.send(dict(event="finished",rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
    except BaseException:
        pipe.send(dict(event="error",error=traceback.format_exc()))
    finally:
        pipe.close()

def one_run(case,method,budget):
    parent,child=mp.get_context("fork").Pipe()
    job=mp.get_context("fork").Process(target=worker,args=(child,case,method))
    before=time.monotonic_ns()
    job.start()
    child.close()
    if not parent.poll(30) or parent.recv()!={"event":"ready"}:
        job.kill();job.join()
        raise RuntimeError("worker failed before readiness")
    start=time.monotonic_ns()
    deadline=start+round(budget*NS)
    parent.send(deadline)
    history=[]
    outcome="cutoff"
    while True:
        remaining=(deadline-time.monotonic_ns())/NS
        if remaining<=0 or not parent.poll(remaining):
            break
        try:
            message=parent.recv()
        except EOFError:
            outcome="unexpected EOF"
            break
        received=time.monotonic_ns()
        if received>deadline:
            break
        message["receipt_s"]=(received-start)/NS
        history.append(message)
        if message["event"]=="finished":
            outcome="finished"
            break
        if message["event"]=="error":
            outcome="error"
            break
    elapsed=history[-1]["receipt_s"] if outcome=="finished" else min(budget,(time.monotonic_ns()-start)/NS)
    if outcome!="finished" and job.is_alive():
        job.kill()
    job.join()
    parent.close()
    return dict(method=method,budget_s=budget,outcome=outcome,elapsed_s=elapsed,
                process_start_s=(start-before)/NS,cleanup_s=(time.monotonic_ns()-start)/NS-elapsed,
                history=history)

def dispatch(planner, method):
    if method == NAME:
        from . import planner as model
        return model.run(planner)
    if method == "Dijkstra":
        paths = [nx.dijkstra_path(planner.graph, int(s), int(t)) for s,t in planner.dem]
    elif method == "ECMP":
        paths = []
        for s,t in planner.dem:
            path = [int(s)]
            while path[-1] != t:
                u = path[-1]
                path.append(int(planner.rng.choice(sorted(v for v in planner.nb[u]
                                                          if planner.D[t,v] == planner.D[t,u]-1))))
            paths.append(path)
    elif method == "Greedy+local":
        paths = planner.construct(planner.blank)
    elif method in ("Raw MILP", "Destination MILP", "LP + rounding"):
        return planner.solve_control(method)
    else:
        raise ValueError(f"Unknown method {method}")
    planner.consider(paths, method)


def warm():
    from . import planner as model
    for n in (16,64):
        c = generate(n, "grid", "uniform", 8377)
        p = Planner(lambda e: None, time.monotonic_ns()+15*NS, c)
        model.warm_kernels(p)
        model.run(p)
    c = generate(16, "grid", "uniform", 8377)
    for name in CONTROLS:
        dispatch(Planner(lambda e: None,time.monotonic_ns()+15*NS,c), name)
    g = nx.Graph(c["edges"])
    dem = np.array(c["demands"],np.int32)
    D,nb,_,_,layers = core.prepare(g,dem)
    for kind in ("raw","destination"):
        f=build_formulation(kind,g,dem,D,nb,layers)
        core.LIMIT=5
        x=core.solve(f.matrix,True)
        assert core.verify(g,dem,D,f.decode(x.x))==round(x.fun)
        assert core.solve(f.matrix,False).success
