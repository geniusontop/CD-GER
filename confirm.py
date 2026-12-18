"""Confirm the selected planner against six standard baselines on untouched workloads."""
import argparse
import gzip
import hashlib
import itertools
import json
import os
from pathlib import Path
from random import Random
import sys
import warnings

from vertex_forwarding import runtime
from vertex_forwarding.audit import check_case
import scipy
import numba


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--cpu", type=int, required=True)
    args.add_argument("--out", type=Path, required=True)
    cfg = args.parse_args()
    if not __debug__:
        raise RuntimeError("Enable route verification")
    if cfg.out.exists():
        raise FileExistsError(cfg.out)
    os.sched_setaffinity(0, {cfg.cpu})
    warnings.filterwarnings("ignore", message="Unrecognized options detected.*")
    base = Path(__file__).resolve().parent
    sources = [Path(__file__), *(base/"vertex_forwarding").glob("*.py")]
    lock = dict(sources={str(p.relative_to(base)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
                python=sys.version, cpu=cfg.cpu, seeds=list(range(193340,193344)), seconds=2.0,
                numpy=runtime.np.__version__, scipy=scipy.__version__,
                networkx=runtime.nx.__version__, numba=numba.__version__)
    cfg.out.parent.mkdir(exist_ok=True,parents=True)
    cfg.out.with_suffix(".freeze.json").write_text(json.dumps(lock,indent=2)+"\n")
    runtime.warm()
    cases=list(itertools.product(range(193340,193344),(64,144),("grid","geometric","sparse","layered"),("uniform","hotspot")))
    Random(730001).shuffle(cases)
    with gzip.open(cfg.out,"xt") as handle:
        for i,(seed,n,family,traffic) in enumerate(cases):
            c=runtime.generate(n,family,traffic,seed)
            methods=[runtime.NAME,*runtime.CONTROLS]
            Random(771033+i).shuffle(methods)
            runs=[runtime.one_run(c,m,2.) for m in methods]
            assert all(r["outcome"] in ("finished","cutoff") for r in runs)
            check_case(c,runs)
            handle.write(json.dumps({"case":c,"runs":runs},separators=(",",":"),allow_nan=False)+"\n")
            if (i+1)%16==0: print("Verified",i+1,"of",len(cases),flush=True)


if __name__=="__main__":
    main()
