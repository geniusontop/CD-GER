"""Compare a complete planning run and its component stages with the frozen implementation."""
import gzip
import hashlib
import json
from pathlib import Path
import time
import unittest

from vertex_forwarding import planner, runtime
from vertex_forwarding import search

HERE=Path(__file__).resolve().parent


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, separators=(",",":"),sort_keys=True).encode()).hexdigest()


def outputs(case, runtime, planner, search):
    def fresh():
        return runtime.Planner(lambda e:None,time.monotonic_ns()+30*10**9,case)
    p=fresh()
    greedy=p.construct(p.blank)
    p.consider(greedy,"greedy")
    arr=runtime.core.pad(greedy,p.D)
    vertices=planner._prepare(p)
    displaced,excess=planner._displace(p.dem,p.D,p.adj,*vertices,arr,max(1,p.upper-1),320,1291)
    matrix_sizes={}
    for kind in ("raw","destination"):
        form=runtime.build_formulation(kind,p.graph,p.dem,p.D,p.nb,p.L)
        E,r,U,ub,_,m,_=form.matrix
        matrix_sizes[kind]=fingerprint([E.indptr.tolist(),E.indices.tolist(),E.data.tolist(),r.tolist(),
                                       U.indptr.tolist(),U.indices.tolist(),U.data.tolist(),m])
    repaired=search._repair_candidate(p,greedy,max(1,p.upper-1),5)
    result=dict(greedy=fingerprint(greedy),displaced=fingerprint(runtime.core.lists(displaced)),
                excess=int(excess),repair=fingerprint(repaired),matrices=matrix_sizes)
    if case["nodes"]<=25:
        events=[]
        q=runtime.Planner(events.append,time.monotonic_ns()+30*10**9,case)
        planner.run(q)
        complete=[e for e in events if e["event"] in ("bound","incumbent","matching_witness","price_witness")]
        result.update(peak=q.upper,lower=q.lower,complete_evidence=fingerprint(complete))
    return result


class Equivalence(unittest.TestCase):
    def test_frozen_reference(self):
        with gzip.open(HERE/"data/frozen_fixtures.json.gz","rt") as f:
            fixtures=json.load(f)
        for f in fixtures:
            with self.subTest(nodes=f["case"]["nodes"],topology=f["case"]["topology"]):
                self.assertEqual(outputs(f["case"],runtime,planner,search),f["expected"])


if __name__=="__main__":
    unittest.main()
