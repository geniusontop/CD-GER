"""Move excess load along chains of shortest-path reroutings."""
import time

import numpy as np
from numba import njit
from . import search as base

core = base.core


def _prepare(p):
    nodes=np.zeros((len(p.dem),p.n),np.int32)
    lengths=np.zeros(len(p.dem),np.int32)
    movable=np.zeros((len(p.dem),p.n),np.bool_)
    for i,((s,t),layers) in enumerate(zip(p.dem,p.L)):
        seq=[]
        for layer in reversed(layers):
            seq.extend(layer)
            if len(layer)>1:movable[i,list(layer)]=True
        seq.append(int(s))
        nodes[i,:len(seq)]=seq
        lengths[i]=len(seq)
    return nodes,lengths,movable


@njit(cache=True)
def _displace(dem,dist,adj,nodes,lengths,movable,initial,cap,steps,seed):
    """Choose a movable visit at an overloaded vertex, then forbid that visit."""
    np.random.seed(seed)
    paths=initial.copy()
    n=len(adj)
    q=len(dem)
    loads=np.zeros(n,np.int32)
    uses=np.zeros((q,n),np.bool_)
    for i,(s,t) in enumerate(dem):
        for v in paths[i,1:dist[s,t]]:
            loads[v]+=1
            uses[i,v]=True
    best=paths.copy()
    best_loss=np.sum(np.maximum(0,loads-cap))
    if best_loss==0:return best,0
    parent=np.empty(n,np.int32)
    price=np.zeros(n)
    dp=np.empty(n)
    w=np.empty(n)
    last=np.full(q,-1,np.int64)
    for k in range(steps):
        # Reservoir sampling draws an overloaded vertex uniformly. The search
        # then scores eligible requests crossing that vertex.
        pivot=-1
        count=0
        for v in range(n):
            if loads[v]>cap:
                count+=1
                if np.random.randint(count)==0:pivot=v
        if pivot<0:return paths,0
        price[pivot]+=0.35
        if k%48==0:price*=0.85
        for v in range(n):
            w[v]=max(0,loads[v]+1-cap)*(1.+price[v])+.035*loads[v]/max(1,cap)+np.random.random()*.12
        chosen=-1
        best_cost=1.e100
        saved=np.empty(paths.shape[1],np.int32)
        old=np.empty(paths.shape[1])
        for i in range(q):
            if not uses[i,pivot] or not movable[i,pivot]:continue
            s,t=dem[i]
            d=dist[s,t]
            oldcost=0.
            for a in range(1,d):
                v=paths[i,a]
                old[a]=w[v]
                w[v]-=(1.+price[v])*(loads[v]>=cap)+.035/max(1,cap)
                oldcost+=w[v]
            w[pivot]+=1.e6
            dp[t]=0.
            for j in range(lengths[i]):
                u=nodes[i,j]
                nxt=-1
                least=1.e100
                for v in adj[u]:
                    if v==n:break
                    if dist[t,v]+1==dist[t,u] and dp[v]<least:
                        least=dp[v]
                        nxt=v
                parent[u]=nxt
                dp[u]=least+w[u]
            delta=dp[s]-w[s]-oldcost + .08*np.random.random()
            if last[i]>k-7:delta+=.8
            if delta<best_cost:
                best_cost=delta
                chosen=i
                u=s
                for a in range(1,d):
                    u=parent[u]
                    saved[a]=u
            for a in range(1,d):
                w[paths[i,a]]=old[a]
        if chosen<0:continue
        i=chosen
        s,t=dem[i]
        d=dist[s,t]
        last[i]=k
        for a in range(1,d):
            v=paths[i,a]
            loads[v]-=1
            uses[i,v]=False
        for a in range(1,d):
            v=saved[a]
            paths[i,a]=v
            loads[v]+=1
            uses[i,v]=True
        loss=0
        for v in range(n):loss+=max(0,loads[v]-cap)
        if loss<best_loss:
            best_loss=loss
            best=paths.copy()
            if loss==0:return best,0
    return best,best_loss


def warm_kernels(p):
    base.warm_kernels(p)
    graph=_prepare(p)
    _displace(p.dem,p.D,p.adj,*graph,core.pad(p.construct(p.blank),p.D),max(1,p.lower),1,19)


def _eject(p,best,seconds):
    target=max(p.lower,p.upper-1)
    graph=_prepare(p)
    paths=core.pad(best,p.D)
    deadline=min(p.deadline,time.monotonic_ns()+int(seconds*1.e9))
    while time.monotonic_ns()<deadline-4_000_000:
        paths,loss=_displace(p.dem,p.D,p.adj,*graph,paths,target,320,int(p.rng.integers(2**31)))
        if loss==0:
            route=core.lists(paths)
            p.consider(route,'overload displacement')
            return route
    return best


def run(p):
    p.stage('greedy and verification')
    best=p.construct(p.blank)
    p.consider(best,'greedy')
    if p.closed():return
    p.stage('matching')
    choices=base._matching(p)
    if p.closed():return
    matched=[[int(s),*seq,int(t)] for (s,t),seq in zip(p.dem,choices)]
    if all(all(v in p.nb[u] for u,v in zip(path,path[1:])) for path in matched):
        p.consider(matched,'compatible matching')
        return
    for i,seq in enumerate(choices):p.prefs[i,:len(seq)]=seq
    guided=p.construct(p.blank)
    previous=p.upper
    p.consider(guided,'guided repair')
    if p.upper<previous:best=guided
    if p.closed():return
    p.stage('overload displacement')
    best=_eject(p,best,.17)
    if p.closed():return
    form=base.benchmark.build_formulation('destination',p.graph,p.dem,p.D,p.nb,p.L)
    p.emit(dict(event='model',kind='destination',variables=form.matrix[5],matrix_bytes=form.matrix[6]))
    lp=base._solve(p,form,False)
    if lp is not None and lp.success:
        base._record_prices(p,-lp.ineqlin.marginals)
        if p.closed():return
        if np.all(np.abs(lp.x[:-1]-np.rint(lp.x[:-1]))<1e-6):
            cand=form.decode(lp.x)
            previous=p.upper
            p.consider(cand,'integral LP flow')
            if p.upper<previous:best=cand
            if p.closed():return
    if base._remaining(p)>.25:
        previous=p.upper
        candidate=base._repair_candidate(p,best,p.lower,448)
        p.consider(candidate,'adaptive penalty repair')
        if p.upper<previous:best=candidate
        if p.closed():return
    if lp is not None and lp.success and base._remaining(p)>.09:
        flow=base.residual_flow(form,lp.x,p.lower,min(p.deadline-10_000_000,time.monotonic_ns()+160_000_000))
        if flow is not None:
            cand=form.decode(flow)
            previous=p.upper
            p.consider(cand,'residual flow')
            if p.upper<previous:best=cand
            if p.closed():return
    if base._remaining(p)>.65:
        best=_eject(p,best,.35)
        if p.closed():return
    res=base._solve(p,form,True,p.lower,p.upper-1)
    if res is None:return
    if res.status==2:
        p.bound(p.upper,'infeasible capped MILP')
        return
    dual=getattr(res,'mip_dual_bound',None)
    if dual is not None and np.isfinite(dual):
        p.bound(min(p.upper,core.dual(res,p.lower)),'integer solver')
    if res.x is not None:p.consider(form.decode(res.x),'capped destination MILP')
