import os
from collections import defaultdict
import numpy as np
import networkx as nx
from scipy.sparse import coo_matrix,csr_matrix,vstack
from scipy.sparse.csgraph import shortest_path
from scipy.optimize import linprog,milp,Bounds,LinearConstraint
from numba import njit
LIMIT=2.0

def graph(n,seed,top):
 rng=np.random.default_rng(np.random.SeedSequence([62026,n,seed]));G=nx.Graph();G.add_nodes_from(range(n))
 if top=='grid':
  side=int(np.sqrt(n));G=nx.convert_node_labels_to_integers(nx.grid_2d_graph(side,(n+side-1)//side));G.remove_nodes_from(range(n,len(G)))
 elif top=='layered':
  groups=np.array_split(rng.permutation(n),max(3,int(np.sqrt(n))))
  for a,b in zip(groups,groups[1:]):G.add_edges_from((int(x),int(y)) for x in a for y in b)
 elif top=='geometric':
  xy=rng.random((n,2));rad=np.sqrt(10/(np.pi*n))
  while True:
   G=nx.random_geometric_graph(n,rad,pos={i:xy[i] for i in range(n)})
   if nx.is_connected(G):break
   rad*=1.12
 elif top=='sparse':
  for v in range(1,n):G.add_edge(v,int(rng.integers(v)))
  for _ in range(n):u,v=rng.choice(n,2,replace=False);G.add_edge(int(u),int(v))
 else:raise ValueError(top)
 return G

def prepare(G,dem):
 n=len(G);A=csr_matrix(nx.to_scipy_sparse_array(G,nodelist=range(n),format='csr',dtype=float));D=shortest_path(A,directed=False,unweighted=True).astype(np.int32);nb=[set(G[v]) for v in range(n)];adj=np.full((n,max(map(len,nb))),n,np.int32)
 for v,S in enumerate(nb):adj[v,:len(S)]=sorted(S)
 order=np.argsort(D,axis=1,kind='stable').astype(np.int32);layers=[]
 for s,t in dem:
  d=D[s,t];idx=np.flatnonzero(D[s]+D[t]==d);parts=[[] for _ in range(d+1)]
  for v in idx:parts[D[s,v]].append(int(v))
  layers.append(tuple(tuple(x) for x in parts[1:-1]))
 return D,nb,adj,order,layers

def verify(G,dem,D,P):
 assert len(P)==len(dem);L=np.zeros(len(G),int)
 for (s,t),p in zip(dem,P):
  assert p[0]==s and p[-1]==t and len(p)-1==D[s,t] and len(set(p))==len(p) and all(G.has_edge(a,b) for a,b in zip(p,p[1:]))
  for v in p[1:-1]:L[v]+=1
 return int(L.max())

@njit(cache=True)
def route(s,t,adj,D,order,w,pref):
 n=len(adj);d=D[s,t];c=np.full(n,1e90);parent=np.full(n,-1,np.int32);c[t]=0.
 for i in range(1,n):
  v=order[t,i];dv=D[t,v]
  if dv>d:break
  if D[s,v]+dv!=d:continue
  best=1e90;u0=-1
  for u in adj[v]:
   if u==n:break
   if D[t,u]!=dv-1:continue
   z=c[u]+(w[u] if u!=t else 0.)
   if u!=t and pref[d-dv]!=u:z+=1e-5
   if z<best:best=z;u0=u
  c[v]=best;parent[v]=u0
 p=np.empty(d+1,np.int32);p[0]=s
 for i in range(d):p[i+1]=parent[p[i]];assert p[i+1]>=0
 return p

@njit(cache=True)
def construct(dem,adj,D,order,prefs,perm,lb,initial,passes):
 n=len(adj);m=len(dem);L=np.zeros(n,np.int32);P=np.full((m,D.max()+1),-1,np.int32)
 if initial.shape[0]:
  for i in range(m):
   for j in range(initial.shape[1]):
    v=initial[i,j];P[i,j]=v
    if v<0:break
    if j and j<D[dem[i,0],dem[i,1]]:L[v]+=1
 else:
  for i in perm:
   s,t=dem[i];w=2.*L+1.+np.maximum(0,L+1-lb)*1e4;p=route(s,t,adj,D,order,w,prefs[i]);P[i,:len(p)]=p
   for v in p[1:-1]:L[v]+=1
 for rep in range(passes):
  if L.max()<=lb:break
  oldpeak=L.max();oldsum=(L.astype(np.float64)**2).sum()
  for j in range(m):
   i=perm[j] if rep%2==0 else perm[m-1-j];s,t=dem[i];d=D[s,t]
   for v in P[i,1:d]:L[v]-=1
   w=2.*L+1.+np.maximum(0,L+1-lb)*1e4;p=route(s,t,adj,D,order,w,prefs[i]);P[i,:len(p)]=p
   for v in p[1:-1]:L[v]+=1
  if L.max()==oldpeak and (L.astype(np.float64)**2).sum()==oldsum:break
 return P

def lists(a):return [[int(v) for v in p if v>=0] for p in a]

def pad(P,D):
 a=np.full((len(P),int(D.max())+1),-1,np.int32)
 for i,p in enumerate(P):a[i,:len(p)]=p
 return a

def model(B,nb,n):
 occs=defaultdict(list)
 for i,bb in enumerate(B):
  for j,b in enumerate(bb):occs[(i,j,b)].append((i,j))
 entries=[];r=[];c=[];v=[];rhs=[];lr=[];lc=[];bounds=[];var=0
 def coef(a,b,z):r.append(a);c.append(b);v.append(z)
 for key,occ in occs.items():
  b=key[2];q=len(occ);nr=len(rhs);rhs.append(q);states={};arcs=[]
  if len(b)==1:
   for u in b[0]:coef(nr,var,1);lr.append(u);lc.append(var);bounds.append(q);arcs.append((-1,u,var));var+=1
   entries.append((occ,b,arcs));continue
  for a in b:
   for u in a:states[u]=len(rhs);rhs.append(0)
  for u in b[0]:coef(nr,var,1);coef(states[u],var,-1);lr.append(u);lc.append(var);bounds.append(q);arcs.append((-1,u,var));var+=1
  for a,bb in zip(b,b[1:]):
   for u in a:
    for w in bb:
     if w not in nb[u]:continue
     coef(states[u],var,1);coef(states[w],var,-1);lr.append(w);lc.append(var);bounds.append(q);arcs.append((u,w,var));var+=1
  for u in b[-1]:coef(states[u],var,1);bounds.append(q);arcs.append((u,-2,var));var+=1
  entries.append((occ,b,arcs))
 E=coo_matrix((v,(r,c)),shape=(len(rhs),var+1)).tocsr();U=coo_matrix((np.r_[np.ones(len(lr)),-np.ones(n)],(np.r_[np.array(lr,int),np.arange(n)],np.r_[np.array(lc,int),np.full(n,var)])),shape=(n,var+1)).tocsr()
 mem=sum(a.nbytes for M in (E,U) for a in (M.data,M.indices,M.indptr));return E,np.array(rhs,float),U,np.r_[bounds,np.inf],entries,var,mem

def decode(M,x,dem,B,rng,integer):
 result=[[None]*len(bb) for bb in B]
 for occ,b,arcs in M[4]:
  amap=defaultdict(list)
  for u,v,j in arcs:amap[u].append((v,j))
  flow={j:float(max(0,x[j])) for _,_,j in arcs}
  for i,k in occ:
   p=[];u=-1
   for a in b:
    opts=amap[u];val=np.array([flow[j] for _,j in opts])
    if integer:ix=int(val.argmax());assert val[ix]>.5
    else:assert val.sum()>1e-9;ix=int(rng.choice(len(opts),p=val/val.sum()))
    w,j=opts[ix];p.append(w)
    if integer:flow[j]-=1
    u=w
   if integer and len(b)>1:
    _,j=amap[u][0];assert flow[j]>.5;flow[j]-=1
   result[i][k]=p
 return [[int(s)]+[v for p in bb for v in p]+[int(t)] for (s,t),bb in zip(dem,result)]

def solve(M,integer,lb=0,ub=np.inf):
 E,r,U,hi,entries,m,mem=M;c=np.zeros(m+1);c[-1]=1;lo=np.zeros(m+1);lo[-1]=lb;hi=hi.copy();hi[-1]=ub
 options={} if LIMIT is None else {'time_limit':LIMIT}
 if 'VERTEX_FLOW_SOLVER_THREADS' in os.environ:options['threads']=int(os.environ['VERTEX_FLOW_SOLVER_THREADS'])
 if integer:return milp(c,integrality=np.ones(m+1),bounds=Bounds(lo,hi),constraints=LinearConstraint(vstack([E,U],format='csr'),np.r_[r,np.full(U.shape[0],-np.inf)],np.r_[r,np.zeros(U.shape[0])]),options={**options,'mip_rel_gap':0})
 return linprog(c,A_ub=U,b_ub=np.zeros(U.shape[0]),A_eq=E,b_eq=r,bounds=np.c_[lo,hi],method='highs',options=options)

def dual(res,default):
 a=getattr(res,'mip_dual_bound',None);return max(default,int(np.ceil(a-1e-7))) if a is not None and np.isfinite(a) else default
