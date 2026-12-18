"""Rerun the displayed methods on the saved cases under a common two-second deadline."""
import argparse
import gzip
import json
import os
from pathlib import Path
import warnings

from vertex_forwarding import runtime

HERE = Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cohort",choices=("confirmation","primary","earlier","historical"),default="primary")
    p.add_argument("--method", choices=(runtime.NAME,*runtime.CONTROLS),action="append")
    p.add_argument("--limit",type=int,help="Run only the first N workloads in filename order")
    p.add_argument("--cpu",type=int)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    cpu = a.cpu if a.cpu is not None else min(os.sched_getaffinity(0))
    os.sched_setaffinity(0,{cpu})
    if not __debug__ or (a.limit is not None and a.limit<1):
        p.error("Enable route verification and provide a positive workload limit")
    source=HERE/"data"/(a.cohort+".jsonl.gz")
    a.out.parent.mkdir(parents=True,exist_ok=True)
    if a.out.exists():
        p.error("Choose a new output filename to preserve prior trials")
    warnings.filterwarnings("ignore",message="Unrecognized options detected.*")
    runtime.warm()
    with gzip.open(source,"rt") as records, gzip.open(a.out,"xt") as output:
      for i,line in enumerate(records):
        if a.limit is not None and i>=a.limit:
            break
        archived=json.loads(line)
        methods=a.method or [r["method"] for r in archived["runs"]]
        rows=[runtime.one_run(archived["case"], name, 2.) for name in methods]
        if any(r["outcome"] not in ("finished","cutoff") for r in rows):
            raise RuntimeError(next(r for r in rows if r["outcome"]=="error"))
        output.write(json.dumps(dict(case=archived["case"],runs=rows),separators=(",",":"),allow_nan=False)+"\n")
        print("Workload",i+1,flush=True)



if __name__=="__main__":
    main()
